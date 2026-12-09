"""Intégration de django-rempart dans nitrates (#641).

La suite de tests tourne sans le middleware (config/settings/test.py) : ces
tests le remettent à sa place, celle de config/settings/base.py, et vérifient
qu'en observation Rempart journalise sans jamais changer la réponse.
"""

import json

import pytest
from django.conf import settings
from django.urls import reverse
from django_rempart.config import get_config
from django_rempart.crs.cache import CrsRuleCache, get_crs_cache
from django_rempart.guet.counters import TrafficCounters, get_traffic_counters
from django_rempart.guet.events import EventBuffer, get_event_buffer
from django_rempart.guet.models import Event
from django_rempart.herse.limiter import Limiter, get_limiter
from django_rempart.oubliette.scoring import BanCache, get_ban_cache
from django_rempart.planificateur.scheduler import Scheduler, get_scheduler
from django_rempart.reglages import hotcache

from config.settings import base
from envergo.nitrates.models_retour import RetourUtilisateur

pytestmark = [pytest.mark.django_db, pytest.mark.urls("config.urls_nitrates")]

RETOUR_VALIDE = {
    "type": "feedback",
    "note": 4,
    "commentaire": "Très utile",
    "region_code": "44",
    "contexte": {"source": "encart_avis", "page": "/simulateur/"},
}


@pytest.fixture
def rempart(settings, monkeypatch):
    """Middleware à sa place de production, threads de fond coupés : les
    événements restent en mémoire jusqu'au flush explicite du test."""
    for cls in (
        Limiter,
        BanCache,
        TrafficCounters,
        EventBuffer,
        Scheduler,
        CrsRuleCache,
    ):
        monkeypatch.setattr(cls, "_ensure_thread", lambda self: None)
    getters = (
        get_limiter,
        get_ban_cache,
        get_traffic_counters,
        get_event_buffer,
        get_scheduler,
        get_crs_cache,
    )
    for getter in getters:
        getter().reset()
    hotcache.invalidate()
    settings.MIDDLEWARE = base.MIDDLEWARE
    settings.REMPART = {
        **base.REMPART,
        "modules": {**base.REMPART["modules"], "planificateur": {"mode": "off"}},
    }
    get_config(refresh=True)
    yield
    for getter in getters:
        getter().reset()
    hotcache.invalidate()
    get_config(refresh=True)


def _evenements():
    get_event_buffer().flush_now()
    return list(Event.objects.values("kind", "rule_id", "path"))


def test_middleware_apres_authentification_avant_le_verrou():
    mw = base.MIDDLEWARE
    rempart = mw.index("django_rempart.middleware.RempartMiddleware")
    assert mw.index("django.contrib.auth.middleware.AuthenticationMiddleware") < rempart
    assert rempart < mw.index("envergo.contrib.middleware.RequireLoginEverywhere")


def test_tout_est_en_observation():
    """Garde-fou de release : rien n'est en blocage dans les settings. Le
    passage en blocage se décide dans l'admin, module par module."""
    modules = base.REMPART["modules"]
    for nom, module in modules.items():
        if nom == "planificateur":
            continue
        assert module["mode"] == "shadow", nom
        for cle in ("schema_mode", "crs_default_mode"):
            if cle in module:
                assert module[cle] == "shadow", (nom, cle)
        for pack, mode in module.get("packs", {}).items():
            assert mode == "shadow", pack


def test_sources_mises_a_jour_hors_des_workers_web():
    """La mise à jour de DB-IP monte à ~560 Mo : jamais dans un worker web
    (incident dev du 30/11/2026), toujours par cron.json."""
    from pathlib import Path

    assert base.REMPART["modules"]["planificateur"]["mode"] == "off"
    cron = json.loads((Path(settings.ROOT_DIR) / "cron.json").read_text())
    commandes = [job["command"] for job in cron["jobs"]]
    assert any("rempart_update_sources --source all" in c for c in commandes)


def test_proxy_scalingo_en_production():
    """Sans proxy en local ; derrière le routeur Scalingo en production
    (production.py ne s'importe pas sans les variables des environnements)."""
    from pathlib import Path

    assert base.REMPART["trusted_proxies"] == {}
    source = (Path(settings.ROOT_DIR) / "config/settings/production.py").read_text()
    assert 'REMPART["trusted_proxies"] = {"hops": 1}' in source


@pytest.mark.parametrize(
    "params",
    [{"q": "' OR '1'='1"}, {"q": "<script>alert(1)</script>"}, {"q": "{{7*7}}"}],
)
def test_injection_journalisee_mais_pas_bloquee(rempart, client, params):
    resp = client.get("/", params)
    assert resp.status_code == 200
    assert any(e["kind"] == "shadow" for e in _evenements())


def test_sonde_journalisee_mais_pas_bloquee(rempart, client):
    resp = client.get("/.env")
    assert resp.status_code == 404
    assert [e for e in _evenements() if e["path"] == "/.env" and e["kind"] == "shadow"]


def test_retour_conforme_sans_ecart_de_schema(rempart, client):
    resp = client.post(
        reverse("nitrates_retour"),
        data=json.dumps(RETOUR_VALIDE),
        content_type="application/json",
    )
    assert resp.status_code == 201
    assert not [e for e in _evenements() if e["rule_id"] == "schema"]


def test_retour_hors_schema_journalise_et_refuse_par_la_vue(rempart, client):
    payload = dict(RETOUR_VALIDE, __class__="x", email_pirate="a@b.c")
    resp = client.post(
        reverse("nitrates_retour"),
        data=json.dumps(payload),
        content_type="application/json",
    )
    # Rempart en observation ne bloque pas mais note l'écart ; la vue, elle,
    # refuse les clés inconnues depuis #645.
    assert resp.status_code == 400
    assert RetourUtilisateur.objects.count() == 0
    schema = [e for e in _evenements() if e["rule_id"] == "schema"]
    assert schema and schema[0]["kind"] == "shadow"


def test_schema_accepte_les_trois_formulaires_du_front():
    from envergo.nitrates.views_retour import RETOUR_SCHEMA

    class Req:
        method = "POST"
        content_type = "application/json"

        def __init__(self, data):
            self.body = json.dumps(data).encode()
            self.POST = {}

    payloads = [
        # feedback_popup.js, puis rattachement de l'email
        RETOUR_VALIDE,
        {"retour_id": 12, "email": "a@b.fr", "consentement_email": True},
        # bug_floater.js
        {
            "type": "bug",
            "commentaire": "x" * 4000,
            "region_code": "",
            "contexte": {"console": [], "network": [], "sous_type": "bug"},
        },
        # region_alerte.js
        {
            "type": "interet_region",
            "email": "a@b.fr",
            "consentement_email": True,
            "region_code": "27",
            "contexte": {"source": "region_fermee"},
        },
    ]
    for payload in payloads:
        assert RETOUR_SCHEMA.validate_request(Req(payload)) is None, payload
    assert RETOUR_SCHEMA.validate_request(Req({"type": "<script>"}))
    assert RETOUR_SCHEMA.validate_request(Req({"commentaire": "x" * 4001}))


def test_admin_rempart_dans_le_perimetre():
    from django.contrib import admin

    assert any(m._meta.app_label == "django_rempart" for m in admin.site._registry)


def test_schema_mesure_avis():
    """#722 : contrat de /api/mesure-avis/ (feedback_popup.js)."""
    from envergo.nitrates.views_mesure_avis import MESURE_AVIS_SCHEMA

    class Req:
        method = "POST"
        content_type = "application/json"

        def __init__(self, data):
            self.body = json.dumps(data).encode()
            self.POST = {}

    for evenement, mode in (
        ("arme", "auto"),
        ("affiche", "auto"),
        ("affiche", "manuel"),
    ):
        payload = {"evenement": evenement, "mode": mode}
        assert MESURE_AVIS_SCHEMA.validate_request(Req(payload)) is None, payload
    assert MESURE_AVIS_SCHEMA.validate_request(Req({"evenement": "x", "mode": "auto"}))
    assert MESURE_AVIS_SCHEMA.validate_request(Req({"evenement": "arme"}))

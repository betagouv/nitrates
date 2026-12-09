"""Mesure de l'encart « Donnez votre avis » (#722) : endpoint et KPI."""

import json
from datetime import timedelta

import pytest
from django.test import Client
from django.utils import timezone

from envergo.nitrates import kpi
from envergo.nitrates.models_retour import RetourUtilisateur
from envergo.nitrates.models_usage import MesureUsage
from envergo.users.models import User

pytestmark = [pytest.mark.django_db, pytest.mark.urls("config.urls_nitrates")]

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Firefox/133.0"
E = MesureUsage.Evenement
URL = "/api/mesure-avis/"


def poster(client, corps, **extra):
    return client.post(
        URL,
        data=json.dumps(corps) if not isinstance(corps, str) else corps,
        content_type="application/json",
        **extra,
    )


@pytest.fixture
def staff_client():
    u = User.objects.create(
        email="kpi-avis@test.local", is_staff=True, is_superuser=True, is_active=True
    )
    c = Client()
    c.force_login(u)
    return c


@pytest.fixture
def navigateur():
    return Client(HTTP_USER_AGENT=UA, REMOTE_ADDR="203.0.113.7")


# --- Endpoint --------------------------------------------------------------


@pytest.mark.parametrize(
    "evenement,mode,attendu",
    [
        ("arme", "auto", E.AVIS_ARME),
        ("affiche", "auto", E.AVIS_AFFICHE),
        ("affiche", "manuel", E.AVIS_AFFICHE),
    ],
)
def test_mesure_enregistree(navigateur, evenement, mode, attendu):
    r = poster(navigateur, {"evenement": evenement, "mode": mode})
    assert r.status_code == 204
    m = MesureUsage.objects.get()
    assert (m.evenement, m.source) == (attendu, mode)
    assert m.visiteur and "203" not in m.visiteur


@pytest.mark.parametrize(
    "corps",
    [
        {"evenement": "arme", "mode": "manuel"},  # armement : auto seulement
        {"evenement": "resultat", "mode": "auto"},
        {"evenement": "affiche", "mode": "<script>"},
        {"evenement": "affiche"},
        {"evenement": "affiche", "mode": "auto", "page": "/x"},
        ["affiche", "auto"],
        "pas du json",
    ],
)
def test_mesure_refusee(navigateur, corps):
    assert poster(navigateur, corps).status_code == 400
    assert not MesureUsage.objects.exists()


def test_mesure_json_seulement(navigateur):
    r = navigateur.post(URL, data={"evenement": "arme", "mode": "auto"})
    assert r.status_code == 415


def test_mesure_get_refuse(navigateur):
    assert navigateur.get(URL).status_code == 405


def test_mesure_csrf_exige():
    client = Client(enforce_csrf_checks=True, HTTP_USER_AGENT=UA)
    assert poster(client, {"evenement": "arme", "mode": "auto"}).status_code == 403


def test_mesure_robot_ignoree():
    client = Client(HTTP_USER_AGENT="python-requests/2.31")
    assert poster(client, {"evenement": "arme", "mode": "auto"}).status_code == 204
    assert not MesureUsage.objects.exists()


def test_mesure_fermee_en_lockdown_sans_racine_publique(navigateur, settings):
    settings.LOCKDOWN_BEHIND_LOGIN = True
    settings.NITRATES_ROOT_OUVERT = False
    r = poster(navigateur, {"evenement": "affiche", "mode": "auto"})
    assert r.status_code == 302
    assert not MesureUsage.objects.exists()


def test_mesure_ouverte_en_lockdown_racine_publique(navigateur, settings):
    settings.LOCKDOWN_BEHIND_LOGIN = True
    settings.NITRATES_ROOT_OUVERT = True
    r = poster(navigateur, {"evenement": "affiche", "mode": "auto"})
    assert r.status_code == 204
    assert MesureUsage.objects.count() == 1


# --- KPI ---------------------------------------------------------------------


def mesure_le(evenement, visiteur, quand, **champs):
    m = MesureUsage.objects.create(
        evenement=evenement, visiteur=visiteur, navigateur="nav1", **champs
    )
    MesureUsage.objects.filter(pk=m.pk).update(quand=quand)
    return m


def test_rapport_encart():
    t0 = timezone.now() - timedelta(hours=3)
    m = timedelta(minutes=1)
    # a : resultat, encart arme puis affiche seul
    mesure_le(E.RESULTAT, "a", t0, simulation="s1")
    mesure_le(E.AVIS_ARME, "a", t0, source="auto")
    mesure_le(E.AVIS_AFFICHE, "a", t0 + m, source="auto")
    # b : resultat, arme, parti avant l'affichage
    mesure_le(E.RESULTAT, "b", t0, simulation="s2")
    mesure_le(E.AVIS_ARME, "b", t0, source="auto")
    # c : resultat, deja sollicite (pas arme), ouvre a la main
    mesure_le(E.RESULTAT, "c", t0, simulation="s3")
    mesure_le(E.AVIS_AFFICHE, "c", t0 + m, source="manuel")
    # equipe : sortie des chiffres
    mesure_le(E.RESULTAT, "z", t0, simulation="s9", equipe=True)
    mesure_le(E.AVIS_ARME, "z", t0, source="auto", equipe=True)
    RetourUtilisateur.objects.create(type="feedback", note=4)

    r = kpi.rapport("7")
    e = r["encart"]
    assert e["donnees"]
    assert [b["valeur"] for b in e["entonnoir"]] == [3, 2, 1]
    assert (e["armees"], e["vues"], e["perdues"]) == (2, 1, 1)
    assert e["taux_affichage"] == 50
    assert e["manuelles"] == 1
    assert (e["avec_encart"], e["nb_avis"], e["taux_reponse"]) == (2, 1, 50)
    # les mesures d'encart ne changent ni les visites ni le parcours
    assert r["kpi"]["visites"] == 3
    assert [b["valeur"] for b in r["entonnoir"]] == [3, 0, 3, 3]
    assert kpi.rapport("7", avec_equipe=True)["encart"]["armees"] == 3


def test_encart_seul_ne_cree_pas_de_visite():
    # ouverture manuelle sur une page sans simulation
    mesure_le(E.AVIS_AFFICHE, "d", timezone.now(), source="manuel")
    r = kpi.rapport("7")
    assert r["kpi"]["visites"] == 0
    assert r["encart"]["manuelles"] == 1


def test_page_kpi_bloc_encart(staff_client):
    r = staff_client.get("/admin/nitrates/kpi/")
    assert "Pas encore de mesure de l'encart" in r.content.decode()
    mesure_le(E.RESULTAT, "a", timezone.now(), simulation="s1")
    mesure_le(E.AVIS_ARME, "a", timezone.now(), source="auto")
    html = staff_client.get("/admin/nitrates/kpi/").content.decode()
    assert 'id="kpi-encart-avis"' in html
    assert "1 visiteur est parti avant" in html

"""Notifications des avis utilisateurs (#723) : email, Tchap, rapport hebdo."""

import json
from datetime import date, datetime
from io import StringIO
from unittest import mock

import pytest
from django.core import mail
from django.core.cache import cache
from django.core.management import CommandError, call_command
from django.urls import reverse
from django.utils import timezone

from envergo.nitrates import notifications
from envergo.nitrates.models_retour import RetourUtilisateur

pytestmark = [pytest.mark.django_db, pytest.mark.urls("config.urls_nitrates")]

SALON = "!gMcUsWnlETHJLzwATA:agent.dinum.tchap.gouv.fr"


@pytest.fixture(autouse=True)
def config_notif(settings, monkeypatch):
    settings.NITRATES_NOTIF_EMAIL_BACKEND = (
        "django.core.mail.backends.locmem.EmailBackend"
    )
    settings.NITRATES_BREVO_API_KEY = "cle-de-test"  # pragma: allowlist secret
    settings.NITRATES_NOTIF_EMAIL_DESTINATAIRES = ["nitrates@beta.gouv.fr"]
    settings.NITRATES_TCHAP_JETON = "jeton-de-test"
    settings.NITRATES_TCHAP_SALON = SALON
    settings.NITRATES_NOTIF_AVIS_EMAIL = False
    settings.NITRATES_NOTIF_AVIS_TCHAP = False
    settings.NITRATES_NOTIF_HEBDO_EMAIL = False
    settings.NITRATES_NOTIF_HEBDO_TCHAP = False
    settings.NITRATES_NOTIF_AVIS_TCHAP_COMMENTES_SEULEMENT = False
    settings.ENV_NAME = "prod"
    # envoi synchrone dans les tests
    monkeypatch.setattr(notifications, "lancer", lambda f, *a: f(*a))
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def tchap():
    with mock.patch.object(notifications.requests, "put") as put:
        put.return_value.status_code = 200
        put.return_value.raise_for_status.return_value = None
        yield put


def _post(client, payload):
    return client.post(
        reverse("nitrates_retour"),
        data=json.dumps(payload),
        content_type="application/json",
    )


AVIS = {
    "type": "feedback",
    "note": 4,
    "commentaire": "Très utile <b>vraiment</b>",
    "email": "alpha@test.fr",
    "consentement_email": True,
    "region_code": "44",
    "contexte": {"source": "encart_avis"},
}


# --- Un avis recu ------------------------------------------------------------


def test_flags_coupes_rien_ne_part(client, tchap, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        assert _post(client, AVIS).status_code == 201
    assert mail.outbox == []
    tchap.assert_not_called()


def test_avis_par_email(client, settings, tchap, django_capture_on_commit_callbacks):
    settings.NITRATES_NOTIF_AVIS_EMAIL = True
    with django_capture_on_commit_callbacks(execute=True):
        assert _post(client, AVIS).status_code == 201
    assert len(mail.outbox) == 1
    m = mail.outbox[0]
    assert m.to == ["nitrates@beta.gouv.fr"]
    assert m.subject == "[Nitrates] Nouvel avis : 4/5"
    assert "4/5 ★★★★☆, Grand Est" in m.body
    assert "Très utile <b>vraiment</b>" in m.body
    # jamais l'email de la personne
    assert "alpha@test.fr" not in m.body
    tchap.assert_not_called()


def test_avis_sur_tchap(client, settings, tchap, django_capture_on_commit_callbacks):
    settings.NITRATES_NOTIF_AVIS_TCHAP = True
    settings.ENV_NAME = "staging"
    with django_capture_on_commit_callbacks(execute=True):
        assert _post(client, AVIS).status_code == 201
    assert mail.outbox == []
    tchap.assert_called_once()
    url = tchap.call_args.args[0]
    assert url.startswith(
        "https://matrix.agent.dinum.tchap.gouv.fr/_matrix/client/v3/rooms/"
        "%21gMcUsWnlETHJLzwATA%3Aagent.dinum.tchap.gouv.fr/send/m.room.message/"
    )
    kwargs = tchap.call_args.kwargs
    assert kwargs["headers"] == {"Authorization": "Bearer jeton-de-test"}
    corps = kwargs["json"]
    assert corps["msgtype"] == "m.notice"
    assert corps["body"].startswith("[staging] Nouvel avis : 4/5")
    # commentaire echappe dans le HTML
    assert "&lt;b&gt;vraiment&lt;/b&gt;" in corps["formatted_body"]
    assert "<b>vraiment</b>" not in corps["formatted_body"]
    assert "alpha@test.fr" not in json.dumps(corps)


def test_retry_tchap_meme_txnid(settings, tchap):
    ok = mock.Mock(status_code=200)
    ok.raise_for_status.return_value = None
    tchap.side_effect = [notifications.requests.Timeout("lent"), ok]
    assert notifications.envoyer_tchap("a", "a") is True
    urls = [c.args[0] for c in tchap.call_args_list]
    # meme txnId : Matrix ne reposte pas, pas de doublon
    assert len(urls) == 2 and urls[0] == urls[1]


def test_tchap_commentes_seulement(
    client, settings, tchap, django_capture_on_commit_callbacks
):
    settings.NITRATES_NOTIF_AVIS_EMAIL = True
    settings.NITRATES_NOTIF_AVIS_TCHAP = True
    settings.NITRATES_NOTIF_AVIS_TCHAP_COMMENTES_SEULEMENT = True
    with django_capture_on_commit_callbacks(execute=True):
        _post(client, {"type": "feedback", "note": 5})
    # note seule : le mail oui, le salon non
    assert len(mail.outbox) == 1
    tchap.assert_not_called()
    with django_capture_on_commit_callbacks(execute=True):
        _post(client, {"type": "feedback", "note": 2, "commentaire": "Pas clair"})
    assert len(mail.outbox) == 2
    tchap.assert_called_once()


@pytest.mark.parametrize(
    "brut,attendu",
    [
        ("voir https://exemple.com/a?b=1", "voir hxxps[:]//exemple[.]com/a?b=1"),
        ("HTTP://Evil.org", "hxxp[:]//Evil[.]org"),
        ("sur www.site-piege.fr vite", "sur www[.]site-piege[.]fr vite"),
        ("allez sur exemple.com/login", "allez sur exemple[.]com/login"),
        ("ftp://x.y/z", "ftp[:]//x[.]y/z"),
        ("ecrire a jean@exemple.fr", "ecrire a jean@exemple[.]fr"),
        # texte ordinaire intact
        ("Note 4.5, très utile. Merci !", "Note 4.5, très utile. Merci !"),
        ("PAR Grand Est, 15/07", "PAR Grand Est, 15/07"),
    ],
)
def test_liens_desamorces(brut, attendu):
    assert notifications.desamorcer_liens(brut) == attendu


def test_lien_desamorce_dans_le_message_tchap(settings, tchap):
    retour = RetourUtilisateur.objects.create(
        type="feedback",
        note=1,
        commentaire="Connectez-vous sur https://faux-telepac.fr",
    )
    _, texte, texte_html = notifications.message_avis(retour)
    assert "https://" not in texte and "https://" not in texte_html
    assert "hxxps[:]//faux-telepac[.]fr" in texte_html


def test_txnid_unique_par_message(settings, tchap):
    notifications.envoyer_tchap("a", "a")
    notifications.envoyer_tchap("b", "b")
    urls = [c.args[0] for c in tchap.call_args_list]
    assert urls[0] != urls[1]


def test_commentaire_sans_note():
    # le formulaire exige une note, mais la ligne peut exister sans (admin, import)
    retour = RetourUtilisateur.objects.create(
        type="feedback", commentaire="Il manque la Bretagne"
    )
    sujet, texte, _ = notifications.message_avis(retour)
    assert sujet == "[Nitrates] Nouveau commentaire"
    assert "Sans note, région non précisée" in texte


def test_bug_et_interet_region_pas_notifies(
    client, settings, tchap, django_capture_on_commit_callbacks
):
    settings.NITRATES_NOTIF_AVIS_EMAIL = True
    settings.NITRATES_NOTIF_AVIS_TCHAP = True
    with django_capture_on_commit_callbacks(execute=True):
        _post(client, {"type": "bug", "commentaire": "ça plante"})
        _post(
            client,
            {
                "type": "interet_region",
                "email": "a@b.fr",
                "consentement_email": True,
                "region_code": "53",
                "contexte": {"source": "region_fermee"},
            },
        )
    assert mail.outbox == []
    tchap.assert_not_called()


def test_ajout_email_apres_coup_pas_renotifie(
    client, settings, django_capture_on_commit_callbacks
):
    settings.NITRATES_NOTIF_AVIS_EMAIL = True
    with django_capture_on_commit_callbacks(execute=True):
        rid = _post(client, {"type": "feedback", "note": 5}).json()["id"]
        resp = _post(
            client,
            {"retour_id": rid, "email": "a@b.fr", "consentement_email": True},
        )
    assert resp.status_code == 200
    assert len(mail.outbox) == 1


def test_plafond_horaire(settings, django_capture_on_commit_callbacks):
    settings.NITRATES_NOTIF_AVIS_EMAIL = True
    settings.NITRATES_NOTIF_AVIS_MAX_PAR_HEURE = 2
    with django_capture_on_commit_callbacks(execute=True):
        for _ in range(4):
            notifications.notifier_avis(
                RetourUtilisateur.objects.create(type="feedback", note=3)
            )
    assert len(mail.outbox) == 2


def test_echec_tchap_ne_casse_pas_la_requete(
    client, settings, tchap, django_capture_on_commit_callbacks
):
    settings.NITRATES_NOTIF_AVIS_EMAIL = True
    settings.NITRATES_NOTIF_AVIS_TCHAP = True
    tchap.side_effect = notifications.requests.ConnectionError("tchap ko")
    with django_capture_on_commit_callbacks(execute=True):
        assert _post(client, AVIS).status_code == 201
    # l'email part quand meme
    assert len(mail.outbox) == 1


def test_sans_jeton_ni_cle_rien_ne_part(settings, tchap):
    settings.NITRATES_TCHAP_JETON = ""
    settings.NITRATES_NOTIF_EMAIL_BACKEND = "anymail.backends.brevo.EmailBackend"
    settings.NITRATES_BREVO_API_KEY = ""
    assert notifications.envoyer_tchap("x", "x") is False
    assert notifications.envoyer_email("x", "x") is False
    tchap.assert_not_called()


# --- Rapport hebdo ----------------------------------------------------------


def _avis(quand, note=None, commentaire="", region="44"):
    r = RetourUtilisateur.objects.create(
        type="feedback", note=note, commentaire=commentaire, region_code=region
    )
    RetourUtilisateur.objects.filter(pk=r.pk).update(cree_le=timezone.make_aware(quand))


def test_semaine_precedente_heure_de_paris():
    # lundi 14/12/2026 9 h 30 a Paris
    maintenant = timezone.make_aware(datetime(2026, 12, 14, 9, 30))
    debut, fin = notifications.semaine_precedente(maintenant)
    assert timezone.localtime(debut) == timezone.make_aware(datetime(2026, 12, 7))
    assert timezone.localtime(fin) == timezone.make_aware(datetime(2026, 12, 14))
    # un dimanche soir : toujours la semaine d'avant la semaine en cours
    dimanche = timezone.make_aware(datetime(2026, 12, 13, 23, 59))
    assert notifications.semaine_precedente(dimanche)[0] == timezone.make_aware(
        datetime(2026, 11, 30)
    )


def test_rapport_hebdo_chiffres():
    _avis(datetime(2026, 12, 1, 10), note=2)  # semaine d'avant
    _avis(datetime(2026, 12, 7, 0, 5), note=5, commentaire="Top")
    _avis(datetime(2026, 12, 9, 12), note=4, region="53")
    _avis(datetime(2026, 12, 13, 23, 50), commentaire="Sans note")
    _avis(datetime(2026, 12, 14, 0, 1), note=1)  # semaine suivante
    RetourUtilisateur.objects.create(type="bug", commentaire="bug")

    r = notifications.rapport_hebdo(*notifications.debut_semaine(date(2026, 12, 7)))
    assert r["semaine"]["avis"] == 3
    assert r["semaine"]["notes"] == 2
    assert r["semaine"]["moyenne"] == 4.5
    assert r["precedente"]["moyenne"] == 2
    assert r["total"]["notes"] == 3  # rien d'apres la semaine
    assert [c[2] for c in r["commentaires"]] == ["Top", "Sans note"]
    assert r["regions"] == [("Bretagne", 1, 4.0), ("Grand Est", 1, 5.0)]

    sujet, texte, texte_html = notifications.message_hebdo(r)
    assert sujet == (
        "[Nitrates] Avis du simulateur nitrates, semaine du 07/12 au 13/12/2026"
    )
    assert "Note moyenne : 4,50/5 (semaine d'avant : 2,00/5, 1 notes)." in texte
    assert "Répartition : 5/5 : 1, 4/5 : 1" in texte
    assert "- 5/5, Grand Est : « Top »" in texte
    assert "<li>sans note, Grand Est : « Sans note »</li>" in texte_html


def test_rapport_hebdo_semaine_vide():
    r = notifications.rapport_hebdo(*notifications.debut_semaine(date(2026, 12, 7)))
    _, texte, _ = notifications.message_hebdo(r)
    assert "0 avis, dont 0 notés" in texte
    assert "Note moyenne : pas de note" in texte


def test_commande_dry_run_n_envoie_rien(settings, tchap):
    settings.NITRATES_NOTIF_HEBDO_EMAIL = True
    out = StringIO()
    call_command(
        "rapport_avis_hebdo", "--dry-run", "--semaine", "2026-12-07", stdout=out
    )
    assert "Sujet : [Nitrates] Avis du simulateur" in out.getvalue()
    assert mail.outbox == []
    tchap.assert_not_called()


def test_commande_envoie_selon_flags(settings, tchap):
    settings.NITRATES_NOTIF_HEBDO_EMAIL = True
    settings.NITRATES_NOTIF_HEBDO_TCHAP = True
    _avis(datetime(2026, 12, 8, 10), note=3, commentaire="Bien")
    out = StringIO()
    call_command("rapport_avis_hebdo", "--semaine", "2026-12-07", stdout=out)
    assert "email ok, tchap ok" in out.getvalue()
    assert len(mail.outbox) == 1
    tchap.assert_called_once()


def test_rapport_tchap_plus_court_que_le_mail(settings, tchap):
    settings.NITRATES_NOTIF_HEBDO_EMAIL = True
    settings.NITRATES_NOTIF_HEBDO_TCHAP = True
    for i in range(15):
        _avis(datetime(2026, 12, 8, 10, i), note=3, commentaire=f"avis {i}")
    call_command("rapport_avis_hebdo", "--semaine", "2026-12-07", stdout=StringIO())
    assert "avis 14" in mail.outbox[0].body
    corps = tchap.call_args.kwargs["json"]["body"]
    assert "avis 9" in corps and "avis 10" not in corps
    assert "... et 5 autres" in corps


def test_commande_flags_coupes(tchap):
    out = StringIO()
    call_command("rapport_avis_hebdo", "--semaine", "2026-12-07", stdout=out)
    assert "coupe" in out.getvalue()
    assert mail.outbox == []
    tchap.assert_not_called()


def test_commande_echec_d_envoi_sort_en_erreur(settings, tchap):
    settings.NITRATES_NOTIF_HEBDO_TCHAP = True
    tchap.side_effect = notifications.requests.ConnectionError("ko")
    with pytest.raises(CommandError):
        call_command("rapport_avis_hebdo", "--semaine", "2026-12-07", stdout=StringIO())


def test_commande_heure_paris(settings, tchap):
    settings.NITRATES_NOTIF_HEBDO_TCHAP = True
    # lundi 14/12 8 h 30 UTC = 9 h 30 a Paris (hiver)
    neuf_h = timezone.make_aware(datetime(2026, 12, 14, 9, 30))
    with mock.patch.object(timezone, "now", return_value=neuf_h):
        call_command("rapport_avis_hebdo", "--heure-paris", "10", stdout=StringIO())
        tchap.assert_not_called()
        call_command("rapport_avis_hebdo", "--heure-paris", "9", stdout=StringIO())
        tchap.assert_called_once()


def test_commande_semaine_pas_un_lundi():
    with pytest.raises(CommandError):
        call_command("rapport_avis_hebdo", "--semaine", "2026-12-08")

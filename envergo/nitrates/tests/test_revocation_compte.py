"""Un compte revoque n'a plus aucun acces (refs #705).

Couvre :
  - `provision_admin --revoke` : compte desactive, groupes retires, sessions
    supprimees ; un re-provisionnement reactive le compte ;
  - verrou du site ferme (`RequireLoginEverywhere`) : seul un compte actif et
    staff passe, un connecte sans droit staff recoit une 403.
"""

import pytest
from django.contrib.auth.models import Group
from django.contrib.sessions.models import Session
from django.contrib.sites.models import Site
from django.core.management import CommandError, call_command
from django.test import Client

from envergo.nitrates.permissions import EXTERNAL_OBSERVATOR_GROUP
from envergo.users.models import User
from envergo.users.tests.factories import UserFactory

pytestmark = pytest.mark.django_db

PAGE_VERROUILLEE = "/simulateur/"
PAGE_EXEMPTEE = "/robots.txt"


@pytest.fixture(autouse=True)
def nitrates_site(settings):
    settings.ENVERGO_NITRATES_DOMAIN = "testserver"
    Site.objects.get_or_create(domain="testserver")


@pytest.fixture
def lockdown(settings):
    settings.LOCKDOWN_BEHIND_LOGIN = True
    settings.NITRATES_ROOT_OUVERT = False


def _sessions_de(user):
    return [
        s
        for s in Session.objects.all()
        if s.get_decoded().get("_auth_user_id") == str(user.pk)
    ]


# ---------------------------------------------------------------------------
# provision_admin --revoke
# ---------------------------------------------------------------------------


def test_revoke_desactive_et_retire_les_droits(db):
    groupe, _ = Group.objects.get_or_create(name=EXTERNAL_OBSERVATOR_GROUP)
    user = UserFactory(
        email="revoque@test.local",
        is_staff=True,
        is_superuser=True,
        is_active=True,
        proconnect_sub="sub-revoque",
    )
    user.groups.add(groupe)

    call_command("provision_admin", "--email", "revoque@test.local", "--revoke")

    user.refresh_from_db()
    assert user.is_active is False
    assert user.is_staff is False
    assert user.is_superuser is False
    assert not user.groups.exists()
    # Le lien ProConnect est conserve.
    assert user.proconnect_sub == "sub-revoque"


def test_revoke_supprime_les_sessions_de_ce_compte_seulement(client, db):
    cible = UserFactory(email="revoque@test.local", is_staff=True, is_active=True)
    autre = UserFactory(email="autre@test.local", is_staff=True, is_active=True)
    client.force_login(cible)
    Client().force_login(cible)
    Client().force_login(autre)
    assert len(_sessions_de(cible)) == 2

    call_command("provision_admin", "--email", "revoque@test.local", "--revoke")

    assert _sessions_de(cible) == []
    assert len(_sessions_de(autre)) == 1


def test_client_connecte_avant_revocation_perd_l_acces(client, lockdown):
    user = UserFactory(email="revoque@test.local", is_staff=True, is_active=True)
    client.force_login(user)
    avant = client.get(PAGE_VERROUILLEE)
    assert avant.status_code not in (302, 403)

    call_command("provision_admin", "--email", "revoque@test.local", "--revoke")

    apres = client.get(PAGE_VERROUILLEE)
    # Session supprimee : le client redevient anonyme, renvoye vers la connexion.
    assert apres.status_code == 302
    assert "login" in apres["Location"].lower()


def test_revoke_email_inconnu_echoue_sans_creer_de_compte(db):
    UserFactory(email="revoque@test.local", is_staff=True, is_active=True)
    nb_comptes = User.objects.count()

    with pytest.raises(CommandError, match="rien n'a ete revoque"):
        call_command("provision_admin", "--email", "revoqeu@test.local", "--revoke")

    assert User.objects.count() == nb_comptes
    assert not User.objects.filter(email__iexact="revoqeu@test.local").exists()
    assert User.objects.get(email="revoque@test.local").is_active is True


def test_revoke_ignore_la_casse_de_l_email(client):
    user = UserFactory(email="Revoque@Test.Local", is_staff=True, is_active=True)
    client.force_login(user)
    nb_comptes = User.objects.count()

    call_command("provision_admin", "--email", "REVOQUE@test.local", "--revoke")

    user.refresh_from_db()
    assert user.is_active is False
    assert user.is_staff is False
    assert _sessions_de(user) == []
    assert User.objects.count() == nb_comptes


def test_revoke_ignore_un_groupe_inexistant(db):
    user = UserFactory(email="revoque@test.local", is_staff=True, is_active=True)
    call_command(
        "provision_admin",
        "--email",
        "revoque@test.local",
        "--group",
        "groupe_inexistant",
        "--revoke",
    )
    user.refresh_from_db()
    assert user.is_active is False


def test_reprovisionner_reactive_le_compte(db):
    UserFactory(email="revoque@test.local", is_staff=True, is_active=True)
    call_command("provision_admin", "--email", "revoque@test.local", "--revoke")
    assert User.objects.get(email="revoque@test.local").is_active is False

    call_command("provision_admin", "--email", "revoque@test.local")

    user = User.objects.get(email="revoque@test.local")
    assert user.is_active is True
    assert user.is_staff is True


# ---------------------------------------------------------------------------
# RequireLoginEverywhere
# ---------------------------------------------------------------------------


def test_lockdown_connecte_non_staff_recoit_403(client, lockdown):
    client.force_login(UserFactory(is_staff=False, is_active=True))
    response = client.get(PAGE_VERROUILLEE)
    assert response.status_code == 403


def test_lockdown_connecte_non_staff_passe_sur_chemin_exempte(client, lockdown):
    client.force_login(UserFactory(is_staff=False, is_active=True))
    assert client.get(PAGE_EXEMPTEE).status_code == 200


def test_lockdown_staff_passe(client, lockdown):
    client.force_login(UserFactory(is_staff=True, is_active=True))
    response = client.get(PAGE_VERROUILLEE)
    assert response.status_code not in (302, 403)


def test_lockdown_anonyme_redirige_vers_la_connexion(client, lockdown):
    response = client.get(PAGE_VERROUILLEE)
    assert response.status_code == 302
    assert "login" in response["Location"].lower()


def test_sans_lockdown_rien_ne_change(client, settings):
    settings.LOCKDOWN_BEHIND_LOGIN = False
    client.force_login(UserFactory(is_staff=False, is_active=True))
    assert client.get(PAGE_VERROUILLEE).status_code != 403

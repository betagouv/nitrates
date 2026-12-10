"""Tests du backend OIDC ProConnect (envergo/nitrates/auth.py).

Vise les invariants de la politique d'auth nitrates :
- Aucune creation de compte spontanee (refus si email inconnu)
- Reconciliation prioritaire par `sub` (stable), fallback `email`
- Persistance du `sub` a la 1ere connexion
- Nom rempli depuis ProConnect seulement si absent
"""

import pytest
from django.core.exceptions import SuspiciousOperation

from envergo.nitrates.auth import ProConnectBackend
from envergo.users.models import User


@pytest.fixture(autouse=True)
def _oidc_settings(settings):
    """ProConnectBackend()' s init lit les settings OIDC_OP_*. En local et
    en CI sans creds ProConnect, ces settings n'existent pas (cf. base.py
    ou ils ne sont ajoutes que si PROCONNECT_ENABLED). On les force a des
    valeurs fakes pour permettre l'instanciation -- les tests ne font pas
    de network call, ils testent la logique de reconciliation user."""
    settings.OIDC_RP_CLIENT_ID = "test-client"
    settings.OIDC_RP_CLIENT_SECRET = "test-secret"  # pragma: allowlist secret
    settings.OIDC_RP_SIGN_ALGO = "RS256"
    settings.OIDC_OP_AUTHORIZATION_ENDPOINT = "https://op.test/authorize"
    settings.OIDC_OP_TOKEN_ENDPOINT = "https://op.test/token"
    settings.OIDC_OP_USER_ENDPOINT = "https://op.test/userinfo"
    settings.OIDC_OP_JWKS_ENDPOINT = "https://op.test/jwks"


@pytest.fixture
def backend():
    return ProConnectBackend()


@pytest.mark.django_db
def test_unknown_email_is_refused(backend):
    """Un email inconnu en DB doit declencher SuspiciousOperation."""
    claims = {"sub": "abc", "email": "stranger@example.com"}
    with pytest.raises(SuspiciousOperation):
        backend.create_user(claims)


@pytest.mark.django_db
def test_filter_by_sub_priority(backend):
    """Si proconnect_sub matche, on prend cet user meme si email different."""
    user = User.objects.create(
        email="old-email@example.com",
        name="Foo",
        is_staff=True,
        proconnect_sub="pc-sub-123",
    )
    claims = {"sub": "pc-sub-123", "email": "new-email@example.com"}
    users = backend.filter_users_by_claims(claims)
    assert list(users) == [user]


@pytest.mark.django_db
def test_filter_by_email_fallback(backend):
    """Sans match sub (1ere connexion), on retombe sur l'email."""
    user = User.objects.create(email="known@example.com", name="Foo", is_staff=True)
    claims = {"sub": "first-time-sub", "email": "known@example.com"}
    users = backend.filter_users_by_claims(claims)
    assert list(users) == [user]


@pytest.mark.django_db
def test_filter_email_case_insensitive(backend):
    """L'email est compare insensitive (ProConnect peut renvoyer en maj)."""
    user = User.objects.create(email="known@example.com", name="Foo", is_staff=True)
    claims = {"sub": "x", "email": "KNOWN@Example.Com"}
    users = backend.filter_users_by_claims(claims)
    assert list(users) == [user]


@pytest.mark.django_db
def test_filter_email_fallback_rejects_unverified_email(backend):
    """F3 (refs #150) : le fallback email ne matche pas si l'IdP dit
    explicitement que l'email n'est pas verifie."""
    User.objects.create(email="known@example.com", name="Foo", is_staff=True)
    claims = {"sub": "x", "email": "known@example.com", "email_verified": False}
    users = backend.filter_users_by_claims(claims)
    assert users.count() == 0


@pytest.mark.django_db
def test_filter_email_fallback_ok_when_verified_absent(backend):
    """F3 : compat -- si le claim email_verified est absent (certains flux ne
    l'envoient pas), on ne bloque pas, le fallback email reste actif."""
    user = User.objects.create(email="known@example.com", name="Foo", is_staff=True)
    claims = {"sub": "x", "email": "known@example.com"}
    users = backend.filter_users_by_claims(claims)
    assert list(users) == [user]


@pytest.mark.django_db
def test_update_user_persists_sub_first_login(backend):
    """A la 1ere connexion, on persiste le sub pour les futures reconnexions."""
    user = User.objects.create(email="known@example.com", name="Foo", is_staff=True)
    claims = {"sub": "pc-sub-fresh", "email": "known@example.com"}
    updated = backend.update_user(user, claims)
    assert updated.proconnect_sub == "pc-sub-fresh"


@pytest.mark.django_db
def test_update_user_does_not_overwrite_existing_sub(backend):
    """Si un sub est deja persiste, on ne l'ecrase pas."""
    user = User.objects.create(
        email="known@example.com",
        name="Foo",
        is_staff=True,
        proconnect_sub="original-sub",
    )
    claims = {"sub": "different-sub", "email": "known@example.com"}
    backend.update_user(user, claims)
    user.refresh_from_db()
    assert user.proconnect_sub == "original-sub"


@pytest.mark.django_db
def test_update_user_fills_name_when_empty(backend):
    """Le nom est rempli depuis given_name + usual_name si User.name vide."""
    user = User.objects.create(email="known@example.com", name="", is_staff=True)
    claims = {
        "sub": "s",
        "email": "known@example.com",
        "given_name": "Marie",
        "usual_name": "Curie",
    }
    backend.update_user(user, claims)
    user.refresh_from_db()
    assert user.name == "Marie Curie"


@pytest.mark.django_db
def test_update_user_preserves_existing_name(backend):
    """Si User.name est deja saisi (par un admin), ProConnect ne l'ecrase pas."""
    user = User.objects.create(
        email="known@example.com", name="Nom Choisi", is_staff=True
    )
    claims = {
        "sub": "s",
        "email": "known@example.com",
        "given_name": "Autre",
        "usual_name": "Nom",
    }
    backend.update_user(user, claims)
    user.refresh_from_db()
    assert user.name == "Nom Choisi"


def test_verify_claims_requires_email(backend):
    """Un id_token sans email ne doit pas autoriser la connexion."""
    assert backend.verify_claims({"sub": "x"}) is False


@pytest.mark.django_db
def test_no_match_returns_empty_queryset(backend):
    """Aucun user en DB => queryset vide (mozilla-django-oidc declenche create_user)."""
    claims = {"sub": "unknown", "email": "noone@example.com"}
    assert backend.filter_users_by_claims(claims).count() == 0


# ---------------------------------------------------------------------------
# Compte revoque ou non staff : connexion refusee, rien d'ecrit (refs #705)
# ---------------------------------------------------------------------------


def _requete_callback():
    from django.contrib.sessions.backends.db import SessionStore
    from django.test import RequestFactory

    request = RequestFactory().get(
        "/oidc/callback/", {"code": "code-test", "state": "state-test"}
    )
    request.session = SessionStore()
    return request


def _simuler_proconnect(backend, monkeypatch, settings, claims):
    """Court-circuite les appels reseau : jeton, verification, userinfo.

    Les routes OIDC ne sont pas montees en test (ProConnect off) : l'URL de
    callback, seulement reversee pour la requete de jeton, pointe ailleurs.
    """
    settings.OIDC_AUTHENTICATION_CALLBACK_URL = "admin:index"
    monkeypatch.setattr(
        backend, "get_token", lambda payload: {"id_token": "i", "access_token": "a"}
    )
    monkeypatch.setattr(backend, "verify_token", lambda token, **kw: claims)
    monkeypatch.setattr(backend, "get_userinfo", lambda a, i, p: claims)


COMPTES_REFUSES = [
    pytest.param({"is_staff": False, "is_active": False}, id="revoque"),
    pytest.param({"is_staff": True, "is_active": False}, id="inactif"),
    pytest.param({"is_staff": False, "is_active": True}, id="non-staff"),
]


@pytest.mark.django_db
@pytest.mark.parametrize("etat", COMPTES_REFUSES)
def test_update_user_refuse_sans_rien_ecrire(backend, etat):
    user = User.objects.create(email="known@example.com", name="", **etat)
    claims = {
        "sub": "pc-sub",
        "email": "known@example.com",
        "given_name": "Marie",
        "usual_name": "Curie",
    }
    with pytest.raises(SuspiciousOperation):
        backend.update_user(user, claims)
    user.refresh_from_db()
    assert user.proconnect_sub in (None, "")
    assert user.name == ""


@pytest.mark.django_db
@pytest.mark.parametrize("etat", COMPTES_REFUSES)
@pytest.mark.parametrize("par", ["sub", "email"])
def test_authenticate_refuse_compte_revoque_ou_non_staff(
    backend, monkeypatch, settings, etat, par
):
    user = User.objects.create(
        email="known@example.com",
        name="",
        proconnect_sub="pc-sub" if par == "sub" else None,
        **etat,
    )
    claims = {
        "sub": "pc-sub" if par == "sub" else "pc-sub-nouveau",
        "email": "known@example.com" if par == "email" else "autre@example.com",
        "given_name": "Marie",
        "usual_name": "Curie",
    }
    _simuler_proconnect(backend, monkeypatch, settings, claims)
    assert backend.authenticate(_requete_callback(), nonce="n") is None
    user.refresh_from_db()
    assert user.name == ""
    if par == "email":
        assert user.proconnect_sub in (None, "")


@pytest.mark.django_db
def test_authenticate_staff_actif_toujours_connecte(backend, monkeypatch, settings):
    user = User.objects.create(
        email="known@example.com", name="", is_staff=True, is_active=True
    )
    claims = {"sub": "pc-sub", "email": "known@example.com"}
    _simuler_proconnect(backend, monkeypatch, settings, claims)
    assert backend.authenticate(_requete_callback(), nonce="n") == user
    user.refresh_from_db()
    assert user.proconnect_sub == "pc-sub"


@pytest.mark.django_db
def test_get_user_ignore_un_compte_desactive(backend):
    actif = User.objects.create(email="a@example.com", is_staff=True, is_active=True)
    inactif = User.objects.create(email="b@example.com", is_active=False)
    assert backend.get_user(actif.pk) == actif
    assert backend.get_user(inactif.pk) is None

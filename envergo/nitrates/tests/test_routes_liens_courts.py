"""Les liens courts Envergo (urlmappings) ne sont pas servis par nitrates
(refs #705) : ni création, ni redirection. Les autres routes communes de
config.urls restent montées."""

import pytest
from django.urls import NoReverseMatch, reverse

from envergo.urlmappings.models import UrlMapping

pytestmark = [pytest.mark.django_db, pytest.mark.urls("config.urls_nitrates")]


@pytest.fixture(autouse=True)
def sans_lockdown(settings):
    # Sinon une requête anonyme part vers la connexion (302) avant le routage.
    settings.LOCKDOWN_BEHIND_LOGIN = False


def test_creation_de_lien_court_404(client):
    reponse = client.post("/urlmappings/create/", {"url": "https://example.org/"})
    assert reponse.status_code == 404
    assert client.get("/urlmappings/create/").status_code == 404
    assert not UrlMapping.objects.exists()


def test_redirection_de_lien_court_404(client):
    UrlMapping.objects.create(key="abc123", url="https://example.org/")
    assert client.get("/simulation/abc123/").status_code == 404


def test_plus_de_reverse_de_la_redirection_sous_nitrates():
    with pytest.raises(NoReverseMatch):
        reverse(
            "urlmapping_redirect",
            kwargs={"key": "abc123"},
            urlconf="config.urls_nitrates",
        )
    # Toujours présente dans les routes communes héritées d'Envergo.
    assert reverse(
        "urlmapping_redirect", kwargs={"key": "abc123"}, urlconf="config.urls"
    )


def test_nom_de_creation_garde_pour_le_gabarit_commun():
    """multisite_base.html fait {% url 'urlmapping_create' %} : le nom reste
    résoluble sous nitrates, mais pointe vers une route qui répond 404 (cf.
    test_creation_de_lien_court_404), plus vers la vue Envergo."""
    from django.urls import resolve

    adresse = reverse("urlmapping_create", urlconf="config.urls_nitrates")
    vue = resolve(adresse, urlconf="config.urls_nitrates").func
    assert vue.__module__ == "config.urls_nitrates"


def test_autres_routes_communes_conservees():
    assert reverse("csp_report", urlconf="config.urls_nitrates") == "/csp/reports/"
    assert reverse("security_txt", urlconf="config.urls_nitrates")

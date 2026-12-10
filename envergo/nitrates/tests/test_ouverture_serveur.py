"""Ouverture par département appliquée côté serveur (refs #705).

Couvre :
  - la racine `/` : pas de simulation pour un point d'un département fermé,
    quel que soit le paramètre `geo`, sauf pour un compte staff connecté ;
  - l'état « département fermé » rendu par le serveur (message visible,
    formulaire masqué) ;
  - `/simulateur/` inchangé ;
  - `/simulateur/debug/` : l'ouverture s'impose quand le site est fermé
    derrière la connexion, sauf compte staff ;
  - la configuration des environnements réels (site fermé derrière la
    connexion, racine publique) : middleware et vue ensemble ;
  - les fonctions departement_du_point et can_access_closed_departments.
"""

import re
from html.parser import HTMLParser
from unittest import mock

import pytest
from django.contrib.auth.models import AnonymousUser, Group
from django.contrib.gis.geos import MultiPolygon, Polygon
from django.test import Client

from envergo.geodata.models import Department
from envergo.nitrates.connexion import url_connexion
from envergo.nitrates.models import MoulinetteNitrates
from envergo.nitrates.models_ouverture import departement_du_point
from envergo.nitrates.models_usage import MesureUsage
from envergo.nitrates.permissions import (
    EXTERNAL_OBSERVATOR_GROUP,
    can_access_closed_departments,
)
from envergo.users.models import User

pytestmark = pytest.mark.django_db

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Firefox/133.0"
E = MesureUsage.Evenement

# Paris (75, fermé au seed) et Marne (51, ouvert au seed).
PARIS = "lat=48.85&lng=2.35"
MARNE = "lat=49.2&lng=4.0"
CHAMPS = (
    "&code_insee=75056&categorie_culture=grandes_cultures"
    "&occupation_sol=ble&type_fertilisant=I"
)


@pytest.fixture(autouse=True)
def departements(db):
    Department.objects.create(
        department="75",
        geometry=MultiPolygon(Polygon.from_bbox((2.2, 48.8, 2.5, 48.9))),
    )
    Department.objects.create(
        department="51",
        geometry=MultiPolygon(Polygon.from_bbox((3.5, 48.7, 5.0, 49.7))),
    )


@pytest.fixture
def moulinette_espion():
    with mock.patch(
        "envergo.nitrates.views.MoulinetteNitrates", wraps=MoulinetteNitrates
    ) as espion:
        yield espion


def _client_connecte(**champs):
    user = User.objects.create(email=f"{champs.pop('nom')}@test.local", **champs)
    client = Client(HTTP_USER_AGENT=UA)
    client.force_login(user)
    return client, user


class _Attributs(HTMLParser):
    """Attributs des éléments de la page, indexés par id."""

    def __init__(self):
        super().__init__()
        self.par_id = {}

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            self.par_id[attrs["id"]] = attrs


def _attributs(resp):
    parser = _Attributs()
    parser.feed(resp.content.decode())
    return parser.par_id


def _lieu(resp):
    m = re.search(
        r'<strong id="form-region-fermee-lieu">([^<]*)</strong>',
        resp.content.decode(),
    )
    return m.group(1).strip() if m else None


def _assert_etat_ferme(resp, lieu, region_code):
    assert resp.status_code == 200
    assert resp.context["afficher_resultat"] is False
    assert not resp.context.get("catalog_js")
    assert "moulinette" not in resp.context
    assert b"nitrates-catalog-data" not in resp.content
    assert b"result-col" not in resp.content
    ids = _attributs(resp)
    assert "hidden" not in ids["form-region-fermee"]
    assert ids["form-region-fermee"]["data-region-code"] == region_code
    assert _lieu(resp) == lieu
    assert "hidden" in ids["form-after-localisation"]
    assert "hidden" in ids["mention-champs-obligatoires"]


# --- Racine `/` : anonyme --------------------------------------------------


@pytest.mark.parametrize("geo", ["", "&geo=0", "&geo=1"])
def test_racine_departement_ferme_sans_simulation(client, moulinette_espion, geo):
    resp = client.get(f"/?{PARIS}{CHAMPS}{geo}")
    _assert_etat_ferme(resp, "Île-de-France", "11")
    assert not moulinette_espion.called
    assert resp.context["departement_ferme"] == {
        "department_code": "75",
        "region_code": "11",
        "region_label": "Île-de-France",
        "lieu": "Île-de-France",
    }


def test_racine_departement_ouvert_simulation(client, moulinette_espion):
    resp = client.get(f"/?{MARNE}{CHAMPS}")
    assert resp.status_code == 200
    assert moulinette_espion.called
    assert resp.context["afficher_resultat"] is True
    assert "departement_ferme" not in resp.context
    ids = _attributs(resp)
    assert "hidden" in ids["form-region-fermee"]
    assert ids["form-region-fermee"]["data-region-code"] == ""


def test_racine_hors_departement(client, moulinette_espion):
    resp = client.get(f"/?lat=30&lng=-30{CHAMPS}")
    _assert_etat_ferme(resp, "votre secteur", "")
    assert not moulinette_espion.called


def test_racine_departement_sans_region(client, moulinette_espion):
    # Département inconnu du référentiel des régions : libellé par code.
    Department.objects.create(
        department="99",
        geometry=MultiPolygon(Polygon.from_bbox((10.0, 10.0, 11.0, 11.0))),
    )
    resp = client.get(f"/?lat=10.5&lng=10.5{CHAMPS}")
    _assert_etat_ferme(resp, "votre département (99)", "")
    assert not moulinette_espion.called


@pytest.mark.parametrize(
    "lat,lng",
    [
        ("abc", "abc"),
        ("", ""),
        ("48.85", ""),
        ("nan", "nan"),
        ("inf", "-inf"),
        ("1e400", "1e400"),
        ("95", "2.35"),
        ("48.85", "200"),
    ],
)
def test_racine_coordonnees_invalides(client, moulinette_espion, lat, lng):
    resp = client.get(f"/?lat={lat}&lng={lng}{CHAMPS}")
    assert resp.status_code == 200
    assert not moulinette_espion.called
    assert resp.context["afficher_resultat"] is False
    assert resp.context["departement_ferme"]["lieu"] == "votre secteur"
    assert "hidden" not in _attributs(resp)["form-region-fermee"]


def test_racine_htmx_departement_ferme(client, moulinette_espion):
    resp = client.get(f"/?{PARIS}{CHAMPS}", HTTP_HX_REQUEST="true")
    _assert_etat_ferme(resp, "Île-de-France", "11")
    assert not moulinette_espion.called


# --- Racine `/` : comptes connectés ----------------------------------------


@pytest.mark.parametrize(
    "champs",
    [
        {"nom": "staff", "is_staff": True, "is_active": True},
        {"nom": "admin", "is_staff": True, "is_superuser": True, "is_active": True},
    ],
)
def test_racine_staff_passe_outre(moulinette_espion, champs):
    client, _ = _client_connecte(**champs)
    resp = client.get(f"/?{PARIS}{CHAMPS}&geo=1")
    assert resp.status_code == 200
    assert moulinette_espion.called
    assert resp.context["afficher_resultat"] is True
    assert "departement_ferme" not in resp.context


def test_racine_observateur_passe_outre(moulinette_espion):
    client, user = _client_connecte(nom="obs", is_staff=True, is_active=True)
    user.groups.add(Group.objects.get_or_create(name=EXTERNAL_OBSERVATOR_GROUP)[0])
    resp = client.get(f"/?{PARIS}{CHAMPS}")
    assert moulinette_espion.called
    assert resp.context["afficher_resultat"] is True


@pytest.mark.parametrize(
    "champs",
    [
        {"nom": "usager", "is_staff": False, "is_active": True},
        {"nom": "inactif", "is_staff": True, "is_active": False},
    ],
)
def test_racine_compte_sans_droit_staff(moulinette_espion, champs):
    client, _ = _client_connecte(**champs)
    resp = client.get(f"/?{PARIS}{CHAMPS}")
    _assert_etat_ferme(resp, "Île-de-France", "11")
    assert not moulinette_espion.called


# --- `/simulateur/` inchangé -----------------------------------------------


def test_simulateur_interne_inchange(client, moulinette_espion):
    resp = client.get(f"/simulateur/?{PARIS}{CHAMPS}")
    assert resp.status_code == 200
    assert moulinette_espion.called
    assert resp.context["afficher_resultat"] is True
    assert "departement_ferme" not in resp.context


# --- Mesure d'usage --------------------------------------------------------


def test_mesure_visite_sans_resultat(settings):
    settings.NITRATES_KPI_ACTIF = True
    Client(HTTP_USER_AGENT=UA).get(f"/?{PARIS}{CHAMPS}")
    assert list(MesureUsage.objects.values_list("evenement", flat=True)) == [E.VISITE]


def test_mesure_htmx_rien(settings):
    settings.NITRATES_KPI_ACTIF = True
    Client(HTTP_USER_AGENT=UA).get(f"/?{PARIS}{CHAMPS}", HTTP_HX_REQUEST="true")
    assert not MesureUsage.objects.exists()


# --- `/simulateur/debug/` --------------------------------------------------


@pytest.fixture
def rappels():
    with mock.patch(
        "envergo.nitrates.views._rappels_dates_couvert",
        return_value={"rappel": "présent"},
    ) as espion:
        yield espion


@pytest.fixture
def site_ferme(settings):
    settings.LOCKDOWN_BEHIND_LOGIN = True
    settings.NITRATES_ROOT_OUVERT = True


def test_debug_site_ferme_anonyme_sans_geo(client, site_ferme, rappels):
    data = client.get("/simulateur/debug/?lng=2.35&lat=48.85").json()
    assert data["department_code"] == "75"
    assert data["region_code"] == "11"
    assert data["simulateur_ouvert"] is False
    assert data["rappels_dates_couvert"] == {}


def test_debug_site_ferme_anonyme_departement_ouvert(client, site_ferme, rappels):
    data = client.get("/simulateur/debug/?lng=4.0&lat=49.2").json()
    assert data["simulateur_ouvert"] is True
    assert data["rappels_dates_couvert"] == {"rappel": "présent"}


def test_debug_site_ferme_staff_sans_geo(site_ferme, rappels):
    client, _ = _client_connecte(nom="staff", is_staff=True, is_active=True)
    data = client.get("/simulateur/debug/?lng=2.35&lat=48.85").json()
    assert data["simulateur_ouvert"] is True
    assert data["rappels_dates_couvert"] == {"rappel": "présent"}


def test_debug_staff_geo_1(rappels):
    client, _ = _client_connecte(nom="staff", is_staff=True, is_active=True)
    data = client.get("/simulateur/debug/?lng=2.35&lat=48.85&geo=1").json()
    assert data["simulateur_ouvert"] is False
    assert data["rappels_dates_couvert"] == {"rappel": "présent"}


def test_debug_anonyme_geo_1_sans_rappels(client, rappels):
    data = client.get("/simulateur/debug/?lng=2.35&lat=48.85&geo=1").json()
    assert data["simulateur_ouvert"] is False
    assert data["rappels_dates_couvert"] == {}


def test_debug_sans_lockdown_anonyme_sans_geo(client, rappels):
    data = client.get("/simulateur/debug/?lng=2.35&lat=48.85").json()
    assert data["simulateur_ouvert"] is True
    assert data["rappels_dates_couvert"] == {"rappel": "présent"}


@pytest.mark.parametrize("query", ["", "?lng=2.35", "?lng=abc&lat=48.85"])
def test_debug_parametres_absents_400(client, query):
    assert client.get(f"/simulateur/debug/{query}").status_code == 400


# --- Site fermé derrière la connexion, racine publique (environnements réels)


def test_site_ferme_racine_anonyme_departement_ferme(
    client, site_ferme, moulinette_espion
):
    resp = client.get(f"/?{PARIS}{CHAMPS}")
    _assert_etat_ferme(resp, "Île-de-France", "11")
    assert not moulinette_espion.called


def test_site_ferme_racine_anonyme_departement_ouvert(
    client, site_ferme, moulinette_espion
):
    resp = client.get(f"/?{MARNE}{CHAMPS}")
    assert resp.status_code == 200
    assert moulinette_espion.called
    assert resp.context["afficher_resultat"] is True
    assert "departement_ferme" not in resp.context


def test_site_ferme_simulateur_anonyme_redirige(client, site_ferme, moulinette_espion):
    resp = client.get(f"/simulateur/?{PARIS}{CHAMPS}")
    assert resp.status_code == 302
    assert resp["Location"].startswith(url_connexion())
    assert not moulinette_espion.called


@pytest.mark.parametrize("chemin", ["/", "/simulateur/"])
def test_site_ferme_staff_departement_ferme(site_ferme, moulinette_espion, chemin):
    client, _ = _client_connecte(nom="staff", is_staff=True, is_active=True)
    resp = client.get(f"{chemin}?{PARIS}{CHAMPS}")
    assert resp.status_code == 200
    assert moulinette_espion.called
    assert resp.context["afficher_resultat"] is True
    assert "departement_ferme" not in resp.context


# --- Fonctions -------------------------------------------------------------


def test_departement_du_point():
    assert departement_du_point("2.35", "48.85") == "75"
    assert departement_du_point(4.0, 49.2) == "51"
    assert departement_du_point("-30", "30") is None


@pytest.mark.parametrize(
    "lng,lat",
    [
        (None, None),
        ("", ""),
        ("abc", "48.85"),
        ("nan", "48.85"),
        ("2.35", "inf"),
        ("1e400", "48.85"),
        ("180.0001", "48.85"),
        ("-180.0001", "48.85"),
        ("2.35", "90.0001"),
        ("2.35", "-90.0001"),
        ([], {}),
    ],
)
def test_departement_du_point_valeurs_invalides(lng, lat):
    assert departement_du_point(lng, lat) is None


def test_can_access_closed_departments():
    def compte(**champs):
        return User(email="x@test.local", **champs)

    assert can_access_closed_departments(None) is False
    assert can_access_closed_departments(AnonymousUser()) is False
    assert (
        can_access_closed_departments(compte(is_staff=False, is_active=True)) is False
    )
    assert (
        can_access_closed_departments(compte(is_staff=True, is_active=False)) is False
    )
    assert can_access_closed_departments(compte(is_staff=True, is_active=True)) is True
    assert (
        can_access_closed_departments(
            compte(is_staff=True, is_superuser=True, is_active=True)
        )
        is True
    )
    # Superuser sans droit staff : pas de passage (règle staff stricte).
    assert (
        can_access_closed_departments(
            compte(is_staff=False, is_superuser=True, is_active=True)
        )
        is False
    )


def test_can_access_closed_departments_observateur():
    user = User.objects.create(email="obs@test.local", is_staff=True, is_active=True)
    user.groups.add(Group.objects.get_or_create(name=EXTERNAL_OBSERVATOR_GROUP)[0])
    assert can_access_closed_departments(user) is True

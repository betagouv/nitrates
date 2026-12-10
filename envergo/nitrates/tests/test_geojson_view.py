"""Tests de la vue GeoJSON ZV : sert les polygones simplifiés pour Leaflet."""

import pytest
from django.contrib.gis.geos import MultiPolygon, Polygon
from django.core.cache import cache
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from envergo.geodata.models import MAP_TYPES, Map, Zone

pytestmark = [pytest.mark.django_db, pytest.mark.urls("config.urls_nitrates")]


@pytest.fixture(autouse=True)
def clear_cache():
    """La vue GeoJSON est cachée 24h en prod, on vide le cache entre tests."""
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def zv_map():
    m = Map.objects.create(
        name="ZV test",
        map_type=MAP_TYPES.zv_nitrates,
        description="test",
        expected_geometries=2,
    )
    # Codes bassins fictifs (pas dans BASSIN_NAMES) pour que la vue retombe
    # sur le nom du shapefile.
    Zone.objects.create(
        map=m,
        geometry=MultiPolygon(
            Polygon(((0, 0), (1, 0), (1, 1), (0, 1), (0, 0))),
            srid=4326,
        ),
        attributes={"NomZoneVul": "ZV A", "CdEuBassin": "TEST_A"},
    )
    Zone.objects.create(
        map=m,
        geometry=MultiPolygon(
            Polygon(((2, 2), (3, 2), (3, 3), (2, 3), (2, 2))),
            srid=4326,
        ),
        attributes={"NomZoneVul": "ZV B", "CdEuBassin": "TEST_B"},
    )
    return m


def test_zv_geojson_empty_when_no_zone(client):
    resp = client.get(reverse("nitrates_zv_geojson"))
    assert resp.status_code == 200
    data = resp.json()
    assert data["type"] == "FeatureCollection"
    assert data["features"] == []


def test_zv_geojson_returns_features(client, zv_map):
    resp = client.get(reverse("nitrates_zv_geojson"))
    assert resp.status_code == 200
    data = resp.json()
    assert data["type"] == "FeatureCollection"
    assert len(data["features"]) == 2
    noms = sorted(f["properties"]["nom"] for f in data["features"])
    assert noms == ["ZV A", "ZV B"]


def test_zv_geojson_features_have_geometry(client, zv_map):
    resp = client.get(reverse("nitrates_zv_geojson"))
    feat = resp.json()["features"][0]
    assert feat["type"] == "Feature"
    assert feat["geometry"]["type"] in ("Polygon", "MultiPolygon")
    assert "coordinates" in feat["geometry"]


def test_zv_geojson_only_returns_zv_type(client, zv_map):
    """Ne renvoie pas les zones d'autres map_types (ex: rpg_parcelle)."""
    rpg = Map.objects.create(
        name="RPG test",
        map_type=MAP_TYPES.rpg_parcelle,
        description="test",
        expected_geometries=1,
    )
    Zone.objects.create(
        map=rpg,
        geometry=MultiPolygon(
            Polygon(((10, 10), (11, 10), (11, 11), (10, 11), (10, 10))),
            srid=4326,
        ),
        attributes={"ID_PARCEL": "P1"},
    )
    resp = client.get(reverse("nitrates_zv_geojson"))
    data = resp.json()
    # Toujours 2 features ZV, jamais la parcelle RPG.
    assert len(data["features"]) == 2


# ─── Query string (refs #705) ────────────────────────────────────────────────
# Les couches ne lisent aucun paramètre : toute query string est redirigée vers
# l'adresse nue avant cache_page, sans calcul PostGIS.

COUCHES = ["/geojson/zv/", "/geojson/zar/"]


def _requetes_de_simplification(contexte):
    return [
        q["sql"]
        for q in contexte.captured_queries
        if "ST_SimplifyPreserveTopology" in q["sql"]
    ]


@pytest.mark.parametrize("adresse", COUCHES)
def test_query_string_redirigee_sans_calcul(client, zv_map, adresse):
    with CaptureQueriesContext(connection) as contexte:
        resp = client.get(adresse + "?x=1")
    assert resp.status_code == 301
    assert resp["Location"] == adresse
    assert _requetes_de_simplification(contexte) == []


@pytest.mark.parametrize("adresse", COUCHES)
def test_query_strings_differentes_aucun_calcul(client, zv_map, adresse):
    with CaptureQueriesContext(connection) as contexte:
        r1 = client.get(adresse, {"a": "1"})
        r2 = client.get(adresse, {"b": "2"})
    assert (r1.status_code, r2.status_code) == (301, 301)
    assert _requetes_de_simplification(contexte) == []


@pytest.mark.parametrize("adresse", COUCHES)
def test_adresse_nue_calcule_et_sert_le_geojson(client, zv_map, adresse):
    with CaptureQueriesContext(connection) as contexte:
        resp = client.get(adresse)
    assert resp.status_code == 200
    assert resp.json()["type"] == "FeatureCollection"
    # Garde-fou des tests ci-dessus : le calcul est bien détecté quand il a lieu.
    assert len(_requetes_de_simplification(contexte)) == 1


@pytest.mark.parametrize("adresse", COUCHES)
def test_query_string_vide_servie_normalement(client, zv_map, adresse):
    with CaptureQueriesContext(connection) as contexte:
        resp = client.get(adresse + "?")
    assert resp.status_code == 200
    assert resp.json()["type"] == "FeatureCollection"
    assert len(_requetes_de_simplification(contexte)) == 1


def test_redirection_ne_remplit_pas_le_cache(client, zv_map):
    """La requête avec query string ne laisse rien en cache : l'adresse nue
    qui suit fait le calcul, puis la suivante est servie par le cache."""
    assert client.get("/geojson/zv/?v=2").status_code == 301
    with CaptureQueriesContext(connection) as contexte:
        assert client.get("/geojson/zv/").status_code == 200
        assert client.get("/geojson/zv/").status_code == 200
    assert len(_requetes_de_simplification(contexte)) == 1

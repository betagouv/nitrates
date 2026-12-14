"""Tests du mapping commune INSEE -> classification zone montagne D113-14
+ integration via l'ArbreDecisionEvaluator (parcours complet)."""

import pytest
from django.contrib.gis.geos import MultiPolygon, Polygon

from envergo.evaluations.models import RESULTS
from envergo.geodata.models import MAP_TYPES, Department, Map, Zone
from envergo.moulinette.models import Criterion, Regulation
from envergo.nitrates.models import MoulinetteNitrates
from envergo.nitrates.zonage_montagne import _mapping, zonage_montagne_pour_commune


def test_mapping_charge_5781_communes_montagne():
    """Le CSV juriste contient 5789 communes flaggees zone_montagne=C,
    plus les 4 communes du Cantal retablies le 01/01/2025 (#731), moins
    les 12 anciens codes de communes fusionnees (#732). Si ce nombre
    change apres une mise a jour de l'asset, ce test signale qu'il faut
    revoir les valeurs attendues dans l'arbre."""
    nb_montagne = sum(1 for v in _mapping().values() if v["montagne"])
    assert nb_montagne == 5781


# Codes INSEE de communes fusionnees ou deleguees (COG 2025), retires du
# CSV en #732 : le geocodage renvoie toujours le code de la commune actuelle.
CODES_PERIMES_MONTAGNE = (
    "01330",
    "02311",
    "08294",
    "08300",
    "09287",
    "12076",
    "14011",
    "14300",
    "14623",
    "16147",
    "16226",
    "16238",
    "16355",
    "17334",
    "19223",
    "19230",
    "22027",
    "22043",
    "22200",
    "22309",
    "23023",
    "25297",
    "25303",
    "25347",
    "25398",
    "25533",
    "25620",
    "26371",
    "28025",
    "28276",
    "30094",
    "32067",
    "32260",
    "32413",
    "33409",
    "34093",
    "39474",
    "39548",
    "42072",
    "42109",
    "42252",
    "46217",
    "49069",
    "51205",
    "59070",
    "61017",
    "61188",
    "61192",
    "61310",
    "62461",
    "62549",
    "62743",
    "63330",
    "69159",
    "70264",
    "70530",
    "70557",
    "71131",
    "72287",
    "72298",
    "76358",
    "79060",
    "79180",
    "79205",
    "79212",
    "80830",
    "85021",
    "85233",
    "88393",
    "93059",
)


def test_csv_montagne_sans_code_perime():
    perimes = set(CODES_PERIMES_MONTAGNE) & set(_mapping())
    assert not perimes


@pytest.mark.parametrize(
    "code,attendu",
    [
        # Conques-en-Rouergue, code 12076 jusqu'au 04/03/2024 (#731)
        ("12218", "montagne_note_7"),
        # Retablies le 01/01/2025, ex Neussargues en Pinatelle (C) (#731)
        ("15031", "montagne_note_6"),
        ("15035", "montagne_note_6"),
        ("15047", "montagne_note_6"),
        ("15171", "montagne_note_6"),
        ("15141", "montagne_note_6"),
    ],
)
def test_communes_recodees_ou_retablies_en_montagne(code, attendu):
    assert zonage_montagne_pour_commune(code) == attendu


def test_paca_dept_04_renvoie_note_7():
    # Aiglun (04001), region 93 PACA -> Note 7
    assert zonage_montagne_pour_commune("04001") == "montagne_note_7"


def test_aquitaine_dept_64_renvoie_note_7():
    # Accous (64006), dept 64 dans la liste Aquitaine note_7
    assert zonage_montagne_pour_commune("64006") == "montagne_note_7"


def test_savoie_dept_73_renvoie_note_6():
    # Aiguebelette-le-Lac (73001), region 84 Auvergne-Rhone-Alpes
    # -> montagne mais pas note_7
    assert zonage_montagne_pour_commune("73001") == "montagne_note_6"


def test_commune_non_montagne_renvoie_non_montagne():
    # Trois Lacs (27676), Normandie : pas en montagne
    assert zonage_montagne_pour_commune("27676") == "non_montagne"


def test_code_insee_inconnu_renvoie_non_montagne():
    """Si le code INSEE est absent du CSV (ex : nouvelle commune,
    fusion) on retourne `non_montagne` plutot que de planter."""
    assert zonage_montagne_pour_commune("99999") == "non_montagne"


def test_code_insee_none_renvoie_non_montagne():
    assert zonage_montagne_pour_commune(None) == "non_montagne"


def test_code_insee_vide_renvoie_non_montagne():
    assert zonage_montagne_pour_commune("") == "non_montagne"


@pytest.mark.parametrize(
    "code,attendu",
    [
        ("04001", "montagne_note_7"),  # PACA
        ("64006", "montagne_note_7"),  # Aquitaine 64
        ("73001", "montagne_note_6"),  # ARA
        ("27676", "non_montagne"),
    ],
)
def test_zonage_montagne_param(code, attendu):
    assert zonage_montagne_pour_commune(code) == attendu


# ─── Tests d'integration : parcours complet via ArbreDecisionEvaluator ──────


@pytest.fixture
def setup_zv_marne(db):
    """Setup minimal pour un parcours en ZV : dept Marne + map ZV
    couvrant Reims + regulation/criterion attaches a la map. Le
    code_insee, lui, est juste dans les query params (pas dependant
    d'un dataset PostGIS pour la zone montagne)."""
    Department.objects.create(
        department="51",
        geometry=MultiPolygon(Polygon.from_bbox((3.5, 48.7, 5.0, 49.7))),
    )
    m, _ = Map.objects.get_or_create(
        map_type=MAP_TYPES.zv_nitrates,
        defaults={"name": "ZV test", "description": "test"},
    )
    Zone.objects.create(
        map=m,
        geometry=MultiPolygon(Polygon.from_bbox((3.5, 48.7, 5.0, 49.7))),
        attributes={"CdEuBassin": "FRB1", "NomZoneVul": "Test"},
    )
    regulation, _ = Regulation.objects.get_or_create(
        regulation="directive_nitrates",
        defaults={
            "evaluator": (
                "envergo.nitrates.regulations.directive_nitrates."
                "DirectiveNitratesEvaluator"
            ),
        },
    )
    Criterion.objects.get_or_create(
        regulation=regulation,
        evaluator=(
            "envergo.nitrates.regulations.arbre_decision.ArbreDecisionEvaluator"
        ),
        defaults={
            "backend_title": "Arbre decision",
            "title": "Periodes epandage",
            "activation_map": m,
        },
    )
    return m


def _evaluator(mou):
    regulation = list(mou.regulations)[0]
    crit = list(regulation.criteria.all())[0]
    return crit._evaluator


@pytest.mark.parametrize(
    "code_insee,regle_attendue",
    [
        # PACA -> note_7 -> regle interdiction 01/10 - 15/02
        ("04001", "r_prairie_plus_6_type_III_montagne_note7"),
        # Savoie -> note_6 -> regle interdiction 01/10 - 28/02
        ("73001", "r_prairie_plus_6_type_III_montagne_note6"),
        # Marne (51XXX) -> non_montagne
        ("51454", "r_prairie_plus_6_type_III"),
    ],
)
def test_parcours_prairie_III_resoud_zone_montagne(
    setup_zv_marne, code_insee, regle_attendue
):
    """Le parcours d'une prairie de plus de 6 mois en type_III doit
    atteindre la regle correspondant a la zone montagne (note_7,
    note_6 ou non_montagne) selon le code INSEE pousse par le front."""
    mou = MoulinetteNitrates(
        form_kwargs={
            "data": {
                "lng": 4.0345,
                "lat": 49.2583,
                "code_insee": code_insee,
                "occupation_sol": "culture_principale",
                "sous_culture": "prairie_plus_6_mois",
                "type_fertilisant": "type_III",
            }
        }
    )
    ev = _evaluator(mou)
    assert ev.result == RESULTS.interdit
    assert ev.regle is not None
    assert ev.regle.regle_id == regle_attendue


def test_parcours_prairie_III_sans_code_insee_renvoie_non_montagne(setup_zv_marne):
    """Si le code INSEE est absent (ex : utilisateur n'a pas cliqué sur
    la carte), on retombe par defaut sur `non_montagne` plutot que de
    bloquer le parcours."""
    mou = MoulinetteNitrates(
        form_kwargs={
            "data": {
                "lng": 4.0345,
                "lat": 49.2583,
                "occupation_sol": "culture_principale",
                "sous_culture": "prairie_plus_6_mois",
                "type_fertilisant": "type_III",
            }
        }
    )
    ev = _evaluator(mou)
    assert ev.regle is not None
    assert ev.regle.regle_id == "r_prairie_plus_6_type_III"

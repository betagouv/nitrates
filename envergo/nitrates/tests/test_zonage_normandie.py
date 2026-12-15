"""Tests des zonages du PAR 7 Normandie : sous-zonage Sélune / Couesnon
(annexe 2) et territoires « Est » / « Ouest » (annexe 1)."""

from collections import Counter

import pytest

from envergo.nitrates.yaml_admin.catalogue_refs import ResolveContext, get_resolver
from envergo.nitrates.zonage_normandie import (
    _CSV_SELUNE_COUESNON,
    _CSV_TERRITOIRES,
    _communes_selune_couesnon,
    _territoires,
    est_zone_selune_couesnon_normandie,
    territoire_normandie,
)


def test_csv_presents():
    assert _CSV_SELUNE_COUESNON.exists()
    assert _CSV_TERRITOIRES.exists()


def test_selune_couesnon_56_communes_de_la_manche():
    """L'annexe 2 liste 56 communes, toutes dans la Manche : 48 dans le bassin
    de la Sélune, 4 dans celui du Couesnon, 4 dans les deux."""
    communes = _communes_selune_couesnon()
    assert len(communes) == 56
    assert {code[:2] for code in communes} == {"50"}
    assert Counter(communes.values()) == {
        "selune": 48,
        "couesnon": 4,
        "couesnon_et_selune": 4,
    }


def test_territoires_departements_entiers():
    assert _territoires()["departements"] == {"27": "est", "76": "est", "50": "ouest"}


def test_territoires_calvados_et_orne_listes_commune_par_commune():
    """Calvados et Orne sont partagés entre les deux territoires : chaque
    commune est listée, les deux territoires explicitement (pas de complément
    calculé à la volée)."""
    communes = _territoires()["communes"]
    compte = Counter((code[:2], territoire) for code, territoire in communes.items())
    assert compte == {
        ("14", "est"): 441,
        ("14", "ouest"): 85,
        ("61", "est"): 245,
        ("61", "ouest"): 136,
    }


def test_sous_zonage_selune_couesnon_tout_en_territoire_ouest():
    """La Manche est en territoire « Ouest » : le sous-zonage ne peut pas se
    superposer aux mesures des zones d'actions renforcées du territoire « Est »."""
    assert {territoire_normandie(c) for c in _communes_selune_couesnon()} == {"ouest"}


@pytest.mark.parametrize(
    "code_insee, attendu",
    [
        ("50168", True),  # Ducey-Les Chéris (Sélune)
        ("50353", True),  # Le Mont-Saint-Michel (Couesnon)
        ("50487", True),  # Saint-James (les deux bassins)
        ("50502", False),  # Saint-Lô, Manche hors sous-zonage
        ("35238", False),  # Rennes
        ("", False),
        (None, False),
    ],
)
def test_est_zone_selune_couesnon_normandie(code_insee, attendu):
    assert est_zone_selune_couesnon_normandie(code_insee) is attendu


@pytest.mark.parametrize(
    "code_insee, attendu",
    [
        ("76540", "est"),  # Rouen
        ("27229", "est"),  # Évreux
        ("50129", "ouest"),  # Cherbourg-en-Cotentin
        ("14118", "est"),  # Caen (Plaine de Caen et de Falaise)
        ("14047", "est"),  # Bayeux (Bessin)
        ("14762", "ouest"),  # Vire Normandie (Bocage)
        ("61001", "est"),  # Alençon (Plaines d'Alençon et d'Argentan)
        ("61169", "ouest"),  # Flers (Bocage ornais)
        ("61294", "est"),  # Mortrée, à cheval, majoritairement Est
        ("14150", "est"),  # Cesny-les-Sources, à cheval, majoritairement Est
        ("14999", None),  # commune inconnue du Calvados : pas de repli
        ("51046", None),  # Beine-Nauroy (Grand Est)
        ("", None),
        (None, None),
    ],
)
def test_territoire_normandie(code_insee, attendu):
    assert territoire_normandie(code_insee) == attendu


def test_resolveurs_catalogue_branches():
    selune = get_resolver("zone_selune_couesnon_normandie")
    assert selune is not None
    assert selune.valeurs_branches == ("True", "False")
    assert selune.resolve(ResolveContext(code_insee="50168", lng_lat=None)) is True
    assert selune.resolve(ResolveContext(code_insee="76540", lng_lat=None)) is False

    territoire = get_resolver("zone_territoire_normandie")
    assert territoire is not None
    assert territoire.valeurs_branches == ("est", "ouest")
    assert territoire.resolve(ResolveContext(code_insee="76540", lng_lat=None)) == "est"
    assert (
        territoire.resolve(ResolveContext(code_insee="50168", lng_lat=None)) == "ouest"
    )
    assert territoire.resolve(ResolveContext(code_insee=None, lng_lat=None)) is None

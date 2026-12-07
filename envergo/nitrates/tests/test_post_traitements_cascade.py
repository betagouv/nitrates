"""Post-traitements (#703) dans la cascade réelle : les règles d'un arbre
régional s'appliquent à la feuille finale même quand elle vient du PAN, dans
le simulateur (évaluateur) comme dans la matrice."""

from types import SimpleNamespace

import pytest
from django.contrib.gis.geos import MultiPolygon, Polygon

from envergo.evaluations.models import RESULTS
from envergo.nitrates.matrice import evaluer_combinaison
from envergo.nitrates.models import DecisionTree
from envergo.nitrates.tests import test_cascade_overrides as squelette

pytestmark = pytest.mark.django_db

# Fixture et arbres squelette de la cascade PAN / PAR / ZAR (Reims, région 44).
cascade = squelette.cascade
_evaluateur = squelette._evaluateur
_noeud_occupation = squelette._noeud_occupation
_regle = squelette._regle

CULTURE = "occupation_sol == 'culture_principale'"


def _poser(nom, regles):
    arbre = DecisionTree.objects.get(name=nom)
    arbre.contenu = {**arbre.contenu, "post_traitements": regles}
    arbre.save(update_fields=["contenu"])


def _hors_zar(cascade):
    """Sort Reims de la couche ZAR : la parcelle reste en région 44."""
    zone = cascade["zar_zone"]
    zone.geometry = MultiPolygon(Polygon.from_bbox((3.5, 48.7, 3.6, 48.8)))
    zone.save(update_fields=["geometry"])


def test_regle_du_par_appliquee_a_une_feuille_du_pan(cascade):
    """Le PAR n'a aucune branche culture_principale : la feuille vient du PAN,
    le post-traitement du PAR s'y applique quand même."""
    _poser("par", [{"id": "pt_par", "si": CULTURE, "ajouter_pc": ["pc_par"]}])
    _hors_zar(cascade)
    ev = _evaluateur(occupation_sol="culture_principale")
    assert ev.regle.regle_id == "r_pan_culture"
    assert ev.arbre_matche.name == "pan"
    assert ev.regle.codes_prescription == ["pc_par"]
    assert [(t["id"], t["scope"], t["statut"]) for t in ev.post_traitements] == [
        ("pt_par", "region", "appliquee")
    ]


def test_condition_fausse_et_feuille_d_une_autre_branche(cascade):
    _poser("par", [{"id": "pt_par", "si": CULTURE, "ajouter_pc": ["pc_par"]}])
    ev = _evaluateur(occupation_sol="prairie")
    assert ev.regle.regle_id == "r_zar_prairie"
    assert ev.regle.codes_prescription == []
    assert ev.post_traitements[0]["statut"] == "non_declenchee"


def test_zar_passe_apres_le_par_et_seulement_en_zar(cascade):
    _poser("par", [{"id": "pt_par", "si": "True", "ajouter_pc": ["pc_par"]}])
    _poser(
        "zar",
        [
            {
                "id": "pt_zar",
                "si": "en_zar and region_code == '44'",
                "remplacer_pc": {"pc_par": "pc_zar"},
            }
        ],
    )
    ev = _evaluateur(occupation_sol="culture_principale")
    assert ev.regle.codes_prescription == ["pc_zar"]
    assert [t["id"] for t in ev.post_traitements] == ["pt_par", "pt_zar"]

    # Hors de la couche ZAR, l'arbre ZAR n'est pas candidat : ses règles non plus.
    _hors_zar(cascade)
    ev = _evaluateur(occupation_sol="culture_principale")
    assert ev.regle.codes_prescription == ["pc_par"]
    assert [t["id"] for t in ev.post_traitements] == ["pt_par"]


def test_en_zar_ne_se_force_pas_par_la_query_string(cascade):
    _poser("par", [{"id": "pt_par", "si": "en_zar", "ajouter_pc": ["pc_par"]}])
    _hors_zar(cascade)
    ev = _evaluateur(occupation_sol="culture_principale", en_zar="True")
    assert ev.regle.codes_prescription == []


def test_periode_ajoutee_change_le_calendrier_et_le_statut(cascade):
    """Feuille PAN sous condition toute l'année + interdiction hivernale du
    PAR : calendrier réécrit, feuille mixte, statut interdit."""
    pan = DecisionTree.objects.get(name="pan")
    pan.contenu = _noeud_occupation(
        [
            _regle("r_pan_prairie", "prairie"),
            {
                "valeur": "culture_principale",
                "regle": {
                    "id": "r_pan_culture",
                    "type": "autorisation_sous_condition",
                },
            },
        ]
    )
    pan.save(update_fields=["contenu"])
    ev = _evaluateur(occupation_sol="culture_principale")
    assert ev.result == RESULTS.action_requise

    _poser(
        "par",
        [
            {
                "id": "pt_hiver",
                "si": CULTURE,
                "periodes": [{"du": "15/12", "au": "15/01", "regime": "interdiction"}],
            }
        ],
    )
    ev = _evaluateur(occupation_sol="culture_principale")
    assert ev.regle.type == "mixte"
    assert ev.regle.periodes == [
        {"du": "15/12", "au": "15/01", "regime": "interdiction"},
        {"du": "16/01", "au": "14/12", "regime": "autorisation_sous_condition"},
    ]
    assert ev.result == RESULTS.interdit
    # Le contenu de l'arbre en base n'a pas bougé.
    pan.refresh_from_db()
    assert (
        "periodes"
        not in pan.contenu["arbre"]["noeud"]["branches"][0]["noeud"]["branches"][1][
            "regle"
        ]
    )


def test_sans_post_traitement_rien_ne_change(cascade):
    ev = _evaluateur(occupation_sol="culture_principale")
    assert ev.regle.regle_id == "r_pan_culture"
    assert ev.regle.type == "interdiction"
    assert ev.post_traitements == []


def test_la_matrice_applique_les_memes_regles():
    """La matrice rejoue la cascade sans géo : même feuille finale que le
    simulateur, variables du moteur fournies par l'appelant."""
    pan = SimpleNamespace(
        pk=1,
        name="pan",
        scope="national",
        weight=1,
        contenu=_noeud_occupation([_regle("r_pan_culture", "culture_principale")]),
    )
    par = SimpleNamespace(
        pk=2,
        name="par",
        scope="region",
        weight=10,
        contenu={
            **_noeud_occupation([_regle("r_par_prairie", "prairie")]),
            "post_traitements": [
                {
                    "id": "pt_par",
                    "si": "region_code == '84' and not en_zar",
                    "ajouter_pc": ["pc_par"],
                }
            ],
        },
    )
    contexte = {"en_zone_vulnerable": True, "occupation_sol": "culture_principale"}
    issue = evaluer_combinaison(
        [par, pan], contexte, variables={"en_zar": False, "region_code": "84"}
    )
    assert issue["resultat"].regle_id == "r_pan_culture"
    assert issue["resultat"].codes_prescription == ["pc_par"]
    # Sans variables (appel historique), la règle ne se déclenche pas.
    issue = evaluer_combinaison([par, pan], contexte)
    assert issue["resultat"].codes_prescription == []

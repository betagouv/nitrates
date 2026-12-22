"""Patch de renvoi `retirer_code_prescription` (#756) : la feuille atteinte
n'affiche plus une PC de base, sans recopier la branche du PAN."""

import pytest
from django.template.loader import render_to_string

from envergo.nitrates.views_admin_yaml_edit import _parse_patch, _parse_patch_pc
from envergo.nitrates.yaml_admin.suppression_pc import emplacements, retirer
from envergo.nitrates.yaml_admin.usages_pc import _patcher
from envergo.nitrates.yaml_tree.parcours import (
    Resultat,
    appliquer_patch,
    codes_prescription_periode,
)


def _res(codes, periodes=None):
    return Resultat(
        regle_id="r",
        type="interdiction",
        codes_prescription=list(codes),
        periodes=periodes or [],
    )


def test_retrait_d_une_pc_de_la_feuille():
    res = _res(["pc4", "pc12"])
    appliquer_patch(res, {"retirer_code_prescription": ["pc12"]})
    assert res.codes_prescription == ["pc4"]


def test_retrait_sans_effet_si_la_feuille_ne_porte_pas_la_pc():
    res = _res(["pc4"])
    appliquer_patch(res, {"retirer_code_prescription": ["pc12"]})
    assert res.codes_prescription == ["pc4"]
    res = _res([])
    appliquer_patch(res, {"retirer_code_prescription": ["pc12"]})
    assert res.codes_prescription == []


def test_retrait_de_la_seule_pc_laisse_une_feuille_sans_prescription():
    res = _res(["pc12"])
    appliquer_patch(res, {"retirer_code_prescription": ["pc12"]})
    assert res.codes_prescription == []


def test_retrait_aussi_sur_une_pc_posee_sur_une_periode():
    """#729 : la PC peut etre portee par une periode, le retrait la vise aussi."""
    periodes = [
        {"du": "01/07", "au": "31/08", "codes_prescription": ["pc6", "pc12"]},
        {"du": "01/09", "au": "31/01", "codes_prescription": ["pc12"]},
        {"du": "01/02", "au": "28/02"},
    ]
    res = _res(["pc4"], periodes)
    appliquer_patch(res, {"retirer_code_prescription": ["pc12"]})
    assert [codes_prescription_periode(p) for p in res.periodes] == [["pc6"], [], []]
    assert res.codes_prescription_periodes == ["pc6"]
    # la periode d'origine (arbre en cache) n'est pas modifiee
    assert periodes[1]["codes_prescription"] == ["pc12"]


def test_retrait_combine_avec_remplacement_et_ajout():
    res = _res(["pc1", "pc12", "pc13"])
    appliquer_patch(
        res,
        {
            "retirer_code_prescription": ["pc12"],
            "code_prescription": {"pc13": "pc14"},
            "ajouter_code_prescription": ["pc_x"],
        },
    )
    assert res.codes_prescription == ["pc1", "pc14", "pc_x"]


def test_usages_pc_voit_le_retrait():
    assert _patcher(["pc4", "pc12"], ({"retirer_code_prescription": ["pc12"]},)) == [
        "pc4"
    ]


def test_editeur_lit_les_lignes_de_retrait():
    assert _parse_patch("pc13 -> pc14\n+ pc_x\n- pc12\n- 15\n- pc12\n") == {
        "code_prescription": {"pc13": "pc14"},
        "ajouter_code_prescription": ["pc_x"],
        "retirer_code_prescription": ["pc12", "pc15"],
    }
    assert _parse_patch("- pc12") == {"retirer_code_prescription": ["pc12"]}
    # une ligne de retrait n'est jamais lue comme un remplacement
    assert _parse_patch_pc("- pc12\n+ pc_x") == {}
    assert _parse_patch("-> pc12") == {}


def test_editeur_tirets_typographiques_et_lignes_melangees():
    """Le signe moins affiché dans l'arbre (U+2212) se recolle tel quel."""
    assert _parse_patch("\u2212 pc12\n\u2013 pc13\n\u2014 pc14") == {
        "retirer_code_prescription": ["pc12", "pc13", "pc14"]
    }
    # une ligne qui mélange retrait et remplacement ne veut rien dire
    assert _parse_patch("- pc12 -> pc14") == {}
    assert _parse_patch_pc("- pc12 -> pc14\n+ pc1 : pc2") == {}


def test_patch_contradictoire_refuse_a_l_enregistrement_de_la_branche():
    from envergo.nitrates.yaml_admin.grammar import validate_node_local

    branche = {
        "valeur": "a",
        "renvoi_arbre": "national",
        "patch": {
            "retirer_code_prescription": ["pc12"],
            "ajouter_code_prescription": ["pc12"],
        },
    }
    res = validate_node_local(branche, "branche")
    assert not res.ok
    assert (
        res.errors[0].field == "patch" and "à la fois retiré" in res.errors[0].message
    )
    branche["patch"] = {"retirer_code_prescription": ["pc12"]}
    assert validate_node_local(branche, "branche").ok


def _contenu():
    return {
        "arbre": {
            "noeud": {
                "id": "q",
                "branches": [
                    {
                        "valeur": "a",
                        "renvoi_arbre": "national",
                        "patch": {"retirer_code_prescription": ["pc12", "pc13"]},
                    },
                    {
                        "valeur": "b",
                        "renvoi_arbre": "national",
                        "patch": {"retirer_code_prescription": ["pc12"]},
                    },
                ],
            }
        }
    }


def test_supprimer_une_pc_nettoie_les_retraits_des_renvois():
    """#715 : supprimer une PC la retire des arbres, y compris d'un retrait."""
    contenu = _contenu()
    trouves = emplacements(contenu, "pc12")
    assert [t["quoi"] for t in trouves] == ["retrait d'un renvoi"] * 2
    assert trouves[0]["avant"] == ["- pc12"]
    assert retirer(contenu, "pc12") == 2
    branches = contenu["arbre"]["noeud"]["branches"]
    assert branches[0]["patch"] == {"retirer_code_prescription": ["pc13"]}
    # patch vide : la cle disparait de la branche
    assert "patch" not in branches[1]
    assert emplacements(contenu, "pc12") == []


@pytest.mark.urls("config.urls_nitrates")
def test_l_arbre_affiche_remplacements_ajouts_et_retraits():
    html = render_to_string(
        "nitrates_admin/yaml_tree/forms/_patch_pc.html",
        {
            "patch": {
                "code_prescription": {"pc13": "pc14"},
                "ajouter_code_prescription": ["pc_x"],
                "retirer_code_prescription": ["pc12"],
            }
        },
    )
    assert "patch PC" in html
    assert "pc13" in html and "pc14" in html
    assert "+ " in html and "pc_x" in html
    assert "yaml-tree__patch-pc--retrait" in html and "pc12" in html
    assert (
        render_to_string(
            "nitrates_admin/yaml_tree/forms/_patch_pc.html", {"patch": None}
        ).strip()
        == ""
    )

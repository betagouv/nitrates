"""Patch de renvoi `ajouter_code_prescription` : ajoute une PC sur la feuille
atteinte, quelle qu'elle soit (ex PC régionale posée sur une branche du PAN)."""

from envergo.nitrates.views_admin_yaml_edit import _parse_patch
from envergo.nitrates.yaml_admin.usages_pc import _patcher
from envergo.nitrates.yaml_tree.parcours import Resultat, appliquer_patch


def _res(codes):
    return Resultat(regle_id="r", type="interdiction", codes_prescription=list(codes))


def test_ajout_sur_une_feuille_avec_et_sans_pc():
    res = _res(["pc4", "pc13"])
    appliquer_patch(res, {"ajouter_code_prescription": ["pc_x"]})
    assert res.codes_prescription == ["pc4", "pc13", "pc_x"]
    res = _res([])
    appliquer_patch(res, {"ajouter_code_prescription": ["pc_x"]})
    assert res.codes_prescription == ["pc_x"]


def test_ajout_sans_doublon_et_apres_remap():
    res = _res(["pc12", "pc_x"])
    appliquer_patch(
        res,
        {"code_prescription": {"pc12": "pc14"}, "ajouter_code_prescription": ["pc_x"]},
    )
    assert res.codes_prescription == ["pc14", "pc_x"]


def test_usages_pc_voit_l_ajout():
    assert _patcher(["pc4"], ({"ajouter_code_prescription": ["pc_x"]},)) == [
        "pc4",
        "pc_x",
    ]


def test_editeur_lit_les_lignes_d_ajout():
    assert _parse_patch("pc12 -> pc14\n+ pc_x\n+ 13\n") == {
        "code_prescription": {"pc12": "pc14"},
        "ajouter_code_prescription": ["pc_x", "pc13"],
    }
    assert _parse_patch("") == {}

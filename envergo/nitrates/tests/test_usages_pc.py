"""Fiche admin d'une PC : feuilles des arbres ou elle s'affiche."""

import copy
from types import SimpleNamespace

from envergo.nitrates.yaml_admin.usages_pc import situations


def _feuille(rid, codes):
    return {"id": rid, "type": "interdiction", "code_prescription": codes}


PAN = {
    "arbre": {
        "noeud": {
            "id": "n_zvn",
            "type_noeud": "catalogue",
            "champ": "en_zone_vulnerable",
            "branches": [
                {
                    "valeur": True,
                    "noeud": {
                        "id": "q_fert",
                        "type_noeud": "formulaire",
                        "champ": "type_fertilisant",
                        "branches": [
                            {
                                "valeur": "type_II",
                                "libelle": "Type II",
                                "regle": _feuille("r_ii", ["pc4", "pc12"]),
                            },
                            {
                                "valeur": "type_III",
                                "libelle": "Type III",
                                "renvoi_vers": "r_ii",
                                "patch": {"code_prescription": {"pc12": "pc14"}},
                            },
                        ],
                    },
                }
            ],
        }
    }
}

PAR = {
    "arbre": {
        "noeud": {
            "id": "n_zvn",
            "type_noeud": "catalogue",
            "champ": "en_zone_vulnerable",
            "branches": [
                {
                    "valeur": True,
                    "noeud": {
                        "id": "q_couvert",
                        "type_noeud": "formulaire",
                        "champ": "sous_culture",
                        "branches": [
                            {
                                "valeur": "cine_apres_0101",
                                "libelle": "CINE",
                                "renvoi_arbre": "national",
                                "noeud_cible": "q_fert",
                                "patch": {"code_prescription": {"pc12": "pc_x"}},
                            },
                            {"valeur": "cie", "libelle": "CIE", "feuille_vide": True},
                        ],
                    },
                }
            ],
        }
    }
}


def test_situations_suit_les_renvoi_vers_avec_patch():
    par_id = {
        s["regle"]["id"] + "|" + "/".join(s["libelles"]): s for s in situations(PAN)
    }
    assert par_id["r_ii|Type II"]["codes"] == ["pc4", "pc12"]
    assert par_id["r_ii|Type III"]["codes"] == ["pc4", "pc14"]
    assert par_id["r_ii|Type III"]["via_renvoi"] is True


def test_situations_suit_un_renvoi_arbre_cible_avec_patch():
    pan = SimpleNamespace(pk=1, contenu=PAN)
    liste = list(situations(PAR, {"national": pan}))
    codes = {tuple(s["libelles"]): s["codes"] for s in liste}
    assert codes[("CINE", "Type II")] == ["pc4", "pc_x"]
    # Le patch du renvoi_vers interne au PAN s'applique en premier.
    assert codes[("CINE", "Type III")] == ["pc4", "pc14"]
    assert all(s["arbre"] is pan for s in liste)


def test_situations_suit_un_renvoi_arbre_vers_une_regle():
    """#756 : le renvoi vise directement une regle du PAN et en retire une PC."""
    par = copy.deepcopy(PAR)
    branche = par["arbre"]["noeud"]["branches"][0]["noeud"]["branches"][0]
    branche["noeud_cible"] = "r_ii"
    branche["patch"] = {"retirer_code_prescription": ["pc12"]}
    pan = SimpleNamespace(pk=1, contenu=PAN)
    [s] = list(situations(par, {"national": pan}))
    assert s["regle"]["id"] == "r_ii"
    assert s["libelles"] == ("CINE",)
    assert s["codes"] == ["pc4"]
    assert s["arbre"] is pan
    assert s["chemin_ids"] == ("n_zvn", "q_fert")


def test_situations_sans_arbre_cible_ignore_le_renvoi_arbre():
    assert list(situations(PAR)) == []


# ─── Avec la base : arbres actifs, PC, fiche admin ─────────────────────────

import pytest  # noqa: E402
from django.test import Client  # noqa: E402
from django.urls import reverse  # noqa: E402

from envergo.nitrates.models import CodePrescription, DecisionTree  # noqa: E402
from envergo.nitrates.yaml_admin.usages_pc import (  # noqa: E402
    feuilles_ou_apparait,
    url_editeur,
)
from envergo.users.models import User  # noqa: E402


def _pan_avec(codes):
    pan = copy.deepcopy(PAN)
    pan["arbre"]["noeud"]["branches"][0]["noeud"]["branches"][0]["regle"][
        "code_prescription"
    ] = codes
    return pan


@pytest.fixture
def arbres_usages(db):
    DecisionTree.objects.filter(status=DecisionTree.STATUS_ACTIVE).update(
        status=DecisionTree.STATUS_ARCHIVE
    )
    for ident in ("pc4", "pc12", "pc14"):
        CodePrescription.objects.get_or_create(identifiant=ident)
    CodePrescription.objects.create(
        identifiant="pc_x", scope="region", region_code="84", plafond=True
    )
    CodePrescription.objects.create(
        identifiant="pc12_decl_84",
        scope="region",
        region_code="84",
        variante_de=CodePrescription.objects.get(identifiant="pc12"),
    )
    pan = DecisionTree.objects.create(
        name="pan usages",
        status=DecisionTree.STATUS_ACTIVE,
        weight=1,
        contenu=_pan_avec(["pc4", "pc12"]),
    )
    par = DecisionTree.objects.create(
        name="par usages",
        status=DecisionTree.STATUS_ACTIVE,
        scope=DecisionTree.SCOPE_REGION,
        region_code="84",
        weight=10,
        contenu=copy.deepcopy(PAR),
    )
    return pan, par


def test_pc_regionale_autonome_atteinte_par_le_patch_du_par(arbres_usages):
    pan, par = arbres_usages
    usages = feuilles_ou_apparait(CodePrescription.objects.get(identifiant="pc_x"))
    assert [u["arbre"].pk for u in usages] == [par.pk]
    feuilles = usages[0]["feuilles"]
    assert [f["regle_id"] for f in feuilles] == ["r_ii"]
    assert feuilles[0]["arbre_feuille"].pk == pan.pk
    assert f"tree_id={pan.pk}" in feuilles[0]["url_editeur"]


def test_declinaison_regionale_vue_sur_les_feuilles_du_pan(arbres_usages):
    pan, _ = arbres_usages
    decl = CodePrescription.objects.get(identifiant="pc12_decl_84")
    usages = feuilles_ou_apparait(decl)
    feuilles = [f for u in usages if u["arbre"].pk == pan.pk for f in u["feuilles"]]
    assert {f["regle_id"] for f in feuilles} == {"r_ii"}
    assert all(not f["citee"] for f in feuilles)


def test_pc_nationale_et_pc_absente(arbres_usages):
    pan, par = arbres_usages
    usages = feuilles_ou_apparait(CodePrescription.objects.get(identifiant="pc14"))
    # Sur le PAN, et sur le PAR qui y renvoie (le patch pc12 -> pc_x ne touche
    # pas pc14, pose par le renvoi interne au PAN).
    assert [u["arbre"].pk for u in usages] == [pan.pk, par.pk]
    assert all(f["via_renvoi"] for u in usages for f in u["feuilles"])
    orpheline = CodePrescription.objects.create(identifiant="pc_orpheline")
    assert feuilles_ou_apparait(orpheline) == []


def test_url_editeur_deplie_jusqu_a_la_regle():
    url = url_editeur(7, ("n_zvn", "q_fert"), "r_ii")
    assert url.startswith("/admin/nitrates/arbre-decision/?tree_id=7&mode=lecture")
    assert "expand=n_zvn%2Fq_fert%2Fr_ii" in url
    assert url.endswith("#node-n_zvnq_fertr_ii")


def test_fiche_admin_affiche_les_feuilles(arbres_usages):
    user = User.objects.create(
        email="ops@test.local", is_staff=True, is_superuser=True, is_active=True
    )
    client = Client()
    client.force_login(user)
    pc = CodePrescription.objects.get(identifiant="pc14")
    resp = client.get(reverse("admin:nitrates_codeprescription_change", args=[pc.pk]))
    assert resp.status_code == 200
    html = resp.content.decode()
    assert "Feuilles des arbres actifs" in html
    assert "<code>r_ii</code>" in html
    orpheline = CodePrescription.objects.create(identifiant="pc_orpheline")
    resp = client.get(
        reverse("admin:nitrates_codeprescription_change", args=[orpheline.pk])
    )
    assert "ne s'affiche sur aucune feuille" in resp.content.decode()

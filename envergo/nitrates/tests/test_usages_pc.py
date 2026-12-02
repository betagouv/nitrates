"""Fiche admin d'une PC : feuilles des arbres ou elle s'affiche."""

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


def test_situations_sans_arbre_cible_ignore_le_renvoi_arbre():
    assert list(situations(PAR)) == []

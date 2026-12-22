"""Prescription limitee a une periode (#729) : moteur.

Une regle peut avoir plusieurs periodes d'autorisation sous condition qui
n'obeissent pas aux memes prescriptions. `code_prescription` peut alors etre
pose sur une periode : la prescription ne vaut que pour elle. Sans cette cle,
rien ne change : les prescriptions de la regle valent pour toutes ses periodes
sous condition.
"""

import copy
from types import SimpleNamespace

import pytest

from envergo.nitrates.models_referentiels import CodePrescription
from envergo.nitrates.yaml_admin.grammar import validate_node_local
from envergo.nitrates.yaml_admin.usages_pc import situations
from envergo.nitrates.yaml_tree.loader import invalider_cache_referentiels
from envergo.nitrates.yaml_tree.parcours import (
    _faire_resultat,
    appliquer_patch,
    codes_prescription_periode,
    parcours,
)
from envergo.nitrates.yaml_tree.post_traitements import appliquer_post_traitements
from envergo.nitrates.yaml_tree.prescriptions import resoudre_codes_periodes
from envergo.nitrates.yaml_tree.validator import (
    ValidationError,
    _check_references_referentiels,
    erreurs_pc_periodes,
    validate_arbre,
)

pytestmark = pytest.mark.django_db

ASC = "autorisation_sous_condition"


@pytest.fixture(autouse=True)
def _cache_referentiels_propre():
    invalider_cache_referentiels()
    yield
    invalider_cache_referentiels()


def _regle_deux_asc(pc_ete="pc_ete", pc_hiver="pc_hiver", **champs):
    """Regle mixte : deux periodes sous condition, une interdiction entre."""
    ete = {"du": "01/07", "au": "31/08", "regime": ASC}
    hiver = {"du": "01/02", "au": "28/02", "regime": ASC}
    if pc_ete:
        ete["code_prescription"] = pc_ete
    if pc_hiver:
        hiver["code_prescription"] = pc_hiver
    return {
        "id": "r_deux_asc",
        "type": "mixte",
        "periodes": [
            ete,
            {"du": "01/09", "au": "31/01", "regime": "interdiction"},
            hiver,
        ],
        **champs,
    }


def _arbre(regle):
    return {
        "arbre": {
            "noeud": {
                "type_noeud": "catalogue",
                "id": "n_zvn",
                "champ": "en_zone_vulnerable",
                "source": "sig",
                "reference": "zv_nitrates",
                "branches": [{"valeur": True, "regle": regle}],
            }
        }
    }


def _yaml(regle):
    import yaml

    return yaml.safe_dump(_arbre(regle), allow_unicode=True, sort_keys=False)


# ─── Parcours ────────────────────────────────────────────────────────────────


def test_resultat_normalise_les_codes_de_periode():
    regle = _regle_deux_asc(pc_ete="pc6", pc_hiver=["pc_a", "pc_b"])
    res = _faire_resultat(regle, [])
    assert [codes_prescription_periode(p) for p in res.periodes] == [
        ["pc6"],
        [],
        ["pc_a", "pc_b"],
    ]
    # Forme normalisee : toujours une liste, sous `codes_prescription`.
    assert res.periodes[0]["codes_prescription"] == ["pc6"]
    assert "code_prescription" not in res.periodes[0]
    assert res.codes_prescription == []
    assert res.codes_prescription_periodes == ["pc6", "pc_a", "pc_b"]


def test_resultat_ne_modifie_pas_l_arbre():
    regle = _regle_deux_asc()
    avant = copy.deepcopy(regle)
    res = _faire_resultat(regle, [])
    res.periodes[0]["codes_prescription"].append("autre")
    assert regle == avant


def test_sans_code_de_periode_les_periodes_sont_celles_de_l_arbre():
    """Arbres existants : aucune copie, aucune cle ajoutee."""
    regle = _regle_deux_asc(pc_ete=None, pc_hiver=None, code_prescription="pc1")
    res = _faire_resultat(regle, [])
    assert res.periodes is regle["periodes"]
    assert res.codes_prescription == ["pc1"]
    assert res.codes_prescription_periodes == []
    assert res.tous_codes_prescription == ["pc1"]


def test_codes_de_la_regle_puis_des_periodes():
    res = _faire_resultat(_regle_deux_asc(code_prescription="pc1"), [])
    assert res.tous_codes_prescription == ["pc1", "pc_ete", "pc_hiver"]


def test_parcours_bout_en_bout():
    res = parcours(_arbre(_regle_deux_asc()), {"en_zone_vulnerable": True})
    assert res.codes_prescription_periodes == ["pc_ete", "pc_hiver"]


def test_json_du_calendrier_dynamique_porte_les_codes():
    res = _faire_resultat(_regle_deux_asc(), [])
    periodes = res.to_json_dict()["periodes"]
    assert periodes[0]["codes_prescription"] == ["pc_ete"]
    assert "codes_prescription" not in periodes[1]


def test_patch_de_renvoi_remappe_aussi_les_periodes():
    regle = _regle_deux_asc(code_prescription="pc1")
    res = _faire_resultat(regle, [])
    appliquer_patch(res, {"code_prescription": {"pc_ete": "pc_ete_bis", "pc1": "pc2"}})
    assert res.codes_prescription == ["pc2"]
    assert res.codes_prescription_periodes == ["pc_ete_bis", "pc_hiver"]
    # L'arbre en cache n'est pas touche.
    assert regle["periodes"][0]["code_prescription"] == "pc_ete"


# ─── Validateur ──────────────────────────────────────────────────────────────

REF = {
    "codes_prescription": {
        "pc1": {},
        "pc_ete": {},
        "pc_hiver": {},
        "pc_plafond": {"plafond": True},
        "pc_ete_ge": {"scope": "region", "region_code": "44", "variante_de": "pc_ete"},
    },
    "notes": {},
}


def _valider(regle):
    # scope region : l'arbre de test n'a que la branche « en zone vulnerable ».
    validate_arbre(_arbre(regle), REF, scope="region")


def test_arbre_valide_avec_prescriptions_de_periode():
    _valider(_regle_deux_asc(code_prescription="pc1"))


def test_arbre_sans_prescription_de_periode_toujours_valide():
    _valider(_regle_deux_asc(pc_ete=None, pc_hiver=None, code_prescription="pc1"))


def test_refus_sur_une_periode_qui_n_est_pas_sous_condition():
    """Ni sous condition ni interdiction (#755) : rien a preciser."""
    regle = _regle_deux_asc()
    regle["periodes"][1]["regime"] = "plafonnement"
    regle["periodes"][1]["code_prescription"] = "pc1"
    erreurs = erreurs_pc_periodes(regle)
    assert [i for i, _ in erreurs] == [1]
    assert "autorisation sous condition" in erreurs[0][1]
    with pytest.raises(ValidationError) as exc:
        _valider(regle)
    assert len(exc.value.errors) == 1 and "periode #2" in exc.value.errors[0]


def test_regime_herite_du_type_de_la_regle():
    """Une periode sans `regime` prend le type de la regle."""
    regle = {
        "id": "r_asc",
        "type": ASC,
        "periodes": [{"du": "01/02", "au": "28/02", "code_prescription": "pc_hiver"}],
    }
    assert erreurs_pc_periodes(regle) == []
    # #755 : une interdiction peut porter une precision
    regle["type"] = "interdiction"
    assert erreurs_pc_periodes(regle) == []
    regle["type"] = "plafonnement"
    assert len(erreurs_pc_periodes(regle)) == 1


def test_refus_d_une_prescription_deja_posee_sur_la_regle():
    regle = _regle_deux_asc(pc_ete="pc1", code_prescription="pc1")
    erreurs = erreurs_pc_periodes(regle)
    assert len(erreurs) == 1 and "déjà posé sur la règle" in erreurs[0][1]


def test_refus_d_un_doublon_dans_une_periode():
    regle = _regle_deux_asc(pc_ete=["pc_ete", "pc_ete"])
    assert any("doublon" in m for _, m in erreurs_pc_periodes(regle))


@pytest.mark.parametrize(
    "code, attendu",
    [
        ("pc_inconnue", "inconnu"),
        ("pc_ete_ge", "déclinaison géographique"),
        ("pc_plafond", "plafond"),
    ],
)
def test_references_des_prescriptions_de_periode(code, attendu):
    erreurs = _check_references_referentiels(_arbre(_regle_deux_asc(pc_ete=code)), REF)
    assert len(erreurs) == 1
    assert "periode #1" in erreurs[0] and attendu in erreurs[0]


def test_validation_locale_de_l_editeur():
    """L'editeur signale l'erreur a l'enregistrement de la feuille, sans
    attendre la validation profonde de l'activation."""
    regle = _regle_deux_asc()
    regle["periodes"][1]["regime"] = "plafonnement"
    regle["periodes"][1]["code_prescription"] = "pc1"
    res = validate_node_local(regle, "regle")
    assert not res.ok
    assert res.errors[0].field == "periodes[1].code_prescription"
    assert validate_node_local(_regle_deux_asc(), "regle").ok


# ─── Resolution geographique ─────────────────────────────────────────────────

REF_GEO = {
    "pc1": {},
    "pc12": {"plafond": True},
    "pc1_pc12": {"composants_fusion": ["pc1", "pc12"]},
    "pc_ete": {},
    "pc_ete_ge": {"scope": "region", "region_code": "44", "variante_de": "pc_ete"},
    "pc_hiver": {},
}


def _periodes(*codes_par_periode):
    return [
        (
            {"du": "01/07", "au": "31/08", "regime": ASC, "codes_prescription": list(c)}
            if c
            else {"du": "01/09", "au": "31/01", "regime": "interdiction"}
        )
        for c in codes_par_periode
    ]


def test_declinaison_regionale_d_une_prescription_de_periode():
    periodes = _periodes(["pc_ete"], [], ["pc_hiver"])
    resolues = resoudre_codes_periodes(periodes, [], REF_GEO, region_code="44")
    assert [codes_prescription_periode(p) for p in resolues] == [
        ["pc_ete_ge"],
        [],
        ["pc_hiver"],
    ]
    # Les periodes recues ne sont pas modifiees.
    assert periodes[0]["codes_prescription"] == ["pc_ete"]
    hors_region = resoudre_codes_periodes(periodes, [], REF_GEO, region_code="32")
    assert codes_prescription_periode(hors_region[0]) == ["pc_ete"]


def test_fusion_seulement_entre_prescriptions_de_la_meme_periode():
    ensemble = resoudre_codes_periodes(_periodes(["pc1", "pc12"]), [], REF_GEO)
    assert codes_prescription_periode(ensemble[0]) == ["pc1_pc12"]
    separees = resoudre_codes_periodes(_periodes(["pc1"], ["pc12"]), [], REF_GEO)
    assert [codes_prescription_periode(p) for p in separees] == [["pc1"], ["pc12"]]


def test_code_deja_affiche_par_la_feuille_retire_de_la_periode():
    resolues = resoudre_codes_periodes(
        _periodes(["pc_ete", "pc_hiver"]), ["pc_ete_ge"], REF_GEO, region_code="44"
    )
    assert resolues[0]["codes_prescription"] == ["pc_hiver"]
    vide = resoudre_codes_periodes(
        _periodes(["pc_ete"]), ["pc_ete_ge"], REF_GEO, region_code="44"
    )
    assert "codes_prescription" not in vide[0]


def test_resolution_sans_prescription_de_periode_rend_la_meme_liste():
    periodes = [{"du": "01/07", "au": "31/08", "regime": ASC}]
    assert resoudre_codes_periodes(periodes, ["pc1"], REF_GEO) is periodes
    assert resoudre_codes_periodes(None, [], REF_GEO) is None


# ─── Post-traitements ────────────────────────────────────────────────────────


def _candidat(regles):
    return SimpleNamespace(
        contenu={"post_traitements": regles},
        name="par",
        scope="region",
        weight=10,
        pk=1,
    )


def test_periode_posee_par_un_post_traitement_coupe_sans_perdre_la_pc():
    """Une interdiction posee sur le debut de la periode d'ete la raccourcit :
    le morceau restant garde sa prescription."""
    res = _faire_resultat(_regle_deux_asc(), [])
    appliquer_post_traitements(
        res,
        [
            _candidat(
                [
                    {
                        "id": "pt_juillet",
                        "si": "True",
                        "periodes": [
                            {"du": "01/07", "au": "15/07", "regime": "interdiction"}
                        ],
                    }
                ]
            )
        ],
        {},
    )
    asc = [p for p in res.periodes if p["regime"] == ASC]
    assert [(p["du"], p["au"], codes_prescription_periode(p)) for p in asc] == [
        ("16/07", "31/08", ["pc_ete"]),
        ("01/02", "28/02", ["pc_hiver"]),
    ]


def test_periodes_voisines_de_prescriptions_differentes_restent_separees():
    """Deux periodes sous condition qui se touchent ne fusionnent pas si
    leurs prescriptions different."""
    regle = {
        "id": "r_voisines",
        "type": ASC,
        "periodes": [
            {"du": "01/07", "au": "31/07", "code_prescription": "pc_a"},
            {"du": "01/08", "au": "31/08", "code_prescription": "pc_b"},
        ],
    }
    res = _faire_resultat(regle, [])
    appliquer_post_traitements(
        res,
        [
            _candidat(
                [
                    {
                        "id": "pt_hiver",
                        "si": "True",
                        "periodes": [
                            {"du": "01/12", "au": "31/12", "regime": "interdiction"}
                        ],
                    }
                ]
            )
        ],
        {},
    )
    asc = [p for p in res.periodes if p["regime"] == ASC]
    assert [(p["du"], p["au"], p["codes_prescription"]) for p in asc] == [
        ("01/07", "31/07", ["pc_a"]),
        ("01/08", "31/08", ["pc_b"]),
    ]


def test_remplacer_pc_vaut_aussi_pour_une_periode():
    res = _faire_resultat(_regle_deux_asc(), [])
    trace = appliquer_post_traitements(
        res,
        [
            _candidat(
                [
                    {
                        "id": "pt_remplace",
                        "si": "True",
                        "remplacer_pc": {"pc_ete": "pc_ete_zar"},
                    }
                ]
            )
        ],
        {},
    )
    assert res.codes_prescription_periodes == ["pc_ete_zar", "pc_hiver"]
    assert trace[0]["statut"] == "appliquee"


# ─── Ou s'affiche cette PC (fiche admin) ─────────────────────────────────────


def test_situations_listent_les_prescriptions_de_periode():
    arbre = _arbre(_regle_deux_asc(code_prescription="pc1"))
    (situation,) = list(situations(arbre))
    assert situation["codes"] == ["pc1"]
    assert situation["codes_periodes"] == [["pc_ete"], ["pc_hiver"]]


def test_fiche_admin_trouve_une_prescription_de_periode(make_active_tree):
    from envergo.nitrates.yaml_admin.usages_pc import feuilles_ou_apparait

    pc = CodePrescription.objects.create(identifiant="pc_hiver_729")
    CodePrescription.objects.create(identifiant="pc_ete_729")
    make_active_tree(
        _yaml(_regle_deux_asc(pc_ete="pc_ete_729", pc_hiver="pc_hiver_729"))
    )
    (usage,) = feuilles_ou_apparait(pc)
    (feuille,) = usage["feuilles"]
    assert feuille["regle_id"] == "r_deux_asc"
    assert feuille["citee"] is True
    assert feuille["codes"] == ["pc_ete_729", "pc_hiver_729"]

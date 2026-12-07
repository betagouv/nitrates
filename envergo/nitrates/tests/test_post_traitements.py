"""Post-traitements de l'arbre (#703) : grammaire du bloc racine et
application à la feuille finale (PC, périodes), hors base de données."""

import copy
from types import SimpleNamespace

import pytest

from envergo.nitrates.yaml_tree import validate_arbre
from envergo.nitrates.yaml_tree.parcours import Resultat
from envergo.nitrates.yaml_tree.post_traitements import (
    appliquer_post_traitements,
    regles_post_traitement,
    resume_regles,
    valider_post_traitements,
)
from envergo.nitrates.yaml_tree.validator import ValidationError

DIGESTAT = "sous_fertilisant == 'fraction_liquide_digestat_methanisation'"
CONTEXTE = {
    "occupation_sol": "culture_principale",
    "sous_culture": "colza",
    "type_fertilisant": "type_II",
    "sous_fertilisant": "fraction_liquide_digestat_methanisation",
}
INPUT_SEMIS = {
    "id": "date_semis_culture",
    "label": "Date de semis prévue de la culture",
    "type": "date",
    "placeholder": "15/04",
}
REFERENTIELS = {
    "codes_prescription": {
        "pc1": {},
        "pc12": {},
        "pc_test": {},
        "pc12_zar_ge": {"variante_de": "pc12"},
    },
    "notes": {},
    "evenements_phenologiques": {},
}


def _arbre(regles, nom="par", scope="region", poids=10):
    return SimpleNamespace(
        pk=1,
        name=nom,
        scope=scope,
        weight=poids,
        contenu={"post_traitements": regles},
    )


def _feuille(type_="interdiction", periodes=None, codes=None, **kw):
    return Resultat(
        regle_id="r_feuille",
        type=type_,
        periodes=periodes,
        codes_prescription=list(codes or []),
        **kw,
    )


def _appliquer(res, regles, contexte=None, **kw):
    arbres = (
        regles
        if isinstance(regles, list) and regles and hasattr(regles[0], "contenu")
        else [_arbre(regles)]
    )
    return appliquer_post_traitements(res, arbres, contexte or CONTEXTE, **kw)


# ─── Prescriptions ───────────────────────────────────────────────────────


def test_ajoute_une_pc_quand_la_condition_est_vraie():
    res = _feuille(codes=["pc1"])
    trace = _appliquer(res, [{"id": "pt_a", "si": DIGESTAT, "ajouter_pc": ["pc_test"]}])
    assert res.codes_prescription == ["pc1", "pc_test"]
    assert trace[0]["statut"] == "appliquee"
    assert trace[0]["effets"] == ["PC ajoutée : pc_test"]


def test_condition_fausse_ne_touche_pas_la_feuille():
    res = _feuille(codes=["pc1"], periodes=[{"du": "01/07", "au": "31/01"}])
    trace = _appliquer(
        res,
        [
            {
                "id": "pt_a",
                "si": "sous_culture == 'luzerne'",
                "ajouter_pc": "pc_test",
                "periodes": [{"du": "01/02", "au": "28/02", "regime": "interdiction"}],
            }
        ],
    )
    assert res.codes_prescription == ["pc1"]
    assert res.periodes == [{"du": "01/07", "au": "31/01"}]
    assert res.type == "interdiction"
    assert trace[0]["statut"] == "non_declenchee"


def test_pc_deja_presente_pas_de_doublon():
    res = _feuille(codes=["pc_test"])
    trace = _appliquer(res, [{"id": "pt_a", "si": "True", "ajouter_pc": "pc_test"}])
    assert res.codes_prescription == ["pc_test"]
    assert trace[0]["statut"] == "sans_effet"


def test_remplace_une_pc_presente_et_ignore_les_autres():
    res = _feuille(codes=["pc1", "pc12"])
    _appliquer(
        res,
        [{"id": "pt_a", "si": "True", "remplacer_pc": {"pc12": "pc_test", "pc9": "x"}}],
    )
    assert res.codes_prescription == ["pc1", "pc_test"]


def test_feuille_hors_zone_vulnerable_jamais_post_traitee():
    res = _feuille(type_="non_applicable")
    trace = _appliquer(res, [{"id": "pt_a", "si": "True", "ajouter_pc": "pc_test"}])
    assert res.codes_prescription == []
    assert trace == []


def test_variables_moteur_priment_sur_le_contexte():
    """`en_zar` vient du zonage, pas de la query string recopiée dans le
    contexte."""
    res = _feuille()
    _appliquer(
        res,
        [{"id": "pt_a", "si": "en_zar", "ajouter_pc": "pc_test"}],
        contexte={**CONTEXTE, "en_zar": True},
        variables={"en_zar": False, "region_code": "84"},
    )
    assert res.codes_prescription == []


def test_condition_sur_la_region_et_la_feuille():
    res = _feuille()
    _appliquer(
        res,
        [
            {
                "id": "pt_a",
                "si": "region_code == '84' and regle_id == 'r_feuille' "
                "and regle_type == 'interdiction'",
                "ajouter_pc": "pc_test",
            }
        ],
        variables={"en_zar": False, "region_code": "84"},
    )
    assert res.codes_prescription == ["pc_test"]


def test_nom_inconnu_resolu_a_la_demande():
    """Un nom absent du contexte est demandé au callback (référence de
    catalogue SIG) ; non résolu, il vaut None."""
    demandes = []

    def resoudre(nom):
        demandes.append(nom)
        return True if nom == "zone_montagne" else None

    res = _feuille()
    _appliquer(
        res,
        [
            {"id": "pt_a", "si": "zone_montagne", "ajouter_pc": "pc_a"},
            {"id": "pt_b", "si": "zone_inconnue is None", "ajouter_pc": "pc_b"},
            {
                "id": "pt_c",
                "si": "zone_montagne and sous_culture",
                "ajouter_pc": "pc_c",
            },
        ],
        resoudre_nom=resoudre,
    )
    assert res.codes_prescription == ["pc_a", "pc_b", "pc_c"]
    # Chaque nom n'est demandé qu'une fois, jamais ceux du contexte.
    assert sorted(demandes) == ["zone_inconnue", "zone_montagne"]


# ─── Ordre d'application ─────────────────────────────────────────────────


def test_ordre_arbre_le_moins_specifique_d_abord_puis_poids():
    pan = _arbre(
        [{"id": "pt_pan", "si": "True", "ajouter_pc": "pc_pan"}],
        nom="pan",
        scope="national",
        poids=1,
    )
    par = _arbre(
        [
            {"id": "pt_tard", "si": "True", "poids": 20, "ajouter_pc": "pc_tard"},
            {"id": "pt_defaut", "si": "True", "ajouter_pc": "pc_defaut"},
            {"id": "pt_tot", "si": "True", "poids": 5, "ajouter_pc": "pc_tot"},
        ]
    )
    zar = _arbre(
        [{"id": "pt_zar", "si": "True", "remplacer_pc": {"pc_pan": "pc_zar"}}],
        nom="zar",
        scope="zar",
        poids=20,
    )
    res = _feuille()
    # Les candidats arrivent du plus spécifique au moins spécifique.
    trace = appliquer_post_traitements(res, [zar, par, pan], CONTEXTE)
    assert [t["id"] for t in trace] == [
        "pt_pan",
        "pt_tot",
        "pt_defaut",
        "pt_tard",
        "pt_zar",
    ]
    assert res.codes_prescription == ["pc_zar", "pc_tot", "pc_defaut", "pc_tard"]


def test_regle_mal_formee_ignoree_a_l_execution():
    arbre = {"post_traitements": ["texte", {"id": "pt_a"}, {"si": "True"}]}
    assert regles_post_traitement(arbre) == []
    assert regles_post_traitement({"post_traitements": "x"}) == []
    assert regles_post_traitement({}) == []


# ─── Périodes : calendrier à dates fixes ─────────────────────────────────


def test_periode_contigue_fusionnee_avec_celle_de_la_feuille():
    res = _feuille(periodes=[{"du": "01/07", "au": "31/01"}])
    _appliquer(
        res,
        [
            {
                "id": "pt_a",
                "si": DIGESTAT,
                "periodes": [{"du": "01/02", "au": "28/02", "regime": "interdiction"}],
            }
        ],
    )
    assert res.periodes == [{"du": "01/07", "au": "28/02", "regime": "interdiction"}]
    assert res.type == "interdiction"


def test_periode_ajoutee_remplace_ce_qu_elle_recouvre():
    res = _feuille(periodes=[{"du": "15/11", "au": "15/01"}])
    _appliquer(
        res,
        [
            {
                "id": "pt_a",
                "si": "True",
                "periodes": [
                    {
                        "du": "01/01",
                        "au": "28/02",
                        "regime": "autorisation_sous_condition",
                    }
                ],
            }
        ],
    )
    assert res.periodes == [
        {"du": "15/11", "au": "31/12", "regime": "interdiction"},
        {"du": "01/01", "au": "28/02", "regime": "autorisation_sous_condition"},
    ]
    assert res.type == "mixte"


def test_periode_libre_ouvre_une_fenetre_dans_une_interdiction():
    res = _feuille(periodes=[{"du": "01/07", "au": "31/01"}])
    _appliquer(
        res,
        [
            {
                "id": "pt_a",
                "si": "True",
                "periodes": [{"du": "01/09", "au": "30/09", "regime": "libre"}],
            }
        ],
    )
    assert res.periodes == [
        {"du": "01/07", "au": "31/08", "regime": "interdiction"},
        {"du": "01/10", "au": "31/01", "regime": "interdiction"},
    ]
    assert res.type == "interdiction"


def test_feuille_sans_periode_vaut_toute_l_annee():
    """Une feuille sous condition sans période = sous condition toute l'année
    (même synthèse que le calendrier statique)."""
    res = _feuille(type_="autorisation_sous_condition")
    _appliquer(
        res,
        [
            {
                "id": "pt_a",
                "si": "True",
                "periodes": [{"du": "15/12", "au": "15/01", "regime": "interdiction"}],
            }
        ],
    )
    # La période sous condition, à cheval sur le 30 juin, reste d'un seul tenant.
    assert res.periodes == [
        {"du": "15/12", "au": "15/01", "regime": "interdiction"},
        {"du": "16/01", "au": "14/12", "regime": "autorisation_sous_condition"},
    ]
    assert res.type == "mixte"


def test_feuille_libre_recoit_une_interdiction():
    res = _feuille(type_="libre")
    _appliquer(
        res,
        [
            {
                "id": "pt_a",
                "si": "True",
                "periodes": [{"du": "01/07", "au": "30/06", "regime": "interdiction"}],
            }
        ],
    )
    assert res.periodes == [{"du": "01/07", "au": "30/06", "regime": "interdiction"}]
    assert res.type == "interdiction"


def test_bornes_phenologiques_periode_ajoutee_par_dessus():
    periodes = [
        {"du": "15/07", "au": "15/02", "regime": "interdiction"},
        {
            "du": "15/07",
            "au": "brunissement_des_soies",
            "regime": "autorisation_sous_condition",
        },
    ]
    res = _feuille(type_="mixte", periodes=copy.deepcopy(periodes))
    trace = _appliquer(
        res,
        [
            {
                "id": "pt_a",
                "si": "True",
                "periodes": [{"du": "16/02", "au": "28/02", "regime": "interdiction"}],
            }
        ],
    )
    assert res.periodes == periodes + [
        {"du": "16/02", "au": "28/02", "regime": "interdiction"}
    ]
    assert res.type == "mixte"
    assert "phénologiques" in trace[0]["effets"][0]


def test_le_contenu_de_l_arbre_n_est_jamais_modifie():
    """La feuille partage ses listes avec le contenu de l'arbre (rejoué pour
    chaque cellule de la matrice) : tout est recopié avant modification."""
    periodes_arbre = [{"du": "01/07", "au": "31/01"}]
    regles = [
        {
            "id": "pt_a",
            "si": "True",
            "ajouter_pc": ["pc_test"],
            "periodes": [{"du": "01/02", "au": "28/02", "regime": "interdiction"}],
        }
    ]
    regles_avant = copy.deepcopy(regles)
    res = _feuille(periodes=periodes_arbre)
    _appliquer(res, regles)
    assert periodes_arbre == [{"du": "01/07", "au": "31/01"}]
    assert regles == regles_avant


# ─── Périodes : calendrier dynamique ─────────────────────────────────────

PERIODE_SEMIS = {
    "du": "28/02",
    "au": "date_semis_culture-15jours",
    "regime": "interdiction",
    "condition": "28/02 < date_semis_culture-15jours",
}


def test_periode_sur_evenement_convertit_la_feuille_en_calculatrice():
    res = _feuille(periodes=[{"du": "01/07", "au": "31/01"}])
    _appliquer(
        res,
        [
            {
                "id": "pt_a",
                "si": DIGESTAT,
                "inputs_requis": [INPUT_SEMIS],
                "periodes": [
                    {"du": "01/02", "au": "27/02", "regime": "interdiction"},
                    PERIODE_SEMIS,
                ],
            }
        ],
    )
    assert res.type == "calculatrice"
    assert res.composant == "calendrier_dynamique_couvert"
    assert res.inputs_requis == [INPUT_SEMIS]
    assert res.periodes == [
        {"du": "01/07", "au": "31/01", "regime": "interdiction"},
        {"du": "01/02", "au": "27/02", "regime": "interdiction"},
        PERIODE_SEMIS,
    ]
    # La feuille convertie est une calculatrice valide pour le front.
    assert res.to_json_dict()["inputs_requis"] == [INPUT_SEMIS]


def test_feuille_calculatrice_recoit_les_periodes_et_les_inputs():
    input_couvert = {"id": "date_semis_couvert", "label": "Semis", "type": "date"}
    res = _feuille(
        type_="calculatrice",
        composant="calendrier_dynamique_couvert",
        inputs_requis=[input_couvert],
        periodes=[
            {"du": "01/07", "au": "date_semis_couvert", "regime": "interdiction"}
        ],
    )
    _appliquer(
        res,
        [
            {
                "id": "pt_a",
                "si": "True",
                "inputs_requis": [INPUT_SEMIS, input_couvert],
                "periodes": [PERIODE_SEMIS],
            },
            {
                "id": "pt_b",
                "si": "True",
                "periodes": [
                    {
                        "du": "01/09",
                        "au": "30/09",
                        "regime": "plafonnement",
                        "masque": True,
                    }
                ],
            },
        ],
    )
    assert res.type == "calculatrice"
    assert res.inputs_requis == [input_couvert, INPUT_SEMIS]
    assert res.periodes[1:] == [
        PERIODE_SEMIS,
        {"du": "01/09", "au": "30/09", "regime": "plafonnement", "masque": True},
    ]


def test_periode_sur_evenement_ignoree_sur_bornes_phenologiques():
    periodes = [{"du": "15/07", "au": "brunissement_des_soies"}]
    res = _feuille(periodes=copy.deepcopy(periodes))
    trace = _appliquer(
        res,
        [
            {
                "id": "pt_a",
                "si": "True",
                "ajouter_pc": "pc_test",
                "inputs_requis": [INPUT_SEMIS],
                "periodes": [PERIODE_SEMIS],
            }
        ],
    )
    assert res.periodes == periodes
    assert res.type == "interdiction"
    # La PC, elle, est bien ajoutée.
    assert res.codes_prescription == ["pc_test"]
    assert any("ignorées" in e for e in trace[0]["effets"])


def test_composant_legacy_periodes_ignorees():
    res = _feuille(
        type_="calculatrice",
        composant="luzerne_post_coupe",
        inputs_requis=["date_derniere_coupe"],
    )
    trace = _appliquer(
        res,
        [
            {
                "id": "pt_a",
                "si": "True",
                "periodes": [{"du": "01/02", "au": "28/02", "regime": "interdiction"}],
            }
        ],
    )
    assert res.periodes is None
    assert res.composant == "luzerne_post_coupe"
    assert trace[0]["statut"] == "appliquee"
    assert "ignorées" in trace[0]["effets"][0]


# ─── Validation du bloc ──────────────────────────────────────────────────


def _erreurs(regles, referentiels=REFERENTIELS):
    return valider_post_traitements({"post_traitements": regles}, referentiels)


def test_bloc_absent_ou_valide_sans_erreur():
    assert valider_post_traitements({}, REFERENTIELS) == []
    assert (
        _erreurs(
            [
                {
                    "id": "pt_analyse",
                    "libelle": "Analyse",
                    "si": DIGESTAT,
                    "poids": 20,
                    "source_juridique": "art. 2-I 3°",
                    "ajouter_pc": ["pc_test"],
                    "remplacer_pc": {"pc12": "pc_test"},
                    "periodes": [
                        {"du": "01/02", "au": "28/02", "regime": "interdiction"}
                    ],
                    "_note": "champ meta toléré",
                },
                {
                    "id": "pt_semis",
                    "si": "True",
                    "inputs_requis": [INPUT_SEMIS],
                    "periodes": [PERIODE_SEMIS],
                },
            ]
        )
        == []
    )


@pytest.mark.parametrize(
    "regle, attendu",
    [
        ({"id": "analyse", "si": "True", "ajouter_pc": "pc1"}, "`id` obligatoire"),
        ({"id": "pt_a", "ajouter_pc": "pc1"}, "`si` obligatoire"),
        ({"id": "pt_a", "si": "sous_culture ==", "ajouter_pc": "pc1"}, "syntaxe"),
        (
            {"id": "pt_a", "si": "().__class__", "ajouter_pc": "pc1"},
            "attribut '__class__' interdit",
        ),
        ({"id": "pt_a", "si": "True"}, "au moins une action"),
        ({"id": "pt_a", "si": "True", "ajouter_pc": "pc1", "poids": -1}, "`poids`"),
        ({"id": "pt_a", "si": "True", "ajouter_pc": "pc1", "poids": "10"}, "`poids`"),
        ({"id": "pt_a", "si": "True", "ajouter_pc": "pc1", "x": 1}, "clés inconnues"),
        ({"id": "pt_a", "si": "True", "ajouter_pc": []}, "`ajouter_pc`"),
        ({"id": "pt_a", "si": "True", "ajouter_pc": ["pc1", "pc1"]}, "doublon"),
        ({"id": "pt_a", "si": "True", "ajouter_pc": "pc_absent"}, "inconnu"),
        (
            {"id": "pt_a", "si": "True", "ajouter_pc": "pc12_zar_ge"},
            "déclinaison géographique",
        ),
        ({"id": "pt_a", "si": "True", "remplacer_pc": ["pc1"]}, "`remplacer_pc`"),
        ({"id": "pt_a", "si": "True", "remplacer_pc": {"pc1": "pc1"}}, "lui-même"),
        (
            {"id": "pt_a", "si": "True", "remplacer_pc": {"pc1": "pc_absent"}},
            "inconnu",
        ),
        ({"id": "pt_a", "si": "True", "periodes": []}, "liste non vide"),
        (
            {"id": "pt_a", "si": "True", "periodes": [{"du": "01/02", "au": "28/02"}]},
            "`regime` obligatoire",
        ),
        (
            {
                "id": "pt_a",
                "si": "True",
                "periodes": [{"du": "01/02", "regime": "interdiction"}],
            },
            "`au` obligatoire",
        ),
        (
            {
                "id": "pt_a",
                "si": "True",
                "periodes": [{"du": "31/02", "au": "15/03", "regime": "libre"}],
            },
            "date JJ/MM valide",
        ),
        (
            {
                "id": "pt_a",
                "si": "True",
                "periodes": [
                    {"du": "01/02", "au": "28/02", "regime": "libre", "masque": "oui"}
                ],
            },
            "`masque`",
        ),
        (
            {
                "id": "pt_a",
                "si": "True",
                "periodes": [
                    {
                        "du": "01/02",
                        "au": "date_semis_culture",
                        "regime": "interdiction",
                    }
                ],
            },
            "inputs_requis",
        ),
        (
            {
                "id": "pt_a",
                "si": "True",
                "ajouter_pc": "pc1",
                "inputs_requis": [INPUT_SEMIS],
            },
            "`inputs_requis` n'a de sens qu'avec `periodes`",
        ),
    ],
)
def test_regle_invalide(regle, attendu):
    erreurs = _erreurs([regle])
    assert any(attendu in e for e in erreurs), erreurs
    assert all(e.startswith("[post_traitements]") for e in erreurs)


def test_id_en_doublon_et_bloc_non_liste():
    regle = {"id": "pt_a", "si": "True", "ajouter_pc": "pc1"}
    assert any("doublon" in e for e in _erreurs([regle, dict(regle)]))
    assert "doit être une liste" in _erreurs({"pt_a": regle})[0]
    assert "doit être un objet" in _erreurs(["pt_a"])[0]


def test_sans_referentiel_les_codes_ne_sont_pas_verifies():
    regle = {"id": "pt_a", "si": "True", "ajouter_pc": "pc_absent"}
    assert _erreurs([regle], referentiels=None) == []
    assert _erreurs([regle], referentiels={}) == []


def _arbre_minimal(post_traitements=None):
    arbre = {
        "arbre": {
            "noeud": {
                "type_noeud": "catalogue",
                "id": "n_zvn",
                "champ": "en_zone_vulnerable",
                "source": "sig",
                "reference": "zone_vulnerable_nitrates",
                "branches": [
                    {
                        "valeur": False,
                        "regle": {"id": "r_hors", "type": "non_applicable"},
                    },
                    {
                        "valeur": True,
                        "regle": {
                            "id": "r_zv",
                            "type": "interdiction",
                            "periodes": [{"du": "01/07", "au": "31/01"}],
                        },
                    },
                ],
            }
        }
    }
    if post_traitements is not None:
        arbre["post_traitements"] = post_traitements
    return arbre


def test_validate_arbre_accepte_le_bloc_et_reste_compatible_sans_lui():
    validate_arbre(_arbre_minimal(), referentiels=REFERENTIELS)
    validate_arbre(
        _arbre_minimal(
            [
                {"id": "pt_a", "si": DIGESTAT, "ajouter_pc": "pc_test"},
                {
                    "id": "pt_b",
                    "si": "True",
                    "inputs_requis": [INPUT_SEMIS],
                    "periodes": [PERIODE_SEMIS],
                },
            ]
        ),
        referentiels=REFERENTIELS,
    )


def test_validate_arbre_refuse_un_bloc_invalide():
    with pytest.raises(ValidationError) as exc:
        validate_arbre(
            _arbre_minimal([{"id": "pt_a", "si": "True", "ajouter_pc": "pc_absent"}]),
            referentiels=REFERENTIELS,
        )
    assert any("[post_traitements]" in e for e in exc.value.errors)
    # Le schéma refuse un bloc qui n'est pas une liste d'objets.
    with pytest.raises(ValidationError):
        validate_arbre(
            _arbre_minimal({"pt_a": {"si": "True"}}), referentiels=REFERENTIELS
        )


def test_les_ids_des_regles_ne_collisionnent_pas_avec_ceux_de_l_arbre():
    """Les post-traitements ont leur propre espace de noms : ils ne sont ni
    des cibles de renvoi ni des feuilles."""
    validate_arbre(
        _arbre_minimal([{"id": "pt_zv", "si": "True", "ajouter_pc": "pc_test"}]),
        referentiels=REFERENTIELS,
    )


# ─── Panneau de l'éditeur ────────────────────────────────────────────────


def test_resume_des_regles_dans_l_ordre_d_application():
    arbre = {
        "post_traitements": [
            {
                "id": "pt_tard",
                "si": "True",
                "poids": 20,
                "inputs_requis": [INPUT_SEMIS],
                "periodes": [dict(PERIODE_SEMIS, masque=True)],
            },
            {
                "id": "pt_tot",
                "libelle": "Analyse",
                "si": DIGESTAT,
                "remplacer_pc": {"pc12": "pc_test"},
                "ajouter_pc": "pc1",
            },
        ]
    }
    resume = resume_regles(arbre)
    assert [r["id"] for r in resume] == ["pt_tot", "pt_tard"]
    assert resume[0]["actions"] == ["remplace pc12 par pc_test", "ajoute pc1"]
    assert resume[0]["poids"] == 10
    assert resume[1]["inputs"] == ["date_semis_culture"]
    assert resume[1]["actions"] == [
        "calendrier : interdiction du 28/02 au date_semis_culture-15jours "
        "si 28/02 < date_semis_culture-15jours (masque)"
    ]


def test_l_exemple_de_la_grammaire_est_valide():
    """L'exemple documenté dans specs/grammaire.yaml passe le validateur."""
    from pathlib import Path

    import yaml

    import envergo.nitrates

    chemin = Path(envergo.nitrates.__file__).parent / "specs" / "grammaire.yaml"
    exemple = yaml.safe_load(chemin.read_text())["exemple_post_traitements"]
    assert len(exemple["post_traitements"]) == 3
    assert valider_post_traitements(exemple, None) == []

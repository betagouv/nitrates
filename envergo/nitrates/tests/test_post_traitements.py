"""Post-traitements de l'arbre (#703) : grammaire du bloc racine et
application à la feuille finale (PC, périodes), hors base de données."""

import copy
from types import SimpleNamespace

import pytest

from envergo.nitrates.yaml_admin.post_traitements_form import (
    analyser_condition,
    catalogue_variables,
    dates_connues,
    regle_depuis_post,
    regles_pour_tableau,
)
from envergo.nitrates.yaml_tree import validate_arbre
from envergo.nitrates.yaml_tree.parcours import Resultat
from envergo.nitrates.yaml_tree.post_traitements import (
    appliquer_post_traitements,
    regles_post_traitement,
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


# ─── Origine des périodes et des PC ──────────────────────────────────────


def test_chevauchement_la_periode_existante_est_coupee_et_tracee():
    """La période posée remplace ce qu'elle recouvre ; la période existante
    est coupée à ses dates et garde son origine de part et d'autre."""
    res = _feuille(periodes=[{"du": "01/09", "au": "31/01"}], codes=["pc1"])
    _appliquer(
        res,
        [
            {
                "id": "pt_a",
                "si": "True",
                "ajouter_pc": ["pc_test"],
                "periodes": [
                    {
                        "du": "15/10",
                        "au": "15/11",
                        "regime": "autorisation_sous_condition",
                    }
                ],
            }
        ],
        arbre_feuille="pan",
    )
    assert res.periodes == [
        {"du": "01/09", "au": "14/10", "regime": "interdiction"},
        {"du": "15/10", "au": "15/11", "regime": "autorisation_sous_condition"},
        {"du": "16/11", "au": "31/01", "regime": "interdiction"},
    ]
    feuille = {"source": "feuille", "id": "r_feuille", "arbre": "pan"}
    regle = {"source": "post_traitement", "id": "pt_a", "arbre": "par"}
    assert res.origines["periodes"] == [
        {"du": "01/09", "au": "14/10", "regime": "interdiction", **feuille},
        {
            "du": "15/10",
            "au": "15/11",
            "regime": "autorisation_sous_condition",
            **regle,
        },
        {"du": "16/11", "au": "31/01", "regime": "interdiction", **feuille},
    ]
    assert res.origines["codes_prescription"] == [
        {"code": "pc1", **feuille},
        {"code": "pc_test", **regle},
    ]


def test_origine_meme_regime_contigu_une_periode_deux_origines():
    """Le calendrier fusionne deux interdictions contiguës ; l'origine garde
    la trace de qui a posé quoi."""
    res = _feuille(periodes=[{"du": "01/09", "au": "27/02"}])
    _appliquer(
        res,
        [
            {
                "id": "pt_a",
                "si": "True",
                "periodes": [{"du": "28/02", "au": "15/03", "regime": "interdiction"}],
            }
        ],
    )
    assert res.periodes == [{"du": "01/09", "au": "15/03", "regime": "interdiction"}]
    assert [(o["du"], o["au"], o["source"]) for o in res.origines["periodes"]] == [
        ("01/09", "27/02", "feuille"),
        ("28/02", "15/03", "post_traitement"),
    ]


def test_origine_periode_libre_posee_et_pc_remplacee():
    res = _feuille(periodes=[{"du": "01/07", "au": "31/01"}], codes=["pc12"])
    _appliquer(
        res,
        [
            {
                "id": "pt_a",
                "si": "True",
                "remplacer_pc": {"pc12": "pc_test"},
                "periodes": [{"du": "01/09", "au": "30/09", "regime": "libre"}],
            }
        ],
    )
    assert [
        (o["du"], o["au"], o["regime"], o["source"]) for o in res.origines["periodes"]
    ] == [
        ("01/07", "31/08", "interdiction", "feuille"),
        ("01/09", "30/09", "libre", "post_traitement"),
        ("01/10", "31/01", "interdiction", "feuille"),
    ]
    assert res.origines["codes_prescription"] == [
        {
            "code": "pc_test",
            "remplace": "pc12",
            "source": "post_traitement",
            "id": "pt_a",
            "arbre": "par",
        }
    ]


def test_origine_renseignee_sans_post_traitement():
    res = _feuille(type_="autorisation_sous_condition", codes=["pc1"])
    assert appliquer_post_traitements(res, [], CONTEXTE, arbre_feuille="pan") == []
    feuille = {"source": "feuille", "id": "r_feuille", "arbre": "pan"}
    assert res.origines == {
        "periodes": [
            {
                "du": "01/07",
                "au": "30/06",
                "regime": "autorisation_sous_condition",
                **feuille,
            }
        ],
        "codes_prescription": [{"code": "pc1", **feuille}],
    }


def test_deux_regles_la_derniere_a_le_dernier_mot_sur_le_chevauchement():
    res = _feuille(type_="libre")
    _appliquer(
        res,
        [
            {
                "id": "pt_a",
                "si": "True",
                "periodes": [{"du": "01/09", "au": "31/10", "regime": "interdiction"}],
            },
            {
                "id": "pt_b",
                "si": "True",
                "periodes": [{"du": "15/10", "au": "15/11", "regime": "plafonnement"}],
            },
        ],
    )
    assert res.periodes == [
        {"du": "01/09", "au": "14/10", "regime": "interdiction"},
        {"du": "15/10", "au": "15/11", "regime": "plafonnement"},
    ]
    assert [o["id"] for o in res.origines["periodes"]] == ["pt_a", "pt_b"]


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
    # Les périodes posées portent `surcharge` : le calendrier dynamique les
    # peint en dernier, par-dessus celles de la feuille.
    assert res.periodes == [
        {"du": "01/07", "au": "31/01", "regime": "interdiction"},
        {"du": "01/02", "au": "27/02", "regime": "interdiction", "surcharge": "pt_a"},
        dict(PERIODE_SEMIS, surcharge="pt_a"),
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
                "periodes": [{"du": "01/09", "au": "30/09", "regime": "plafonnement"}],
            },
        ],
    )
    assert res.type == "calculatrice"
    assert res.inputs_requis == [input_couvert, INPUT_SEMIS]
    assert res.periodes[1:] == [
        dict(PERIODE_SEMIS, surcharge="pt_a"),
        {"du": "01/09", "au": "30/09", "regime": "plafonnement", "surcharge": "pt_b"},
    ]
    assert [(o["source"], o["id"]) for o in res.origines["periodes"]] == [
        ("feuille", "r_feuille"),
        ("post_traitement", "pt_a"),
        ("post_traitement", "pt_b"),
    ]


def test_sur_calendrier_dynamique_la_periode_posee_l_emporte():
    """Surcharge stricte : la période posée remplace ce qu'elle recouvre,
    même moins sévère que la période de la feuille, et la feuille garde ses
    jours de part et d'autre (résolution du calendrier dynamique, portée en
    Python pour la matrice et le serveur MCP)."""
    from envergo.nitrates.matrice import compute_regime_par_jour, parse_borne

    res = _feuille(
        type_="calculatrice",
        composant="calendrier_dynamique_couvert",
        inputs_requis=[INPUT_SEMIS],
        periodes=[{"du": "01/09", "au": "31/01", "regime": "interdiction"}],
    )
    _appliquer(
        res,
        [
            {
                "id": "pt_a",
                "si": "True",
                "periodes": [
                    {"du": "01/10", "au": "31/10", "regime": "libre"},
                    {
                        "du": "01/12",
                        "au": "15/02",
                        "regime": "autorisation_sous_condition",
                    },
                ],
            }
        ],
    )
    regimes = compute_regime_par_jour(res.type, res.periodes, {})

    def jour(jjmm):
        return parse_borne(jjmm, {}).jour

    assert regimes[jour("30/09")] == "interdiction"
    assert regimes[jour("01/10")] == "libre"
    assert regimes[jour("31/10")] == "libre"
    assert regimes[jour("01/11")] == "interdiction"
    assert regimes[jour("30/11")] == "interdiction"
    assert regimes[jour("01/12")] == "autorisation_sous_condition"
    assert regimes[jour("15/02")] == "autorisation_sous_condition"
    assert regimes[jour("16/02")] == "libre"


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


# ─── Éditeur : tableau, aide à la rédaction, analyse de la condition ─────

ARBRE_QUESTIONS = {
    "arbre": {
        "noeud": {
            "type_noeud": "formulaire",
            "id": "q_occupation",
            "niveau": "culture",
            "champ": "occupation_sol",
            "texte": "Quelle occupation du sol ?",
            "branches": [
                {
                    "valeur": "culture_principale",
                    "libelle": "Culture principale",
                    "noeud": {
                        "type_noeud": "formulaire",
                        "id": "q_ferti",
                        "niveau": "complement",
                        "champ": "fertirrigation",
                        "texte": "Épandez-vous en fertirrigation ?",
                        "branches": [
                            {
                                "valeur": True,
                                "libelle": "Oui",
                                "regle": {
                                    "id": "r_oui",
                                    "type": "calculatrice",
                                    "inputs_requis": [INPUT_SEMIS],
                                },
                            },
                            {"valeur": "False", "libelle": "Non"},
                        ],
                    },
                },
                {"valeurs": ["prairie", "sol_non_cultive"], "libelle": "Autre"},
            ],
        }
    }
}


def _catalogue():
    return catalogue_variables(
        [("par", ARBRE_QUESTIONS)],
        {
            "sous_fertilisants": {
                "fraction_liquide_digestat_methanisation": {
                    "libelle_public": "Phase liquide de digestat"
                }
            },
            "regions": {"R84": "Auvergne-Rhône-Alpes"},
        },
    )


def _variables():
    return {v["nom"]: v for g in _catalogue() for v in g["variables"]}


def test_catalogue_des_parametres_et_de_leurs_valeurs():
    variables = _variables()
    assert [v["valeur"] for v in variables["occupation_sol"]["valeurs"]] == [
        "culture_principale",
        "prairie",
        "sol_non_cultive",
    ]
    assert variables["occupation_sol"]["valeurs"][0] == {
        "valeur": "culture_principale",
        "libelle": "Culture principale",
        "extrait": "occupation_sol == 'culture_principale'",
    }
    # Question Oui / Non : valeurs booléennes, extraits sans guillemets.
    ferti = variables["fertirrigation"]
    assert ferti["nature"] == "booleen"
    assert ferti["libelle"] == "Épandez-vous en fertirrigation ?"
    assert [v["extrait"] for v in ferti["valeurs"]] == [
        "fertirrigation == True",
        "fertirrigation == False",
    ]
    assert variables["sous_fertilisant"]["valeurs"][0]["libelle"] == (
        "Phase liquide de digestat"
    )
    assert variables["region_code"]["valeurs"][0]["extrait"] == "region_code == '84'"
    assert variables["en_zar"]["nature"] == "booleen"
    assert "regle_type" in variables and "zone_note_5" in variables


def test_dates_connues_reprises_des_feuilles():
    assert dates_connues([("par", ARBRE_QUESTIONS)]) == [
        {**INPUT_SEMIS, "arbre": "par"}
    ]


def test_analyse_condition_lecture_en_francais():
    analyse = analyser_condition(
        "occupation_sol == 'culture_principale' and "
        "(fertirrigation == True or not en_zar)",
        _catalogue(),
    )
    assert analyse["erreur"] is None and analyse["avertissements"] == []
    assert analyse["lecture"] == (
        "Occupation du sol = « Culture principale » ET (Épandez-vous en "
        "fertirrigation ? = « Oui » OU PAS (Parcelle en zone d'actions "
        "renforcées (ZAR) : oui))"
    )
    assert analyser_condition("True", _catalogue())["lecture"] == "toujours"
    assert analyser_condition("", _catalogue())["vide"] is True


@pytest.mark.parametrize(
    "condition, attendu",
    [
        ("occupation_sols == 'prairie'", "`occupation_sols` n'est pas un paramètre"),
        ("occupation_sols == 'prairie'", "Vouliez-vous dire `occupation_sol` ?"),
        ("occupation_sol == 'culture_principal'", "`'culture_principal'` n'est pas"),
        ("occupation_sol == 'culture_principal'", "`culture_principale` ?"),
        ("occupation_sol in ('prairie', 'vigne')", "`'vigne'` n'est pas une valeur"),
        ("fertirrigation == 'True'", "sans guillemets"),
        ("fertirrigation == 1", "`1` n'est pas une valeur connue"),
    ],
)
def test_analyse_condition_signale_les_fautes_de_frappe(condition, attendu):
    analyse = analyser_condition(condition, _catalogue())
    assert analyse["erreur"] is None
    assert any(attendu in a for a in analyse["avertissements"])


def test_analyse_condition_erreur_de_syntaxe():
    analyse = analyser_condition("occupation_sol ==", _catalogue())
    assert "syntaxe" in analyse["erreur"]
    assert analyse["lecture"] == ""


def test_reponse_oui_non_vaut_booleen_dans_une_condition():
    """Une réponse Oui / Non arrive en texte depuis l'URL du simulateur et en
    booléen depuis la matrice : la même condition marche dans les deux."""
    regles = [{"id": "pt_a", "si": "fertirrigation == True", "ajouter_pc": ["pc1"]}]
    for valeur in ("True", True, "true"):
        res = _feuille()
        _appliquer(res, regles, {**CONTEXTE, "fertirrigation": valeur})
        assert res.codes_prescription == ["pc1"], valeur
    for valeur in ("False", False, None):
        res = _feuille()
        _appliquer(res, regles, {**CONTEXTE, "fertirrigation": valeur})
        assert res.codes_prescription == [], valeur


def test_tableau_des_regles_dans_l_ordre_d_application():
    arbre = {
        "post_traitements": [
            {
                "id": "pt_tard",
                "si": "True",
                "poids": 20,
                "inputs_requis": [INPUT_SEMIS],
                "periodes": [PERIODE_SEMIS],
            },
            {
                "id": "pt_tot",
                "libelle": "Analyse",
                "si": "occupation_sol == 'prairie'",
                "remplacer_pc": {"pc12": "pc_test"},
                "ajouter_pc": "pc1",
            },
        ]
    }
    lignes = regles_pour_tableau(arbre, _catalogue(), {"pc1": "ICPE A"})
    assert [r["id"] for r in lignes] == ["pt_tot", "pt_tard"]
    # La valeur est lue avec le libellé de sa branche dans l'arbre.
    assert lignes[0]["lecture"] == "Occupation du sol = « Autre »"
    assert lignes[0]["poids"] == 10
    assert lignes[0]["pc_ajoutees"] == [{"code": "pc1", "libelle": "ICPE A"}]
    assert lignes[0]["pc_remplacees"] == [
        {
            "de": {"code": "pc12", "libelle": None},
            "par": {"code": "pc_test", "libelle": None},
        }
    ]
    assert lignes[1]["lecture"] == "toujours"
    assert lignes[1]["periodes"][0]["regime_libelle"] == "Interdiction"
    assert [d["id"] for d in lignes[1]["dates"]] == ["date_semis_culture"]


def test_regle_depuis_le_formulaire():
    regle, erreurs = regle_depuis_post(
        {
            "libelle": "Épandage d'été : digestat",
            "si": " en_zar ",
            "poids": "",
            "remplacer-3-de": "pc12",
            "remplacer-3-par": "pc_test",
            "periodes-2-regime": "libre",
            "periodes-2-du": "01/09",
            "periodes-2-au": "30/09",
            "periodes-0-regime": "interdiction",
        },
        ids_pris={"pt_epandage_d_ete_digestat"},
    )
    assert erreurs == []
    assert regle == {
        "id": "pt_epandage_d_ete_digestat_2",
        "libelle": "Épandage d'été : digestat",
        "si": "en_zar",
        "remplacer_pc": {"pc12": "pc_test"},
        "periodes": [{"du": "01/09", "au": "30/09", "regime": "libre"}],
    }


def test_l_exemple_de_la_grammaire_est_valide():
    """L'exemple documenté dans specs/grammaire.yaml passe le validateur."""
    from pathlib import Path

    import yaml

    import envergo.nitrates

    chemin = Path(envergo.nitrates.__file__).parent / "specs" / "grammaire.yaml"
    exemple = yaml.safe_load(chemin.read_text())["exemple_post_traitements"]
    assert len(exemple["post_traitements"]) == 3
    assert valider_post_traitements(exemple, None) == []


# ---------------------------------------------------------------------------
# Affichage : une prescription posée par un post-traitement doit pouvoir s'ouvrir
# ---------------------------------------------------------------------------


def _regle_affichee(periodes, origines_pc, codes=("pc_regle",)):
    return SimpleNamespace(
        type="interdiction",
        periodes=periodes,
        codes_prescription=list(codes),
        note=None,
        origines={"periodes": [], "codes_prescription": origines_pc},
        to_json_dict=lambda: {"type": "calculatrice"},
    )


REFERENTIEL_AFFICHAGE = {
    "pc_regle": {"plafond": False},
    "pc_plafond": {"plafond": True},
}
INTERDIT = [{"du": "15/10", "au": "31/01", "regime": "interdiction"}]
SOUS_CONDITION = [
    {"du": "01/02", "au": "28/02", "regime": "autorisation_sous_condition"}
]
POSEE_PAR_PT = [{"code": "pc_regle", "source": "post_traitement", "id": "pt_a"}]


def test_lien_des_conditions_pose_seul_sans_periode_sous_condition():
    """Le lien du tiroir est rattaché aux périodes sous condition. Une PC de
    post-traitement sur une feuille qui n'en a pas resterait sans lien."""
    from envergo.nitrates.templatetags.nitrates_tags import (
        calculatrice_data_json,
        lien_conditions_hors_periode,
    )

    regle = _regle_affichee(INTERDIT, POSEE_PAR_PT)
    assert lien_conditions_hors_periode(regle, REFERENTIEL_AFFICHAGE) is True
    donnees = calculatrice_data_json(regle, REFERENTIEL_AFFICHAGE)
    assert donnees["conditions_hors_periode"] is True


@pytest.mark.parametrize(
    "periodes, origines, codes",
    [
        # Une période sous condition porte déjà le lien.
        (INTERDIT + SOUS_CONDITION, POSEE_PAR_PT, ("pc_regle",)),
        # PC venue de la feuille : affichage d'avant, inchangé.
        (INTERDIT, [{"code": "pc_regle", "source": "feuille"}], ("pc_regle",)),
        # PC plafond : elle est déjà rendue sous le calendrier.
        (
            INTERDIT,
            [{"code": "pc_plafond", "source": "post_traitement", "id": "pt_a"}],
            ("pc_plafond",),
        ),
        # Résultat sans trace d'origine.
        (INTERDIT, None, ("pc_regle",)),
    ],
)
def test_lien_des_conditions_inchange_dans_les_autres_cas(periodes, origines, codes):
    from envergo.nitrates.templatetags.nitrates_tags import lien_conditions_hors_periode

    regle = _regle_affichee(periodes, origines, codes)
    if origines is None:
        regle.origines = None
    assert lien_conditions_hors_periode(regle, REFERENTIEL_AFFICHAGE) is False
    assert lien_conditions_hors_periode(None, REFERENTIEL_AFFICHAGE) is False

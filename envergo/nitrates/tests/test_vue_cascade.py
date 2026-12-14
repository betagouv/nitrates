"""Vue admin cascade (#727) : moteur d'elagage (yaml_admin/vue_cascade.py)
et page /admin/nitrates/cascade/.

Le moteur est teste sur un petit arbre synthetique (sans DB) qui reprend les
mecanismes du moteur du simulateur : formulaire, question complementaire,
catalogue parametre, repli type_I, renvoi_vers avec patch, renvoi_arbre,
feuille vide. La vue s'appuie sur les referentiels des migrations data.
"""

from types import SimpleNamespace

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from envergo.nitrates.models import DecisionTree
from envergo.nitrates.yaml_admin.vue_cascade import (
    Profil,
    analyser,
    construire_profils,
    profils_compatibles,
    valeurs_possibles,
)

pytestmark = pytest.mark.urls("config.urls_nitrates")


def _regle(id_, type_="interdiction", **extra):
    return {
        "regle": {
            "id": id_,
            "type": type_,
            "periodes": [{"du": "15/12", "au": "15/01"}],
            **extra,
        }
    }


def _formulaire(id_, champ, niveau, branches):
    return {
        "type_noeud": "formulaire",
        "niveau": niveau,
        "id": id_,
        "champ": champ,
        "texte": f"{champ} ?",
        "branches": branches,
    }


N_DIGESTAT = {
    "type_noeud": "catalogue_parametre",
    "id": "n_dig",
    "champ": "res_digestat",
    "branches": [
        {
            "valeur": "Digestat",
            "expression": "categorie_fertilisant == 'digestats'",
            **_regle("r_colza_digestat"),
        },
        {
            "valeur": "Autre",
            "expression": "True",
            **_regle("r_colza_autre", code_prescription="pc12"),
        },
    ],
}

Q_FERTIRRIGATION = _formulaire(
    "q_ferti",
    "fertirrigation",
    "complement",
    [
        {"valeur": True, **_regle("r_colza_ferti")},
        {"valeur": False, "noeud": N_DIGESTAT},
    ],
)

Q_COLZA = _formulaire(
    "q_colza",
    "type_fertilisant",
    "type_fertilisant",
    [
        {"valeur": "type_I", **_regle("r_colza_I")},
        {"valeur": "type_II", "noeud": Q_FERTIRRIGATION},
    ],
)

Q_SOUS_CULTURE = _formulaire(
    "q_sc",
    "sous_culture",
    "sous_culture",
    [
        {"valeur": "colza", "noeud": Q_COLZA},
        {
            "valeur": "culture_printemps",
            "renvoi_vers": "r_colza_autre",
            "patch": {"code_prescription": {"pc12": "pc14"}},
        },
    ],
)

PAN = {
    "arbre": {
        "noeud": {
            "type_noeud": "catalogue",
            "source": "sig",
            "reference": "zone_vulnerable_nitrates",
            "id": "n_zv",
            "champ": "en_zone_vulnerable",
            "branches": [
                {"valeur": False, **_regle("r_hors_zv", "libre")},
                {
                    "valeur": True,
                    "noeud": _formulaire(
                        "q_occ",
                        "occupation_sol",
                        "culture",
                        [
                            {"valeur": "culture_principale", "noeud": Q_SOUS_CULTURE},
                            {"valeur": "sol_non_cultive", **_regle("r_sol_nu")},
                        ],
                    ),
                },
            ],
        }
    }
}

Q_SOUS_CULTURE_PAR = _formulaire(
    "q_sc_par",
    "sous_culture",
    "sous_culture",
    [
        {
            "valeur": "colza",
            "renvoi_arbre": "national",
            "noeud_cible": "q_colza",
            "remap_contexte": {"type_fertilisant": "type_II"},
            "patch": {"code_prescription": {"pc12": "pc12_ge"}},
        },
        {"valeur": "culture_printemps", "feuille_vide": True},
    ],
)

PAR = {
    "arbre": {
        "noeud": {
            "type_noeud": "catalogue",
            "source": "sig",
            "reference": "zone_vulnerable_nitrates",
            "id": "n_zv_par",
            "champ": "en_zone_vulnerable",
            "branches": [
                {
                    "valeur": True,
                    "noeud": _formulaire(
                        "q_occ_par",
                        "occupation_sol",
                        "culture",
                        [{"valeur": "culture_principale", "noeud": Q_SOUS_CULTURE_PAR}],
                    ),
                },
            ],
        }
    }
}


def _profil(culture, branche, fert, type_, categorie, occupation=None, **prefill):
    contexte = {
        "en_zone_vulnerable": True,
        "occupation_sol": occupation or "culture_principale",
        "type_fertilisant": type_,
        "sous_fertilisant": fert,
        "categorie_fertilisant": categorie,
        **prefill,
    }
    if branche:
        contexte["sous_culture"] = branche
        contexte["sous_culture_form"] = culture
    return Profil(
        groupe="g_" + (branche or culture),
        culture=culture if branche else "",
        branche=branche,
        categorie=categorie,
        type=type_,
        fertilisant=fert,
        contexte=contexte,
        libelle_culture=culture,
        libelle_fertilisant=fert,
    )


COLZA_LISIER = _profil("colza", "colza", "lisier", "type_II", "lisiers")
COLZA_DIGESTAT = _profil("colza", "colza", "digestat", "type_II", "digestats")
COLZA_FUMIER = _profil("colza", "colza", "fumier", "type_Ia", "fumiers")
MAIS_LISIER = _profil("mais", "culture_printemps", "lisier", "type_II", "lisiers")
SOL_NU = _profil(
    "sol_non_cultive", "", "lisier", "type_II", "lisiers", occupation="sol_non_cultive"
)
PROFILS = [COLZA_LISIER, COLZA_DIGESTAT, COLZA_FUMIER, MAIS_LISIER, SOL_NU]


def _tree(pk, contenu, scope="national", region_code=""):
    return SimpleNamespace(
        pk=pk, contenu=contenu, scope=scope, region_code=region_code, name=f"A{pk}"
    )


def _feuilles(res):
    return {s["regle_id"]: s for s in res.situations}


def _branches(noeud):
    return [b.get("valeur") for b in noeud["branches"]]


# ─── Moteur ────────────────────────────────────────────────────────────────


def test_elague_aux_branches_atteintes_par_les_profils():
    [res] = analyser([_tree(1, PAN)], [COLZA_LISIER, COLZA_FUMIER])
    # Zone vulnerable toujours vraie : la branche hors ZV disparait.
    assert _branches(res.racine) == [True]
    q_sc = res.racine["branches"][0]["noeud"]["branches"][0]["noeud"]
    assert q_sc["id"] == "q_sc"
    assert _branches(q_sc) == ["colza"]
    feuilles = _feuilles(res)
    # Repli type_I du moteur : un type Ia prend la branche type_I.
    assert feuilles["r_colza_I"]["fertilisants"] == ["fumier"]
    assert "r_sol_nu" not in feuilles


def test_question_complementaire_ouvre_toutes_ses_branches():
    [res] = analyser([_tree(1, PAN)], [COLZA_LISIER])
    feuilles = _feuilles(res)
    # fertirrigation non connue : oui et non sont possibles.
    assert {"r_colza_ferti", "r_colza_autre"} <= set(feuilles)


def test_question_preremplie_suit_sa_valeur():
    profil = _profil("colza", "colza", "lisier", "type_II", "lisiers")
    profil.contexte["fertirrigation"] = True
    [res] = analyser([_tree(1, PAN)], [profil])
    assert set(_feuilles(res)) == {"r_colza_ferti"}


def test_catalogue_parametre_premiere_expression_vraie():
    [res] = analyser([_tree(1, PAN)], [COLZA_LISIER, COLZA_DIGESTAT])
    feuilles = _feuilles(res)
    assert feuilles["r_colza_digestat"]["fertilisants"] == ["digestat"]
    # Le digestat s'arrete a la premiere branche vraie.
    assert feuilles["r_colza_autre"]["fertilisants"] == ["lisier"]


def test_expression_sur_question_non_posee_reste_indecise():
    contenu = {
        "arbre": {
            "noeud": _formulaire(
                "q_sc",
                "sous_culture",
                "sous_culture",
                [
                    {
                        "valeur": "colza",
                        "noeud": {
                            "type_noeud": "catalogue_parametre",
                            "id": "n_icpe",
                            "champ": "res_icpe",
                            "branches": [
                                {
                                    "valeur": "A",
                                    "expression": "plan_epandage == 'icpe_a'",
                                    **_regle("r_icpe_a"),
                                },
                                {
                                    "valeur": "Autre",
                                    "expression": "True",
                                    **_regle("r_autre"),
                                },
                            ],
                        },
                    },
                    {
                        "valeur": "luzerne",
                        "noeud": _formulaire(
                            "q_plan",
                            "plan_epandage",
                            "complement",
                            [{"valeur": "icpe_a", **_regle("r_luzerne")}],
                        ),
                    },
                ],
            )
        }
    }
    [res] = analyser([_tree(1, contenu)], [COLZA_LISIER])
    # plan_epandage est une question d'un arbre : pas encore posee ici, donc
    # les deux branches restent possibles.
    assert set(_feuilles(res)) == {"r_icpe_a", "r_autre"}


def test_renvoi_vers_une_regle_avec_patch():
    [res] = analyser([_tree(1, PAN)], [MAIS_LISIER])
    [situation] = res.situations
    assert situation["regle_id"] == "r_colza_autre"
    assert situation["via_renvoi"] is True
    assert situation["resultat"].codes_prescription == ["pc14"]
    branche = res.racine["branches"][0]["noeud"]["branches"][0]["noeud"]["branches"][0]
    assert branche["cascade_cible_regle"]["id"] == "r_colza_autre"


def test_renvoi_arbre_vers_le_noeud_cible_du_pan():
    pan, par = _tree(1, PAN), _tree(2, PAR, scope="region", region_code="44")
    [res] = analyser([par], [COLZA_FUMIER], actifs=[pan, par])
    feuilles = _feuilles(res)
    # remap_contexte force type_II : le fumier (Ia) suit la branche type_II.
    assert set(feuilles) == {"r_colza_ferti", "r_colza_autre"}
    assert all(s["arbre_feuille"] is pan for s in res.situations)
    assert feuilles["r_colza_autre"]["resultat"].codes_prescription == ["pc12_ge"]


def test_feuille_vide_et_profils_renvoyes_a_l_arbre_inferieur():
    pan, par = _tree(1, PAN), _tree(2, PAR, scope="region", region_code="44")
    [res] = analyser([par], [MAIS_LISIER, SOL_NU], actifs=[pan, par])
    assert res.situations == []
    assert res.nb_vides == 1
    assert set(res.profils_hors_arbre) == {MAIS_LISIER, SOL_NU}


def test_selection_et_valeurs_possibles_dans_n_importe_quel_ordre():
    assert profils_compatibles(PROFILS, {"fertilisant": "digestat"}) == [COLZA_DIGESTAT]
    assert profils_compatibles(PROFILS, {"branche": "colza", "type": "type_II"}) == [
        COLZA_LISIER,
        COLZA_DIGESTAT,
    ]
    possibles = valeurs_possibles(PROFILS, {"culture": "mais"})
    # Le select culture garde toutes ses options, les autres se restreignent.
    assert possibles["culture"] == {"colza", "mais", ""}
    assert possibles["branche"] == {"culture_printemps"}
    assert possibles["fertilisant"] == {"lisier"}


# ─── Referentiels et vue ───────────────────────────────────────────────────


@pytest.fixture
def pan_actif(db):
    from envergo.nitrates.yaml_tree.loader import load_arbre

    actif = DecisionTree.objects.filter(
        status=DecisionTree.STATUS_ACTIVE, scope=DecisionTree.SCOPE_NATIONAL
    ).first()
    if actif is None:
        actif = DecisionTree.objects.create(
            name="PAN test cascade",
            status=DecisionTree.STATUS_ACTIVE,
            scope=DecisionTree.SCOPE_NATIONAL,
            weight=1,
            contenu=load_arbre("arbres_actifs/national"),
        )
    return actif


@pytest.fixture
def staff_client(client, db):
    u = get_user_model().objects.create_user(
        email="cascade@test.local", name="Cascade", password="x", is_staff=True
    )
    client.force_login(u)
    return client


URL = "nitrates_admin_cascade_index"


@pytest.mark.django_db
def test_profils_reprennent_le_formulaire_du_simulateur():
    profils = construire_profils()
    mais = next(p for p in profils if p.culture == "mais")
    assert mais.contexte["sous_culture"] == "culture_printemps"
    assert mais.contexte["sous_culture_form"] == "mais"
    # champs_prefill de la culture (question « maïs irrigué » inferee).
    assert mais.contexte["culture_irriguee_type"] == "mais"
    # Groupe choisi sans culture : sol non cultive.
    assert any(
        p.culture == "" and p.contexte["occupation_sol"] == "sol_non_cultive"
        for p in profils
    )


@pytest.mark.django_db
def test_vue_reservee_au_staff(client):
    assert client.get(reverse(URL)).status_code == 302


def test_vue_selection_partielle(staff_client, pan_actif):
    r = staff_client.get(reverse(URL), {"culture": "mais"})
    assert r.status_code == 200
    assert r.context["selection"]["culture"] == "mais"
    [res_pan] = [x for x in r.context["resultats"] if x.tree.pk == pan_actif.pk]
    assert res_pan.situations
    assert all(p.culture == "mais" for s in res_pan.situations for p in s["profils"])
    branche = next(
        s
        for _, selects in r.context["blocs_selects"]
        for s in selects
        if s["cle"] == "branche"
    )
    possibles = {c["valeur"] for c in branche["choix"] if c["possible"]}
    assert possibles == {"culture_printemps"}


def test_valeur_inconnue_ignoree(staff_client, pan_actif):
    r = staff_client.get(reverse(URL), {"culture": "inexistante"})
    assert r.status_code == 200
    assert r.context["selection"]["culture"] == ""


def test_htmx_rend_le_seul_fragment(staff_client, pan_actif):
    r = staff_client.get(reverse(URL), {"type": "type_II"}, HTTP_HX_REQUEST="true")
    assert r.status_code == 200
    contenu = r.content.decode()
    assert contenu.lstrip().startswith('<div id="cascade-page"')
    assert "<html" not in contenu
    # URL poussee dans l'historique : sans les filtres vides.
    assert r["HX-Push-Url"] == reverse(URL) + "?type=type_II"


def test_vue_calendrier(staff_client, pan_actif):
    r = staff_client.get(
        reverse(URL), {"branche": "cine_avant_3112", "vue": "calendrier"}
    )
    assert r.status_code == 200
    contenu = r.content.decode()
    assert "calendrier-epandage__bar" in contenu
    # Feuilles calculatrice du couvert : dates d'exemple de la matrice.
    assert "dates d&#x27;exemple" in contenu or "dates d'exemple" in contenu


def test_brouillon_ajoute_juste_apres_l_actif_de_sa_zone(staff_client, pan_actif):
    brouillon = DecisionTree.objects.create(
        name="PAN brouillon cascade",
        status=DecisionTree.STATUS_DRAFT,
        scope=DecisionTree.SCOPE_NATIONAL,
        weight=1,
        contenu=pan_actif.contenu,
    )
    r = staff_client.get(reverse(URL), {"culture": "colza"})
    assert brouillon.pk not in [x.tree.pk for x in r.context["resultats"]]

    r = staff_client.get(
        reverse(URL), {"culture": "colza", "brouillon": str(brouillon.pk)}
    )
    arbres = [x.tree.pk for x in r.context["resultats"]]
    assert arbres.index(brouillon.pk) == arbres.index(pan_actif.pk) + 1
    res = r.context["resultats"][arbres.index(brouillon.pk)]
    assert res.est_brouillon and res.situations


def test_apercu_redirige_vers_le_simulateur(staff_client, pan_actif):
    r = staff_client.get(reverse(URL), {"culture": "colza", "type": "type_Ia"})
    [res_pan] = [x for x in r.context["resultats"] if x.tree.pk == pan_actif.pk]
    lien = res_pan.situations[0]["liens"]["apercu"]
    r = staff_client.get(lien)
    assert r.status_code == 302
    assert "/simulateur/" in r["Location"]


def test_calendrier_calcule_date_les_frontieres_comme_le_simulateur():
    from envergo.nitrates.views_admin_cascade import _calendrier_dynamique
    from envergo.nitrates.yaml_tree.parcours import _faire_resultat

    regle = {
        "id": "r_couvert",
        "type": "calculatrice",
        "periodes": [
            {"du": "15/10", "au": "01/02", "regime": "interdiction"},
            {"du": "date_semis_couvert", "au": "date_semis_couvert+10jours"},
        ],
    }
    contexte = _calendrier_dynamique(
        _faire_resultat(regle, []), ["cine_avant_3112"], {}
    )
    # Dates d'exemple de la matrice pour la branche : semis le 15/08.
    assert contexte["dates_exemple"]["date_semis_couvert"] == "15/08"
    # Fin d'interdiction = dernier jour interdit (01/02), pas 02/02.
    assert [b["label"] for b in contexte["bornes"]] == [
        "15/08",
        "25/08",
        "15/10",
        "01/02",
    ]


def test_cascade_effective_renvoie_no_match_et_feuille_vide_a_l_arbre_inferieur():
    from envergo.nitrates.yaml_admin.vue_cascade import cascade_effective

    pan = _tree(1, PAN)
    pan.weight = 1
    par = _tree(2, PAR, scope="region", region_code="44")
    par.weight = 10
    resultats, restes = cascade_effective(
        [pan, par], [COLZA_FUMIER, MAIS_LISIER, SOL_NU]
    )
    assert [r.tree.pk for r in resultats] == [2, 1]
    # Colza : renvoi_arbre du PAR (feuilles du PAN, vues depuis le PAR).
    assert {s["regle_id"] for s in resultats[0].situations} == {
        "r_colza_ferti",
        "r_colza_autre",
    }
    # Mais : feuille vide du PAR ; sol nu : pas de branche pour son
    # occupation du sol -> le PAN les traite.
    pan_feuilles = _feuilles(resultats[1])
    assert set(pan_feuilles) == {"r_colza_autre", "r_sol_nu"}
    assert pan_feuilles["r_colza_autre"]["cultures"] == ["mais"]
    assert restes == []


def test_url_apercu_du_moteur_egale_la_route():
    from envergo.nitrates.yaml_admin.vue_cascade import URL_APERCU

    assert reverse("nitrates_admin_cascade_apercu") == URL_APERCU


def test_cascade_effective_hors_zonage_passe_a_l_arbre_inferieur():
    """Un PAR qui ne traite que « en zone X » : hors zone, le simulateur
    tombe sur le PAN. La situation du PAN garde l'etape « hors zone »."""
    from envergo.nitrates.yaml_admin.vue_cascade import cascade_effective

    par_zone = {
        "arbre": {
            "noeud": _formulaire(
                "q_sc_z",
                "sous_culture",
                "sous_culture",
                [
                    {
                        "valeur": "colza",
                        "noeud": {
                            "type_noeud": "catalogue",
                            "source": "sig",
                            "reference": "zone_x",
                            "id": "n_zone_x",
                            "champ": "zone_x",
                            "branches": [{"valeur": True, **_regle("r_par_zone_x")}],
                        },
                    }
                ],
            )
        }
    }
    pan = _tree(1, PAN)
    pan.weight = 1
    par = _tree(2, par_zone, scope="region", region_code="44")
    par.weight = 10
    resultats, restes = cascade_effective([pan, par], [COLZA_FUMIER])
    assert {s["regle_id"] for s in resultats[0].situations} == {"r_par_zone_x"}
    [hors_zone] = resultats[1].situations
    assert hors_zone["regle_id"] == "r_colza_I"
    assert [e["texte"] for e in hors_zone["libelles"]][:2] == ["colza", "zone_x : Non"]
    assert restes == []

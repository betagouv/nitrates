"""Vue admin cascade (#727) : moteur d'elagage (yaml_admin/vue_cascade.py)
et page /admin/nitrates/cascade/.

Le moteur est teste sur un petit arbre synthetique (sans DB) qui reprend les
mecanismes du moteur du simulateur : formulaire, question complementaire,
catalogue parametre, repli type_I, renvoi_vers avec patch, renvoi_arbre,
feuille vide. La vue s'appuie sur les referentiels des migrations data.
"""

import copy
import re
from types import SimpleNamespace

import pytest
from django.contrib.auth import get_user_model
from django.template.loader import render_to_string
from django.urls import reverse

from envergo.nitrates.models import DecisionTree
from envergo.nitrates.yaml_admin.cascade_calendriers import (
    barres_datees,
    calendrier_dynamique,
    calendriers,
    dans_bornes,
    date_saisie,
    evenements,
)
from envergo.nitrates.yaml_admin.vue_cascade import (
    Profil,
    Rencontres,
    analyser,
    cle_question,
    cle_reponse,
    construire_profils,
    profils_compatibles,
    valeurs_possibles,
)
from envergo.nitrates.yaml_tree.parcours import _faire_resultat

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


# PAR qui ne traite le colza qu'« en zone X » (zonage oui / non).
PAR_ZONE = {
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


def test_renvoi_arbre_vers_une_regle_du_pan():
    """#756 : le renvoi vise une regle du PAN et en retire la PC."""
    contenu = copy.deepcopy(PAR)
    branche = contenu["arbre"]["noeud"]["branches"][0]["noeud"]["branches"][0]["noeud"][
        "branches"
    ][0]
    branche["noeud_cible"] = "r_colza_autre"
    branche["patch"] = {"retirer_code_prescription": ["pc12"]}
    pan, par = _tree(1, PAN), _tree(2, contenu, scope="region", region_code="44")
    [res] = analyser([par], [COLZA_FUMIER], actifs=[pan, par])
    [situation] = res.situations
    assert situation["regle_id"] == "r_colza_autre"
    assert situation["arbre_feuille"] is pan
    assert situation["resultat"].codes_prescription == []
    vue = res.racine["branches"][0]["noeud"]["branches"][0]["noeud"]["branches"][0]
    assert vue["cascade_cible_arbre_regle"]["id"] == "r_colza_autre"
    assert vue["cascade_arbre_cible"] is pan
    html = render_to_string(
        "nitrates_admin/cascade/_branche.html",
        {"branche": vue, "parent": {"cascade_chemin": ""}},
    )
    assert "Règle reprise de" in html and "r_colza_autre" in html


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
    # Feuilles calculatrice du couvert : calculees avec les dates par defaut
    # du simulateur, reglables dans le panneau des dates.
    assert "Dates lues par les calendriers" in contenu
    assert "défaut du simulateur" in contenu
    semis = next(
        d for d in r.context["dates_panneau"] if "date_semis_couvert" in d["slugs"]
    )
    assert semis["valeur"] == ""
    assert semis["defauts"][0]["date"] == "15/08"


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
    regle = {
        "id": "r_couvert",
        "type": "calculatrice",
        "periodes": [
            {"du": "15/10", "au": "01/02", "regime": "interdiction"},
            {"du": "date_semis_couvert", "au": "date_semis_couvert+10jours"},
        ],
    }
    lues = [{"slug": "date_semis_couvert", "court": "semis", "valeur": "15/08"}]
    contexte = calendrier_dynamique(_faire_resultat(regle, []), lues, {})
    # Fin d'interdiction = dernier jour interdit (01/02), pas 02/02.
    assert [b["label"] for b in contexte["bornes"] if not b["row"]] == [
        "15/08",
        "25/08",
        "15/10",
        "01/02",
    ]
    # La date lue, en second rang.
    assert [b["label"] for b in contexte["bornes"] if b["row"]] == ["semis 15/08"]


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

    pan = _tree(1, PAN)
    pan.weight = 1
    par = _tree(2, PAR_ZONE, scope="region", region_code="44")
    par.weight = 10
    resultats, restes = cascade_effective([pan, par], [COLZA_FUMIER])
    assert {s["regle_id"] for s in resultats[0].situations} == {"r_par_zone_x"}
    [hors_zone] = resultats[1].situations
    assert hors_zone["regle_id"] == "r_colza_I"
    assert [e["texte"] for e in hors_zone["libelles"]][:2] == ["colza", "zone_x : Non"]
    assert restes == []


# ─── Volet « Avance » : reponses aux questions, zonages forces ─────────────


def test_reponse_a_une_question_ne_garde_que_sa_branche():
    reponses = {cle_question(Q_FERTIRRIGATION): cle_reponse("Oui")}
    [res] = analyser([_tree(1, PAN)], [COLZA_LISIER], reponses=reponses)
    assert set(_feuilles(res)) == {"r_colza_ferti"}
    reponses = {cle_question(Q_FERTIRRIGATION): cle_reponse("non")}
    [res] = analyser([_tree(1, PAN)], [COLZA_LISIER], reponses=reponses)
    assert set(_feuilles(res)) == {"r_colza_autre"}


def test_reponse_introuvable_laisse_toutes_les_branches():
    reponses = {cle_question(Q_FERTIRRIGATION): cle_reponse("Peut-être")}
    [res] = analyser([_tree(1, PAN)], [COLZA_LISIER], reponses=reponses)
    assert {"r_colza_ferti", "r_colza_autre"} <= set(_feuilles(res))


def test_rencontres_relevent_les_questions_et_zonages_croises():
    rencontres = Rencontres()
    analyser([_tree(1, PAN), _tree(3, PAR_ZONE)], [COLZA_LISIER], rencontres=rencontres)
    [question] = rencontres.questions.values()
    assert question["champs"] == ["fertirrigation"]
    assert question["choix"] == ["Oui", "Non"]
    assert question["arbres"] == ["A1"]
    # Zone vulnerable : toujours vraie ici, jamais proposee.
    assert list(rencontres.zonages) == ["zone_x"]
    assert rencontres.zonages["zone_x"]["valeurs"] == [True]


def test_zonage_force_comme_un_point_sur_la_carte():
    [dedans] = analyser([_tree(3, PAR_ZONE)], [COLZA_FUMIER], zonages={"zone_x": True})
    assert set(_feuilles(dedans)) == {"r_par_zone_x"}
    rencontres = Rencontres()
    [dehors] = analyser(
        [_tree(3, PAR_ZONE)],
        [COLZA_FUMIER],
        zonages={"zone_x": False},
        rencontres=rencontres,
    )
    assert dehors.situations == []
    assert dehors.profils_hors_arbre == [COLZA_FUMIER]
    # Un zonage force reste dans le volet, pour pouvoir revenir dessus.
    assert "zone_x" in rencontres.zonages


# ─── Dates lues par les calendriers ────────────────────────────────────────


def test_dates_saisies_et_bornes():
    assert date_saisie("1/9") == "01/09"
    assert date_saisie(" 15/08 ") == "15/08"
    assert date_saisie("29/02") is None
    assert date_saisie("32/01") is None
    assert date_saisie("abc") is None
    fin_avant_3112 = {"max": "31/12"}
    assert dans_bornes(fin_avant_3112, "01/11")
    assert not dans_bornes(fin_avant_3112, "15/02")
    # Ordre de l'annee agricole : 01/01 vient apres 31/12.
    assert dans_bornes({"min": "01/01"}, "15/03")
    assert not dans_bornes({"min": "01/01"}, "15/12")


def test_evenements_lus_par_les_bornes_et_les_conditions():
    regle = {
        "id": "r",
        "type": "calculatrice",
        "periodes": [
            {"du": "date_semis_couvert-15jours", "au": "31/01"},
            {
                "du": "01/03",
                "au": "brunissement_des_soies",
                "condition": "28/02 < date_semis_culture-15jours",
            },
        ],
    }
    assert evenements(_faire_resultat(regle, [])) == [
        "date_semis_couvert",
        "brunissement_des_soies",
        "date_semis_culture",
    ]


def _situation(regle, profil=COLZA_LISIER):
    return {
        "resultat": _faire_resultat(regle, []),
        "regle_id": regle["id"],
        "profils": [profil],
        "arbre_feuille": None,
    }


COUVERT_AVANT_3112 = {
    "id": "r_cine_avant",
    "type": "calculatrice",
    "composant": "calendrier_dynamique_couvert",
    "inputs_requis": [
        {
            "id": "date_semis_couvert",
            "label": "Date prévue de semis du couvert",
            "label_court": "semis",
            "placeholder": "15/08",
        },
        {
            "id": "date_destruction_couvert",
            "label": "Date prévue de fin du couvert",
            "label_court": "fin du couvert",
            "placeholder": "01/11",
            "max": "31/12",
        },
    ],
    "periodes": [
        {
            "du": "date_semis_couvert",
            "au": "date_destruction_couvert",
            "regime": "interdiction",
        },
    ],
}
COUVERT_APRES_0101 = {
    **COUVERT_AVANT_3112,
    "id": "r_cine_apres",
    "inputs_requis": [
        {
            "id": "date_destruction_prevue",
            "label": "Date prévue de fin du couvert",
            "label_court": "fin du couvert",
            "placeholder": "15/01",
            "min": "01/01",
        },
    ],
    "periodes": [
        {"du": "15/12", "au": "date_destruction_prevue", "regime": "interdiction"},
    ],
}


@pytest.mark.django_db
def test_une_date_choisie_vaut_pour_toutes_les_feuilles_dans_leurs_bornes():
    avant, apres = _situation(COUVERT_AVANT_3112), _situation(COUVERT_APRES_0101)
    res = SimpleNamespace(tree=_tree(1, PAN), situations=[avant, apres])

    panneau = calendriers([res], {}, {})
    par_libelle = {d["libelle"]: d for d in panneau}
    # Meme libelle sous deux noms (date_destruction_couvert / _prevue) : un
    # seul reglage, defauts du simulateur feuille par feuille.
    fin = par_libelle["Date prévue de fin du couvert"]
    assert fin["slugs"] == ["date_destruction_couvert", "date_destruction_prevue"]
    assert sorted(d["date"] for d in fin["defauts"]) == ["01/11", "15/01"]
    assert [d["statut"] for d in apres["dates_lues"]] == ["defaut"]

    calendriers([res], {}, {"date_destruction_couvert": "15/02"})
    # 15/02 : hors des bornes du couvert detruit avant le 31/12, qui garde son
    # defaut ; applique au couvert encore en place apres le 01/01.
    fin_avant = next(d for d in avant["dates_lues"] if d["court"] == "fin du couvert")
    assert (fin_avant["statut"], fin_avant["valeur"]) == ("hors_bornes", "01/11")
    assert (apres["dates_lues"][0]["statut"], apres["dates_lues"][0]["valeur"]) == (
        "choisie",
        "15/02",
    )
    assert "fin du couvert 15/02" in apres["calendrier_html"]


@pytest.mark.django_db
def test_mais_calendrier_statique_avec_la_date_du_brunissement():
    """Comme le simulateur : calendrier statique, la periode posee en dernier
    (sous conditions jusqu'au brunissement) se peint sur l'interdiction."""
    regle = {
        "id": "r_mais_irrigue",
        "type": "mixte",
        "periodes": [
            {"du": "15/07", "au": "15/02", "regime": "interdiction"},
            {
                "du": "15/07",
                "au": "brunissement_des_soies",
                "regime": "autorisation_sous_condition",
            },
        ],
    }
    situation = _situation(regle, MAIS_LISIER)
    res = SimpleNamespace(tree=_tree(1, PAN), situations=[situation])
    [brunissement] = calendriers([res], {}, {"brunissement_des_soies": "10/09"})
    assert brunissement["libelle"].startswith("Brunissement des soies")
    assert situation["dynamique"] is False
    html = situation["calendrier_html"]
    assert "calendrier-epandage__zone--orange" in html
    assert "brunissement des soies 10/09" in html
    assert situation["dates_lues"][0]["statut"] == "choisie"


# ─── Vue : volet Avance et dates ───────────────────────────────────────────


def test_vue_volet_avance_filtre_par_reponse(staff_client, pan_actif):
    params = {"groupe": "couvert_intercultures_longue", "type": "type_II"}
    r = staff_client.get(reverse(URL), params)
    questions = r.context["questions"]
    question = next(q for q in questions if "ICPE" in q["libelle"])
    avant = r.context["nb_feuilles"]

    r = staff_client.get(
        reverse(URL),
        {**params, question["nom"]: question["choix"][0]},
        HTTP_HX_REQUEST="true",
    )
    choisie = next(q for q in r.context["questions"] if q["cle"] == question["cle"])
    assert choisie["choisi"] == question["choix"][0]
    assert r.context["nb_reponses"] == 1
    assert r.context["nb_feuilles"] < avant
    assert question["nom"] + "=" in r["HX-Push-Url"]


def test_vue_reponse_inconnue_ignoree(staff_client, pan_actif):
    r = staff_client.get(
        reverse(URL), {"culture": "colza", "qc_inexistant": "Oui", "sig_zone": "1"}
    )
    assert r.status_code == 200
    assert r.context["nb_reponses"] == 0


def test_vue_dates_choisies(staff_client, pan_actif):
    params = {
        "branche": "cine_avant_3112",
        "vue": "calendrier",
        "d_date_semis_couvert": "1/9",
    }
    r = staff_client.get(reverse(URL), params, HTTP_HX_REQUEST="true")
    semis = next(
        d for d in r.context["dates_panneau"] if "date_semis_couvert" in d["slugs"]
    )
    assert semis["valeur"] == "01/09"
    lues = [
        d
        for res in r.context["resultats"]
        for s in res.situations
        for d in s.get("dates_lues") or []
        if d["slug"] == "date_semis_couvert"
    ]
    assert lues and all(d["valeur"] == "01/09" for d in lues)
    assert "d_date_semis_couvert=01%2F09" in r["HX-Push-Url"]
    # Le lien « simulateur » emporte la date sous le nom de l'input.
    assert "date_semis_couvert=01%2F09" in r.context["dates_qs"]

    # Vue arbre : la date reste dans le formulaire (champ cache).
    r = staff_client.get(reverse(URL), {**params, "vue": "arbre"})
    assert ("d_date_semis_couvert", "01/09") in r.context["dates_cachees"]


def test_vue_date_invalide_signalee(staff_client, pan_actif):
    r = staff_client.get(
        reverse(URL),
        {
            "branche": "cine_avant_3112",
            "vue": "calendrier",
            "d_date_semis_couvert": "45/13",
        },
    )
    assert r.context["dates_invalides"] == {"date_semis_couvert": "45/13"}
    assert "n&#x27;est pas un jour" in r.content.decode() or "n'est pas un jour" in (
        r.content.decode()
    )


def test_apercu_emporte_les_dates(staff_client, pan_actif):
    r = staff_client.get(reverse(URL), {"culture": "colza", "type": "type_Ia"})
    [res_pan] = [x for x in r.context["resultats"] if x.tree.pk == pan_actif.pk]
    lien = res_pan.situations[0]["liens"]["apercu"]
    r = staff_client.get(
        lien + "&date_semis_couvert=01/09&date_destruction_couvert=pas-une-date"
    )
    assert r.status_code == 302
    assert "date_semis_couvert=01%2F09" in r["Location"]
    assert "pas-une-date" not in r["Location"]


# ─── Mises a jour partielles (htmx) ────────────────────────────────────────

COUVERTS = {"branche": "cine_avant_3112", "vue": "calendrier"}


def _ids(contenu: str) -> set[str]:
    return set(re.findall(r'\bid="([^"]+)"', contenu))


def test_maj_resultats_sans_le_formulaire(staff_client, pan_actif):
    r = staff_client.get(
        reverse(URL), {"type": "type_II", "maj": "resultats"}, HTTP_HX_REQUEST="true"
    )
    contenu = r.content.decode()
    assert contenu.lstrip().startswith('<div id="cascade-resultats"')
    # Le formulaire reste en place : seules les zones qui dependent de la
    # selection reviennent, hors cible.
    assert "<form" not in contenu
    for zone in (
        "cascade-filtres",
        "cascade-brouillons-compte",
        "cascade-avance-zone",
        "cascade-dates-zone",
    ):
        assert re.search(rf'id="{zone}"[^>]*hx-swap-oob="true"', contenu), zone
    assert re.search(r'id="cascade-resume"[^>]*hx-swap-oob="innerHTML"', contenu)
    assert r["HX-Push-Url"] == reverse(URL) + "?type=type_II"


def test_maj_dates_ne_renvoie_que_les_calendriers_dates(staff_client, pan_actif):
    params = {**COUVERTS, "d_date_semis_couvert": "1/9"}
    complet = staff_client.get(reverse(URL), params)
    r = staff_client.get(
        reverse(URL), {**params, "maj": "dates"}, HTTP_HX_REQUEST="true"
    )
    contenu = r.content.decode()
    assert contenu.lstrip().startswith('<div id="cascade-cal-maj"')
    assert "<form" not in contenu and "cascade-panneau" not in contenu
    # Une date reglee au curseur remplace l'URL sans remplir l'historique.
    assert "d_date_semis_couvert=01%2F09" in r["HX-Replace-Url"]
    assert not r.has_header("HX-Push-Url")
    # Meme etat que le rendu complet : chaque calendrier renvoye vise des
    # emplacements de la page, une seule fois chacun.
    assert r.context["empreinte"] == complet.context["empreinte"]
    cibles = [
        c
        for bloc in re.findall(r'data-cibles="([^"]+)"', contenu)
        for c in bloc.split()
    ]
    assert cibles and len(cibles) == len(set(cibles))
    assert set(cibles) <= _ids(complet.content.decode())
    datees = [
        s
        for res in complet.context["resultats"]
        for s in res.situations
        if s["dates_lues"]
    ]
    assert len(cibles) == len(datees)
    assert len(r.context["blocs_barres"]) <= len(datees)
    assert "semis 01/09" in contenu
    # Etat des reglages, recopie par la page.
    assert 'data-remplace="cascade-date-date_semis_couvert-etat"' in contenu
    assert "Revenir aux défauts" in contenu


def test_maj_dates_en_vue_arbre_sans_contenu(staff_client, pan_actif):
    r = staff_client.get(
        reverse(URL),
        {**COUVERTS, "vue": "arbre", "maj": "dates"},
        HTTP_HX_REQUEST="true",
    )
    assert r.status_code == 204


def test_empreinte_suit_la_selection_pas_les_dates(staff_client, pan_actif):
    def empreinte(params):
        return staff_client.get(reverse(URL), params).context["empreinte"]

    sans_date = empreinte(COUVERTS)
    assert empreinte({**COUVERTS, "d_date_semis_couvert": "01/09"}) == sans_date
    assert empreinte({**COUVERTS, "type": "type_II"}) != sans_date


def test_retour_arriere_rend_la_page_sans_son_cadre(staff_client, pan_actif):
    """Retour arriere : htmx redemande l'URL et la pose dans [hx-history-elt],
    pas dans le body (sinon le bandeau de l'admin disparait)."""
    page = staff_client.get(reverse(URL), COUVERTS).content.decode()
    assert re.search(r'class="[^"]*cascade[^"]*"\s+hx-history-elt', page)
    r = staff_client.get(
        reverse(URL),
        COUVERTS,
        HTTP_HX_REQUEST="true",
        HTTP_HX_HISTORY_RESTORE_REQUEST="true",
    )
    contenu = r.content.decode()
    assert contenu.lstrip().startswith('<div id="cascade-page"')
    assert "<form" in contenu and "admin-topbar" not in contenu


@pytest.mark.django_db
def test_calendrier_identique_dessine_une_fois(monkeypatch):
    """Meme feuille atteinte par plusieurs chemins : un seul rendu du gabarit,
    un seul calendrier renvoye pour tous ses emplacements."""
    from django.template import loader

    rendus = []
    vrai = loader.get_template

    def compter(nom):
        gabarit = vrai(nom)
        rendre = gabarit.render

        def render(contexte=None, request=None):
            rendus.append(nom)
            return rendre(contexte, request)

        return SimpleNamespace(render=render)

    monkeypatch.setattr(loader, "get_template", compter)
    situations = [_situation(COUVERT_AVANT_3112) for _ in range(3)]
    for i, s in enumerate(situations):
        s["id_barre"] = f"barre-{i}"
    res = SimpleNamespace(tree=_tree(1, PAN), situations=situations)
    calendriers([res], {}, {"date_semis_couvert": "01/09"})
    assert rendus == ["nitrates/fragments/_calendrier.html"]
    [bloc] = barres_datees([res])
    assert bloc["cibles"] == "barre-0 barre-1 barre-2"

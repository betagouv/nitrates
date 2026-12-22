"""Prescription posée sur une période d'interdiction, affichage au choix (#755).

Une période d'interdiction peut porter une précision qui ne vaut que pour
elle. `affichage_prescription` dit où elle s'affiche : dans le tiroir (lien
sous la période, défaut), sous la période dans le récapitulatif, ou en
permanence sous le calendrier.
"""

import json
import re

import pytest

from envergo.nitrates.models import DecisionTree
from envergo.nitrates.models_referentiels import CodePrescription
from envergo.nitrates.templatetags.nitrates_tags import (
    calculatrice_data_json,
    conditions_asc_a_du_contenu,
    drawer_conditions_a_du_contenu,
    groupes_conditions_periodes,
    pc_periodes_sous_calendrier,
    pc_periodes_sous_periode,
    periodes_par_section,
    regle_uniquement_plafonds,
)
from envergo.nitrates.tests import test_moulinette_view as vue
from envergo.nitrates.tests import test_pc_par_periode as moteur
from envergo.nitrates.tests import test_pc_par_periode_admin as admin
from envergo.nitrates.yaml_admin.grammar import validate_node_local
from envergo.nitrates.yaml_tree.parcours import (
    _faire_resultat,
    affichage_pc_periode,
    appliquer_patch,
    avec_codes_periode,
    codes_prescription_periode,
)
from envergo.nitrates.yaml_tree.prescriptions import resoudre_codes_periodes
from envergo.nitrates.yaml_tree.validator import erreurs_pc_periodes

pytestmark = pytest.mark.django_db

nitrates_site = vue.nitrates_site
setup_geodata = vue.setup_geodata
_cache_referentiels_propre = moteur._cache_referentiels_propre
_yaml = moteur._yaml
ASC = moteur.ASC
staff = admin.staff
brouillon = admin.brouillon

URL = "/simulateur/?lng=4.0345&lat=49.2583"
REF = {"pc1": {}, "pc_interdit": {}, "pc_ete": {}, "pc12": {"plafond": True}}


def _regle(affichage=None, pc="pc_interdit", **champs):
    """Règle mixte : sous condition l'été, interdiction ensuite (elle porte la
    précision), sous condition en février."""
    regle = moteur._regle_deux_asc(pc_ete=None, pc_hiver=None, **champs)
    interdiction = regle["periodes"][1]
    if pc:
        interdiction["code_prescription"] = pc
    if affichage:
        interdiction["affichage_prescription"] = affichage
    return regle


def _resultat(affichage=None, **champs):
    return _faire_resultat(_regle(affichage, **champs), [])


# ─── Grammaire ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize("mode", [None, "tiroir", "sous_periode", "sous_calendrier"])
def test_une_interdiction_peut_porter_une_prescription(mode):
    # pc_hiver : connue du référentiel de test du moteur
    regle = _regle(mode, pc="pc_hiver")
    assert erreurs_pc_periodes(regle) == []
    moteur._valider(regle)
    assert validate_node_local(regle, "regle").ok


def test_mode_d_affichage_inconnu_refuse():
    erreurs = erreurs_pc_periodes(_regle("en_gras"))
    assert [i for i, _ in erreurs] == [1]
    assert "affichage_prescription 'en_gras' inconnu" in erreurs[0][1]


def test_mode_d_affichage_sans_prescription_refuse():
    erreurs = erreurs_pc_periodes(_regle("sous_periode", pc=None))
    assert len(erreurs) == 1 and "sans code_prescription" in erreurs[0][1]


def test_mode_d_affichage_aussi_sur_une_periode_sous_condition():
    regle = moteur._regle_deux_asc()
    regle["periodes"][0]["affichage_prescription"] = "sous_periode"
    assert erreurs_pc_periodes(regle) == []
    moteur._valider(regle)


def test_une_meme_prescription_ne_s_affiche_pas_de_deux_facons():
    """Le calendrier dynamique ne garde qu'un mode par prescription : la même
    PC sur deux périodes avec deux affichages est refusée."""
    regle = moteur._regle_deux_asc(pc_ete="pc_hiver", pc_hiver="pc_hiver")
    regle["periodes"][0]["affichage_prescription"] = "sous_periode"
    erreurs = erreurs_pc_periodes(regle)
    assert [i for i, _ in erreurs] == [2]
    assert "affichages différents (sous_periode et tiroir)" in erreurs[0][1]
    regle["periodes"][2]["affichage_prescription"] = "sous_periode"
    assert erreurs_pc_periodes(regle) == []


def test_supprimer_une_pc_la_retire_aussi_des_periodes():
    """#715 : supprimer une PC ne laisse pas de référence sur une période."""
    from envergo.nitrates.yaml_admin.suppression_pc import emplacements, retirer

    regle = _regle("sous_periode")
    regle["periodes"][0]["code_prescription"] = ["pc_interdit", "pc_ete"]
    contenu = {
        "arbre": {"noeud": {"id": "q", "branches": [{"valeur": "a", "regle": regle}]}}
    }
    trouves = emplacements(contenu, "pc_interdit")
    assert [t["quoi"] for t in trouves] == [
        "prescription de la période #1",
        "prescription de la période #2",
    ]
    assert retirer(contenu, "pc_interdit") == 2
    assert regle["periodes"][0]["code_prescription"] == ["pc_ete"]
    assert "code_prescription" not in regle["periodes"][1]
    assert "affichage_prescription" not in regle["periodes"][1]
    assert emplacements(contenu, "pc_interdit") == []


# ─── Moteur ──────────────────────────────────────────────────────────────────


def test_le_mode_d_affichage_suit_la_periode_dans_le_resultat():
    res = _resultat("sous_calendrier")
    interdiction = res.periodes[1]
    assert codes_prescription_periode(interdiction) == ["pc_interdit"]
    assert affichage_pc_periode(interdiction) == "sous_calendrier"
    assert affichage_pc_periode(res.periodes[0]) == "tiroir"
    # la résolution géographique garde le mode
    resolues = resoudre_codes_periodes(res.periodes, [], REF, region_code="44")
    assert affichage_pc_periode(resolues[1]) == "sous_calendrier"


def test_une_periode_qui_perd_sa_prescription_perd_son_mode():
    periode = {
        "du": "01/09",
        "au": "31/01",
        "codes_prescription": ["pc_interdit"],
        "affichage_prescription": "sous_periode",
    }
    assert "affichage_prescription" not in avec_codes_periode(periode, [])
    # #756 : un patch de renvoi qui retire la PC
    res = _resultat("sous_periode")
    appliquer_patch(res, {"retirer_code_prescription": ["pc_interdit"]})
    assert "affichage_prescription" not in res.periodes[1]
    assert res.codes_prescription_periodes == []


def test_un_post_traitement_qui_coupe_la_periode_garde_la_pc_et_son_mode():
    """#703 : une période posée par un post-traitement recoupe le calendrier.
    Le morceau d'interdiction qui reste garde sa précision et son affichage."""
    from envergo.nitrates.yaml_tree.post_traitements import appliquer_post_traitements

    res = _resultat("sous_periode")
    appliquer_post_traitements(
        res,
        [
            moteur._candidat(
                [
                    {
                        "id": "pt_septembre",
                        "si": "True",
                        "periodes": [{"du": "01/09", "au": "15/09", "regime": ASC}],
                    }
                ]
            )
        ],
        {},
    )
    interdictions = [p for p in res.periodes if p["regime"] == "interdiction"]
    assert [
        (p["du"], p["au"], codes_prescription_periode(p), affichage_pc_periode(p))
        for p in interdictions
    ] == [("16/09", "31/01", ["pc_interdit"], "sous_periode")]
    # les périodes sans prescription ne reçoivent pas de mode
    assert all(
        "affichage_prescription" not in p for p in res.periodes if p["regime"] == ASC
    )


# ─── Balises ─────────────────────────────────────────────────────────────────


def _puce_interdiction(regle):
    for section in periodes_par_section(regle, REF):
        if section["titre"] == "Période d’interdiction":
            return section["periodes"][0]
    return None


def test_la_puce_d_interdiction_porte_sa_cle_ses_codes_et_son_mode():
    puce = _puce_interdiction(_resultat("sous_periode"))
    assert (puce["cle"], puce["codes"], puce["affichage"], puce["regime"]) == (
        "int-1",
        ["pc_interdit"],
        "sous_periode",
        "interdiction",
    )
    assert _puce_interdiction(_resultat())["affichage"] == "tiroir"


def test_tiroir_seulement_pour_le_mode_tiroir():
    assert groupes_conditions_periodes(_resultat(), REF) == [
        {
            "code": "pc_interdit",
            "periodes": [
                {
                    "cle": "int-1",
                    "phrase": "du 1er septembre au 31 janvier",
                    "interdiction": True,
                }
            ],
            "interdiction": True,
        }
    ]
    assert drawer_conditions_a_du_contenu(_resultat(), REF) is True
    for mode in ("sous_periode", "sous_calendrier"):
        res = _resultat(mode)
        assert groupes_conditions_periodes(res, REF) == []
        assert drawer_conditions_a_du_contenu(res, REF) is False


def test_groupes_par_mode():
    assert pc_periodes_sous_periode(_resultat("sous_periode")) == ["pc_interdit"]
    assert pc_periodes_sous_periode(_resultat("sous_calendrier")) == []
    groupes = pc_periodes_sous_calendrier(_resultat("sous_calendrier"))
    assert [g["code"] for g in groupes] == ["pc_interdit"]
    assert groupes[0]["periodes"][0]["interdiction"] is True
    assert pc_periodes_sous_calendrier(_resultat()) == []


def test_une_precision_d_interdiction_n_ouvre_pas_le_lien_des_periodes_sous_condition():
    res = _resultat()
    assert drawer_conditions_a_du_contenu(res, REF) is True
    assert conditions_asc_a_du_contenu(res, REF) is False
    assert conditions_asc_a_du_contenu(_resultat(code_prescription="pc1"), REF) is True


def test_feuille_100_pourcent_plafond_le_reste_avec_une_precision_d_interdiction():
    """#729 : une PC sur une période sous condition casse le « tout plafond ».
    Une précision posée sur une interdiction ne change rien au vert."""
    res = _resultat(code_prescription="pc12")
    assert regle_uniquement_plafonds(res, REF) is True
    assert calculatrice_data_json(res, REF)["tous_plafonds"] is True
    sous_condition = _faire_resultat(
        moteur._regle_deux_asc(pc_hiver=None, code_prescription="pc12"), []
    )
    assert regle_uniquement_plafonds(sous_condition, REF) is False


def test_le_calendrier_dynamique_recoit_le_mode_de_chaque_prescription():
    assert calculatrice_data_json(_resultat(), REF)["affichage_pc_periodes"] == {}
    assert calculatrice_data_json(_resultat("sous_periode"), REF)[
        "affichage_pc_periodes"
    ] == {"pc_interdit": "sous_periode"}


# ─── Page du simulateur, calendrier statique ─────────────────────────────────

TEXTE = "Précision qui ne vaut que pour cette interdiction."


@pytest.fixture
def prescriptions(db):
    CodePrescription.objects.create(
        identifiant="pc_interdit",
        blocs={
            "schema": 1,
            "blocs": [{"type": "paragraphe", "data": {"texte": TEXTE}}],
        },
    )
    CodePrescription.objects.create(
        identifiant="pc_ete",
        blocs={
            "schema": 1,
            "blocs": [{"type": "paragraphe", "data": {"texte": "Texte estival."}}],
        },
    )


def _page(client, make_active_tree, regle):
    make_active_tree(_yaml(regle))
    return client.get(URL).content.decode()


def _recap(html):
    """Le récapitulatif des périodes, de son premier titre au bloc suivant."""
    debut = html.index('class="periodes-section-titre"')
    fin = html.index("</ul>", html.rindex("periodes-liste")) + 5
    return html[debut:fin]


def test_page_mode_tiroir(
    client, nitrates_site, setup_geodata, make_active_tree, prescriptions
):
    html = _page(client, make_active_tree, _regle())
    lien = re.search(
        r'<a href="#drawer-conditions"[^>]*data-drawer-periode="int-1"[^>]*>(.*?)</a>',
        html,
        re.S,
    )
    assert lien and lien.group(1).strip() == "Voir les précisions pour cette période"
    assert 'data-drawer-codes="pc_interdit"' in lien.group(0)
    assert "data-drawer-sans-general" in lien.group(0)
    # aucun lien « conditions d'épandage » : les périodes sous condition n'en ont pas
    assert "Voir les conditions d'épandage spécifiques" not in html
    # le tiroir porte la précision sous un badge rouge pâle
    tiroir = html.split('id="drawer-conditions"', 1)[1]
    assert TEXTE in tiroir
    assert re.search(
        r'fr-badge--pink-tuile[^>]*data-drawer-periode-badge="int-1"[^>]*>'
        r"du 1er septembre au 31 janvier<",
        tiroir,
        re.S,
    )
    assert "periodes-precision" not in html and "pc-periode-calendrier" not in html


def test_page_mode_sous_periode(
    client, nitrates_site, setup_geodata, make_active_tree, prescriptions
):
    html = _page(client, make_active_tree, _regle("sous_periode"))
    recap = _recap(html)
    precision = re.search(
        r'<li class="periodes-precision" data-periode-precision="int-1">(.*?)</li>',
        recap,
        re.S,
    )
    assert precision and TEXTE in precision.group(1)
    # juste sous la ligne de l'interdiction
    assert recap.index("du 1er septembre au 31 janvier") < recap.index(
        "periodes-precision"
    )
    assert html.count(TEXTE) == 1
    assert 'id="drawer-conditions"' not in html
    assert "#drawer-conditions" not in html
    assert "pc-periode-calendrier" not in html


def test_page_mode_sous_calendrier(
    client, nitrates_site, setup_geodata, make_active_tree, prescriptions
):
    html = _page(client, make_active_tree, _regle("sous_calendrier"))
    bloc = re.search(
        r'<div class="pc-periode-calendrier fr-mt-3w"\s+'
        r'data-pc-periode-calendrier="pc_interdit"\s*>(.*?)<div class="fr-callout|'
        r'<div class="pc-periode-calendrier fr-mt-3w"\s+'
        r'data-pc-periode-calendrier="pc_interdit"\s*>(.{0,1500})',
        html,
        re.S,
    )
    assert bloc, "bloc sous le calendrier absent, ou masqué sur un calendrier statique"
    contenu = bloc.group(1) or bloc.group(2)
    assert TEXTE in contenu
    assert re.search(
        r"fr-badge--pink-tuile[^>]*>\s*du 1er septembre au 31 janvier\s*<",
        contenu,
    )
    # sous le récapitulatif, pas dedans, et pas de tiroir
    assert html.index("periodes-liste") < html.index("pc-periode-calendrier")
    assert "periodes-precision" not in html
    assert html.count(TEXTE) == 1
    assert 'id="drawer-conditions"' not in html


def test_page_la_meme_precision_sous_deux_periodes_garde_des_identifiants_uniques(
    client, nitrates_site, setup_geodata, make_active_tree, prescriptions
):
    """Deux périodes précisées par la même PC : chaque copie du contenu riche
    a ses propres id (sinon un accordéon ouvre celui de l'autre période)."""
    pc = CodePrescription.objects.get(identifiant="pc_interdit")
    pc.blocs = {
        "schema": 1,
        "blocs": [
            {
                "type": "foldable",
                "data": {
                    "titre": "Détail",
                    "blocs": [{"type": "paragraphe", "data": {"texte": TEXTE}}],
                },
            }
        ],
    }
    pc.save()
    regle = {
        "id": "r_deux_interdictions",
        "type": "interdiction",
        "periodes": [
            {
                "du": "01/09",
                "au": "31/10",
                "code_prescription": "pc_interdit",
                "affichage_prescription": "sous_periode",
            },
            {
                "du": "01/12",
                "au": "31/01",
                "code_prescription": "pc_interdit",
                "affichage_prescription": "sous_periode",
            },
        ],
    }
    html = _page(client, make_active_tree, regle)
    ids = re.findall(r'id="(cr-pc_interdit[^"]*)"', html)
    assert len(ids) == 2 and len(set(ids)) == 2, ids
    assert {i.split("-accordion")[0] for i in ids} == {
        "cr-pc_interdit-int-1",
        "cr-pc_interdit-int-2",
    }


def test_page_precision_sous_une_periode_sous_condition(
    client, nitrates_site, setup_geodata, make_active_tree, prescriptions
):
    """Le mode d'affichage vaut aussi pour une période sous condition (#729)."""
    regle = moteur._regle_deux_asc(pc_ete="pc_ete", pc_hiver=None)
    regle["periodes"][0]["affichage_prescription"] = "sous_periode"
    html = _page(client, make_active_tree, regle)
    assert re.search(r'data-periode-precision="asc-1">.*?Texte estival\.', html, re.S)
    assert "#drawer-conditions" not in html


def test_page_sans_prescription_de_periode_inchangee(
    client, nitrates_site, setup_geodata, make_active_tree, prescriptions
):
    html = _page(client, make_active_tree, _regle(pc=None))
    for marque in (
        "periodes-precision",
        "pc-periode-calendrier",
        "drawer-conditions",
        "data-pc-precision",
    ):
        assert marque not in html


# ─── Page du simulateur, calendrier dynamique ────────────────────────────────


def _regle_dynamique(affichage):
    periode = {
        "du": "01/09",
        "au": "31/01",
        "regime": "interdiction",
        "code_prescription": "pc_interdit",
    }
    if affichage:
        periode["affichage_prescription"] = affichage
    return {
        "id": "r_dynamique",
        "type": "calculatrice",
        "composant": "calendrier_dynamique_couvert",
        "inputs_requis": [
            {
                "id": "date_semis_culture",
                "label": "Date de semis",
                "type": "date",
                "placeholder": "15/04",
            }
        ],
        "periodes": [
            {"du": "01/07", "au": "31/08", "regime": ASC},
            periode,
            {"du": "01/02", "au": "date_semis_culture-15jours", "regime": ASC},
        ],
    }


def _donnees(html):
    return json.loads(
        re.search(
            r'<script id="nitrates-calculatrice-data"[^>]*>(.*?)</script>', html, re.S
        ).group(1)
    )


def test_page_dynamique_mode_sous_periode(
    client, nitrates_site, setup_geodata, make_active_tree, prescriptions
):
    html = _page(client, make_active_tree, _regle_dynamique("sous_periode"))
    data = _donnees(html)
    assert data["affichage_pc_periodes"] == {"pc_interdit": "sous_periode"}
    assert data["periodes"][1]["codes_prescription"] == ["pc_interdit"]
    # le texte attend dans un gabarit que le JS recopie sous la période
    gabarit = re.search(
        r'<template data-pc-precision="pc_interdit">(.*?)</template>', html, re.S
    )
    assert gabarit and TEXTE in gabarit.group(1)
    assert 'id="drawer-conditions"' not in html


def test_page_dynamique_mode_sous_calendrier(
    client, nitrates_site, setup_geodata, make_active_tree, prescriptions
):
    html = _page(client, make_active_tree, _regle_dynamique("sous_calendrier"))
    assert _donnees(html)["affichage_pc_periodes"] == {"pc_interdit": "sous_calendrier"}
    # les dates dépendent de la saisie : le JS pose les badges
    # masqué tant que le JS n'a pas posé les dates
    assert re.search(
        r'data-pc-periode-calendrier="pc_interdit"\s+hidden\s*>\s*'
        r'<div class="pc-periode-calendrier__badges"\s+'
        r'data-pc-periode-badges="pc_interdit"\s*>',
        html,
    )
    assert TEXTE in html and "data-pc-precision" not in html


def test_page_dynamique_mode_tiroir(
    client, nitrates_site, setup_geodata, make_active_tree, prescriptions
):
    html = _page(client, make_active_tree, _regle_dynamique(None))
    assert _donnees(html)["affichage_pc_periodes"] == {}
    tiroir = html.split('id="drawer-conditions"', 1)[1]
    assert 'data-drawer-badges-pc="pc_interdit"' in tiroir and TEXTE in tiroir


# ─── Éditeur d'arbre ─────────────────────────────────────────────────────────


@pytest.mark.urls("config.urls_nitrates")
def test_editeur_pose_une_prescription_sur_une_interdiction(client, staff, brouillon):
    client.force_login(staff)
    reponse = client.post(
        admin._url_edition(brouillon),
        data={
            **admin.POST_VALIDE,
            "code_prescription": ["pc1", "pc6"],
            "code_prescription_periode": ["", "1"],
            "code_prescription_affichage": ["tiroir", "sous_periode"],
        },
    )
    assert reponse.status_code == 200, reponse.content[:400]
    brouillon.refresh_from_db()
    regle = brouillon.contenu["arbre"]["noeud"]["branches"][0]["regle"]
    assert regle["code_prescription"] == "pc1"
    assert regle["periodes"][1]["regime"] == "interdiction"
    assert regle["periodes"][1]["code_prescription"] == "pc6"
    assert regle["periodes"][1]["affichage_prescription"] == "sous_periode"
    assert "affichage_prescription" not in regle["periodes"][0]
    # le formulaire rouvert retrouve la période et le mode
    html = client.get(admin._url_edition(brouillon)).content.decode()
    assert admin._lignes_du_formulaire(html) == [("pc1", ""), ("pc6", "1")]
    assert re.search(r'<option value="sous_periode"\s+selected', html)
    # et le bloc de la règle dans l'arbre le dit
    arbre = client.get(
        f"/admin/nitrates/arbre-decision/?tree_id={brouillon.pk}&mode=lecture"
    ).content.decode()
    assert DecisionTree.objects.filter(pk=brouillon.pk).exists()
    assert "↳ sous la période" in arbre


@pytest.mark.urls("config.urls_nitrates")
def test_editeur_le_tiroir_ne_s_ecrit_pas_dans_l_arbre(client, staff, brouillon):
    client.force_login(staff)
    reponse = client.post(
        admin._url_edition(brouillon),
        data={
            **admin.POST_VALIDE,
            "code_prescription": ["pc6"],
            "code_prescription_periode": ["1"],
            "code_prescription_affichage": ["tiroir"],
        },
    )
    assert reponse.status_code == 200, reponse.content[:400]
    brouillon.refresh_from_db()
    periode = brouillon.contenu["arbre"]["noeud"]["branches"][0]["regle"]["periodes"][1]
    assert periode["code_prescription"] == "pc6"
    assert "affichage_prescription" not in periode


@pytest.mark.urls("config.urls_nitrates")
def test_editeur_sans_champ_d_affichage_reste_au_tiroir(client, staff, brouillon):
    """Ancien formulaire encore en cache : pas de champ, pas de mode."""
    client.force_login(staff)
    reponse = client.post(
        admin._url_edition(brouillon),
        data={
            **admin.POST_VALIDE,
            "code_prescription": ["pc6"],
            "code_prescription_periode": ["0"],
        },
    )
    assert reponse.status_code == 200, reponse.content[:400]
    brouillon.refresh_from_db()
    periode = brouillon.contenu["arbre"]["noeud"]["branches"][0]["regle"]["periodes"][0]
    assert periode["code_prescription"] == "pc6"
    assert "affichage_prescription" not in periode

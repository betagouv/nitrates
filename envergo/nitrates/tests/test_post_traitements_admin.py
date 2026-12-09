"""Post-traitements dans l'éditeur d'arbres (#703) : onglet de la page,
formulaire d'une règle, aide à la rédaction de la condition et édition du
bloc racine en YAML (mode avancé)."""

import copy

import pytest
import yaml
from django.contrib.auth import get_user_model
from django.urls import reverse

from envergo.nitrates.models import DecisionTree, DecisionTreeRevision
from envergo.nitrates.models_referentiels import CodePrescription

pytestmark = [pytest.mark.django_db, pytest.mark.urls("config.urls_nitrates")]

REGLE = {
    "id": "pt_digestat_analyse",
    "libelle": "Analyse de moins de 6 mois",
    "si": "sous_fertilisant == 'fraction_liquide_digestat_methanisation'",
    "source_juridique": "PAR 7 AURA, art. 2-I 3°",
    "ajouter_pc": ["pc_pt_test"],
    "periodes": [{"du": "01/02", "au": "28/02", "regime": "interdiction"}],
}


def _arbre(post_traitements=True):
    arbre = {
        "arbre": {
            "noeud": {
                "type_noeud": "catalogue",
                "id": "n_root",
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
    if post_traitements:
        arbre["post_traitements"] = [copy.deepcopy(REGLE)]
    return arbre


@pytest.fixture(autouse=True)
def _donnees():
    DecisionTree.objects.all().delete()
    CodePrescription.objects.get_or_create(identifiant="pc_pt_test")
    CodePrescription.objects.get_or_create(identifiant="pc_pt_autre")


@pytest.fixture
def alice(db):
    return get_user_model().objects.create_user(
        email="alice@test.local", name="Alice", password="x", is_staff=True
    )


@pytest.fixture
def draft(alice):
    arbre = _arbre()
    return DecisionTree.objects.create(
        name="d",
        status=DecisionTree.STATUS_DRAFT,
        scope=DecisionTree.SCOPE_REGION,
        region_code="84",
        weight=10,
        contenu=arbre,
        contenu_yaml_brut="# commentaire conservé\n"
        + yaml.safe_dump(arbre, sort_keys=False, allow_unicode=True),
        created_by=alice,
    )


def _url(tree):
    return reverse(
        "nitrates_admin_yaml_edit_post_traitements", kwargs={"tree_pk": tree.pk}
    )


def _page(client, tree, mode="lecture"):
    return client.get(
        reverse("nitrates_admin_yaml_tree"), {"tree_id": tree.pk, "mode": mode}
    ).content.decode()


def _url_regle(tree, nom="nitrates_admin_post_traitement_form"):
    return reverse(nom, kwargs={"tree_pk": tree.pk})


def test_onglet_liste_les_regles_a_part_de_l_arbre(client, alice, draft):
    client.force_login(alice)
    html = _page(client, draft)
    # Trois onglets ; seul l'arbre est affiché à l'arrivée.
    assert html.count('role="tab"') == 3
    assert 'id="panneau-arbre"' in html
    _, _, panneau = html.partition('id="panneau-post-traitements"')
    assert "hidden" in panneau.partition(">")[0]
    assert html.index('id="panneau-post-traitements"') > html.index(
        "yaml-admin__layout"
    )
    # Le tableau : nom, identifiant, source, condition lue, effets.
    assert "Analyse de moins de 6 mois" in panneau
    assert "pt_digestat_analyse" in panneau
    assert "PAR 7 AURA, art. 2-I 3°" in panneau
    assert "pc_pt_test" in panneau
    assert "pt-pastille--interdiction" in panneau
    # Lecture seule : ni crayon, ni ajout, ni édition YAML.
    assert _url_regle(draft) not in html
    assert _url(draft) not in html


def test_onglet_vide_et_outils_en_edition(client, alice, draft):
    draft.contenu = _arbre(post_traitements=False)
    draft.contenu_yaml_brut = yaml.safe_dump(draft.contenu, sort_keys=False)
    draft.save()
    client.force_login(alice)
    html = _page(client, draft, mode="edition")
    assert "Aucun post-traitement déclaré par cet arbre." in html
    assert "+ Ajouter une règle" in html
    assert _url_regle(draft) in html
    # Le YAML reste accessible, replié, en mode avancé.
    assert _url(draft) in html


def test_crayon_et_corbeille_par_regle_en_edition(client, alice, draft):
    client.force_login(alice)
    html = _page(client, draft, mode="edition")
    assert _url_regle(draft) + "?id=pt_digestat_analyse" in html
    assert (
        _url_regle(draft, "nitrates_admin_post_traitement_supprimer")
        + "?id=pt_digestat_analyse"
        in html
    )
    assert "data-pt-tri" in html


# ─── Formulaire d'une règle ──────────────────────────────────────────────


def test_formulaire_d_une_regle_existante(client, alice, draft):
    client.force_login(alice)
    html = client.get(_url_regle(draft), {"id": "pt_digestat_analyse"}).content.decode()
    assert 'name="id_origine" value="pt_digestat_analyse"' in html
    assert 'value="Analyse de moins de 6 mois"' in html
    assert "sous_fertilisant == &#x27;fraction_liquide" in html
    assert 'name="periodes-0-du"' in html and 'value="01/02"' in html
    assert '<option value="pc_pt_test" selected>' in html
    # L'aide à la rédaction liste les paramètres et leurs valeurs cliquables.
    assert "Écrire la condition" in html
    assert 'data-pt-extrait="en_zar == True"' in html
    assert "regle_type == &#x27;interdiction&#x27;" in html
    # Diagnostic initial de la condition.
    assert "Condition lisible" in html


def test_formulaire_vierge_pour_une_nouvelle_regle(client, alice, draft):
    client.force_login(alice)
    html = client.get(_url_regle(draft)).content.decode()
    assert "Nouvelle règle" in html
    assert 'name="id_origine" value=""' in html
    assert "Écrivez la condition" in html


def test_la_verification_de_la_condition_est_silencieuse(client, alice, draft):
    """La vérification à la frappe est un POST qui ne modifie rien : elle ne
    doit pas déclencher la fenêtre plein écran « Sauvegarde en cours »."""
    client.force_login(alice)
    html = client.get(_url_regle(draft)).content.decode()
    champ = html.partition('name="si"')[2].partition("</textarea>")[0]
    assert "data-no-busy-overlay" in champ
    assert "delay:800ms" in champ
    page = client.get(
        reverse("nitrates_admin_yaml_tree"), {"tree_id": draft.pk}
    ).content.decode()
    assert "closest('[data-no-busy-overlay]')" in page


def test_creation_d_une_regle_par_le_formulaire(client, alice, draft):
    client.force_login(alice)
    resp = client.post(
        _url_regle(draft),
        {
            "id_origine": "",
            "libelle": "Sol nu : phase liquide de digestat",
            "id": "",
            "si": "occupation_sol == 'culture_principale'",
            "poids": "10",
            "source_juridique": "PAR 7 AURA, art. 3-II 2/",
            "ajouter_pc": ["pc_pt_autre", ""],
            "remplacer-0-de": "pc_pt_test",
            "remplacer-0-par": "pc_pt_autre",
            "periodes-0-regime": "interdiction",
            "periodes-0-du": "01/09",
            "periodes-0-au": "27/02",
            "periodes-0-condition": "",
            # Ligne laissée vide : ignorée.
            "periodes-1-regime": "interdiction",
            "periodes-1-du": "",
            "periodes-1-au": "",
        },
    )
    assert resp.status_code == 200
    assert resp["HX-Refresh"] == "true"
    draft.refresh_from_db()
    assert draft.contenu["post_traitements"] == [
        REGLE,
        {
            # Identifiant déduit du nom, poids par défaut non écrit.
            "id": "pt_sol_nu_phase_liquide_de_digestat",
            "libelle": "Sol nu : phase liquide de digestat",
            "si": "occupation_sol == 'culture_principale'",
            "source_juridique": "PAR 7 AURA, art. 3-II 2/",
            "remplacer_pc": {"pc_pt_test": "pc_pt_autre"},
            "ajouter_pc": ["pc_pt_autre"],
            "periodes": [{"du": "01/09", "au": "27/02", "regime": "interdiction"}],
        },
    ]
    assert "pt_sol_nu_phase_liquide_de_digestat" in draft.contenu_yaml_brut
    assert draft.contenu_yaml_brut.startswith("# commentaire conservé")
    revision = DecisionTreeRevision.objects.get(tree=draft)
    assert revision.description == "Post-traitement pt_sol_nu_phase_liquide_de_digestat"


def test_modification_garde_la_position_et_accepte_un_nouvel_id(client, alice, draft):
    autre = {"id": "pt_autre", "si": "True", "ajouter_pc": ["pc_pt_autre"]}
    draft.contenu = {**draft.contenu, "post_traitements": [REGLE, autre]}
    draft.save()
    client.force_login(alice)
    resp = client.post(
        _url_regle(draft),
        {
            "id_origine": "pt_digestat_analyse",
            "id": "pt_analyse",
            "libelle": "Analyse",
            "si": "en_zar",
            "poids": "20",
            "ajouter_pc": "pc_pt_test",
            "inputs-0-id": "date_semis_culture",
            "inputs-0-label": "Date de semis prévue de la culture",
            "periodes-0-regime": "interdiction",
            "periodes-0-du": "date_semis_culture-15jours",
            "periodes-0-au": "date_semis_culture",
        },
    )
    assert resp.status_code == 200, resp.content.decode()
    draft.refresh_from_db()
    assert draft.contenu["post_traitements"] == [
        {
            "id": "pt_analyse",
            "libelle": "Analyse",
            "si": "en_zar",
            "poids": 20,
            "ajouter_pc": ["pc_pt_test"],
            "inputs_requis": [
                {
                    "id": "date_semis_culture",
                    "label": "Date de semis prévue de la culture",
                    "type": "date",
                }
            ],
            "periodes": [
                {
                    "du": "date_semis_culture-15jours",
                    "au": "date_semis_culture",
                    "regime": "interdiction",
                }
            ],
        },
        autre,
    ]


@pytest.mark.parametrize(
    "saisie, attendu",
    [
        ({"si": "occupation_sol =="}, "syntaxe"),
        ({"si": ""}, "La condition est obligatoire"),
        ({"ajouter_pc": ""}, "Choisissez au moins une action"),
        ({"id": "digestat"}, "doit commencer par pt_"),
        ({"poids": "dix"}, "nombre entier"),
        ({"periodes-0-du": "31/02", "periodes-0-au": "15/03"}, "JJ/MM"),
        ({"remplacer-0-de": "pc_pt_test"}, "Remplacement de PC incomplet"),
    ],
)
def test_saisie_invalide_le_formulaire_revient_avec_l_erreur(
    client, alice, draft, saisie, attendu
):
    client.force_login(alice)
    donnees = {
        "id_origine": "",
        "id": "pt_x",
        "libelle": "Règle saisie",
        "si": "True",
        "ajouter_pc": "pc_pt_autre",
        **saisie,
    }
    resp = client.post(_url_regle(draft), donnees)
    html = resp.content.decode()
    assert resp.status_code == 422
    assert "La règle n'a pas été enregistrée." in html
    assert attendu in html
    # La saisie est conservée.
    assert 'value="Règle saisie"' in html
    draft.refresh_from_db()
    assert draft.contenu["post_traitements"] == [REGLE]
    assert not DecisionTreeRevision.objects.filter(tree=draft).exists()


def test_identifiant_deja_pris_refuse(client, alice, draft):
    client.force_login(alice)
    resp = client.post(
        _url_regle(draft),
        {
            "id_origine": "",
            "id": "pt_digestat_analyse",
            "si": "True",
            "ajouter_pc": "pc_pt_autre",
        },
    )
    assert resp.status_code == 422
    assert "déjà pris par une autre règle" in resp.content.decode()


def test_suppression_d_une_regle(client, alice, draft):
    client.force_login(alice)
    url = _url_regle(draft, "nitrates_admin_post_traitement_supprimer")
    assert client.post(url + "?id=pt_inconnue").status_code == 404
    resp = client.post(url + "?id=pt_digestat_analyse")
    assert resp["HX-Refresh"] == "true"
    draft.refresh_from_db()
    assert "post_traitements" not in draft.contenu
    assert "post_traitements" not in draft.contenu_yaml_brut


def test_ordre_des_regles(client, alice, draft):
    autre = {"id": "pt_autre", "si": "True", "ajouter_pc": ["pc_pt_autre"]}
    draft.contenu = {**draft.contenu, "post_traitements": [REGLE, autre]}
    draft.save()
    client.force_login(alice)
    url = _url_regle(draft, "nitrates_admin_post_traitements_ordre")
    # Liste incomplète : refusée, rien ne bouge.
    assert client.post(url, {"order": "pt_autre"}).status_code == 409
    resp = client.post(url, {"order": "pt_autre,pt_digestat_analyse"})
    assert resp["HX-Refresh"] == "true"
    draft.refresh_from_db()
    assert [r["id"] for r in draft.contenu["post_traitements"]] == [
        "pt_autre",
        "pt_digestat_analyse",
    ]


def test_diagnostic_de_la_condition_a_la_frappe(client, alice, draft):
    client.force_login(alice)
    url = _url_regle(draft, "nitrates_admin_post_traitement_condition")

    def diagnostic(si):
        return client.post(url, {"si": si}).content.decode()

    assert "Condition lisible" in diagnostic("en_zar and region_code == '84'")
    assert "Condition illisible" in diagnostic("en_zar and")
    html = diagnostic("en_zarr")
    assert "<code>en_zarr</code> n&#x27;est pas un paramètre connu" in html
    assert "<code>en_zar</code>" in html
    assert "Écrivez la condition" in diagnostic("")


def test_retour_a_la_liste(client, alice, draft):
    client.force_login(alice)
    html = client.get(
        _url_regle(draft, "nitrates_admin_post_traitements_liste")
    ).content.decode()
    assert "pt_digestat_analyse" in html
    assert "+ Ajouter une règle" in html


@pytest.mark.parametrize(
    "nom, methode",
    [
        ("nitrates_admin_post_traitement_form", "get"),
        ("nitrates_admin_post_traitement_form", "post"),
        ("nitrates_admin_post_traitement_supprimer", "post"),
        ("nitrates_admin_post_traitements_ordre", "post"),
    ],
)
def test_formulaire_interdit_sur_un_arbre_actif(client, alice, draft, nom, methode):
    draft.status = DecisionTree.STATUS_ACTIVE
    draft.save()
    client.force_login(alice)
    resp = getattr(client, methode)(_url_regle(draft, nom))
    assert resp.status_code == 403


# ─── Mode avancé : le bloc en YAML ───────────────────────────────────────


def test_edition_du_bloc_enregistre_contenu_yaml_et_revision(client, alice, draft):
    client.force_login(alice)
    bloc = [
        {
            "id": "pt_autre",
            "si": "occupation_sol == 'culture_principale'",
            "poids": 20,
            "remplacer_pc": {"pc_pt_test": "pc_pt_autre"},
        }
    ]
    resp = client.post(_url(draft), {"post_traitements": yaml.safe_dump(bloc)})
    assert resp.status_code == 200
    assert resp["HX-Refresh"] == "true"
    draft.refresh_from_db()
    assert draft.contenu["post_traitements"] == bloc
    assert "pt_autre" in draft.contenu_yaml_brut
    assert draft.contenu_yaml_brut.startswith("# commentaire conservé")
    revision = DecisionTreeRevision.objects.get(tree=draft)
    assert revision.description == "Post-traitements"


def test_edition_invalide_refusee(client, alice, draft):
    client.force_login(alice)
    bloc = [{"id": "pt_x", "si": "True", "ajouter_pc": ["pc_inexistante"]}]
    resp = client.post(_url(draft), {"post_traitements": yaml.safe_dump(bloc)})
    html = resp.content.decode()
    assert "pc_inexistante" in html and "inconnu" in html
    draft.refresh_from_db()
    assert draft.contenu["post_traitements"] == [REGLE]
    assert not DecisionTreeRevision.objects.filter(tree=draft).exists()


def test_bloc_non_liste_refuse(client, alice, draft):
    client.force_login(alice)
    resp = client.post(_url(draft), {"post_traitements": "pt_x: {si: 'True'}"})
    assert "liste de règles" in resp.content.decode()
    draft.refresh_from_db()
    assert draft.contenu["post_traitements"] == [REGLE]


def test_bloc_vide_supprime_les_post_traitements(client, alice, draft):
    client.force_login(alice)
    client.post(_url(draft), {"post_traitements": ""})
    draft.refresh_from_db()
    assert "post_traitements" not in draft.contenu
    assert "post_traitements" not in draft.contenu_yaml_brut


def test_edition_interdite_sur_un_arbre_actif(client, alice, draft):
    draft.status = DecisionTree.STATUS_ACTIVE
    draft.save()
    client.force_login(alice)
    resp = client.post(_url(draft), {"post_traitements": ""})
    assert resp.status_code == 403

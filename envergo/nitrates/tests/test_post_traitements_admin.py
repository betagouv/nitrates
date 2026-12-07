"""Post-traitements dans l'éditeur d'arbres (#703) : panneau sous l'arbre et
édition du bloc racine en YAML."""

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


def test_panneau_liste_les_regles_sous_l_arbre(client, alice, draft):
    client.force_login(alice)
    html = _page(client, draft)
    assert "Post-traitements" in html
    assert "pt_digestat_analyse" in html
    assert "PAR 7 AURA, art. 2-I 3°" in html
    assert "ajoute pc_pt_test" in html
    assert "calendrier : interdiction du 01/02 au 28/02" in html
    # Le panneau est sous l'arbre, pas au-dessus.
    assert html.index("yaml-admin__post-traitements") > html.index("yaml-admin__layout")
    # Lecture seule : pas de formulaire d'édition du bloc.
    assert _url(draft) not in html


def test_panneau_vide_et_formulaire_en_edition(client, alice, draft):
    draft.contenu = _arbre(post_traitements=False)
    draft.contenu_yaml_brut = yaml.safe_dump(draft.contenu, sort_keys=False)
    draft.save()
    client.force_login(alice)
    html = _page(client, draft, mode="edition")
    assert "Aucun post-traitement déclaré par cet arbre." in html
    assert _url(draft) in html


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

"""Améliorations de l'admin (#713 et sous-tickets)."""

import pytest

from envergo.nitrates.models import DecisionTree
from envergo.users.tests.factories import UserFactory

pytestmark = pytest.mark.django_db

LISTE_ARBRES = "/admin/nitrates/decisiontree/"


@pytest.fixture
def staff(client):
    user = UserFactory(is_staff=True, is_superuser=True)
    client.force_login(user)
    return user


def _arbre(nom, statut, **kw):
    return DecisionTree.objects.create(
        name=nom, status=statut, contenu={}, scope=kw.pop("scope", "zar"), **kw
    )


# ─── #719 En-tête ────────────────────────────────────────────────────────────


def test_entete_cite_les_deux_ministeres(client, staff):
    html = client.get("/admin/").content.decode()
    assert "Administration · MTE · MASA" in html
    assert "Min. Agriculture" not in html


# ─── #718 Liste des arbres ───────────────────────────────────────────────────


def _noms(client, url):
    return [t.name for t in client.get(url).context["cl"].result_list]


def test_liste_arbres_sans_archives_par_defaut(client, staff):
    _arbre("Arbre brouillon", DecisionTree.STATUS_DRAFT, region_code="44")
    _arbre("Arbre archivé", DecisionTree.STATUS_ARCHIVE, region_code="44")
    noms = _noms(client, LISTE_ARBRES)
    assert "Arbre brouillon" in noms
    assert "Arbre archivé" not in noms
    assert "Arbre archivé" in _noms(client, LISTE_ARBRES + "?statut=tout")
    assert _noms(client, LISTE_ARBRES + "?statut=archive") == ["Arbre archivé"]


def test_liste_arbres_boutons_groupes(client, staff):
    _arbre("Arbre brouillon", DecisionTree.STATUS_DRAFT, region_code="44")
    html = client.get(LISTE_ARBRES).content.decode()
    assert 'class="nitrates-actions-ligne"' in html
    assert "ZAR GE" in html


# ─── #717 Accès rapide de l'éditeur d'arbre ──────────────────────────────────


ARBRE_MINI = """\
metadata:
  version: "0.0.1-test"
arbre:
  noeud:
    type_noeud: "catalogue"
    id: "n_root"
    champ: "en_zv"
    source: "sig"
    branches:
      - valeur: true
        regle:
          id: "r_ok"
          type: "interdiction"
          code_prescription: ["pc11"]
"""


@pytest.fixture
def pan_zar(make_active_tree):
    pan = make_active_tree(ARBRE_MINI, name="PAN test")
    pan.scope = "national"
    pan.save()
    zar = DecisionTree.objects.create(
        name="ZAR Grand Est",
        status=DecisionTree.STATUS_ACTIVE,
        scope="zar",
        region_code="44",
        contenu=pan.contenu,
        contenu_yaml_brut=pan.contenu_yaml_brut,
    )
    return pan, zar


def test_barre_editeur_menu_arbres_actifs_et_pc(client, staff, pan_zar):
    pan, zar = pan_zar
    html = client.get(f"/admin/nitrates/arbre-decision/?tree_id={zar.pk}").content
    html = html.decode()
    assert "Arbres actifs ▾" in html
    assert f'href="/admin/nitrates/arbre-decision/?tree_id={pan.pk}"' in html
    assert (
        f'href="/admin/nitrates/arbre-decision/?tree_id={zar.pk}"\n'
        '                   aria-current="page"'
    ) in html
    assert 'href="/admin/nitrates/codeprescription/"' in html
    assert ">KPI<" not in html

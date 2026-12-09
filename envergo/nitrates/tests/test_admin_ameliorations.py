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

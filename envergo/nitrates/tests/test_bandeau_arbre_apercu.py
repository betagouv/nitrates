"""#684 : bandeau « evaluation sur un arbre specifique, hors cascade ».

Avec `?draft_tree_id=<pk>`, le simulateur evalue CE seul arbre, sans la cascade
PAN / PAR / ZAR (un PAR qui renvoie au PAN sur une feuille vide y donne « non
disponible »). Le bandeau le signale, avec un lien vers l'arbre et un lien pour
revenir a la cascade globale. En cascade normale, rien n'est affiche.
"""

import pytest
from django.contrib.auth import get_user_model
from django.contrib.sites.models import Site

from envergo.nitrates.models import DecisionTree

pytestmark = pytest.mark.django_db


@pytest.fixture
def nitrates_site(settings):
    settings.ENVERGO_NITRATES_DOMAIN = "testserver"
    site, _ = Site.objects.get_or_create(domain="testserver")
    site.name = "Simulateur nitrates"
    site.save()
    return site


@pytest.fixture
def brouillon(db):
    return DecisionTree.objects.create(
        name="PAR Auvergne-Rhône-Alpes",
        status=DecisionTree.STATUS_DRAFT,
        scope=DecisionTree.SCOPE_REGION,
        region_code="84",
        contenu={},
    )


@pytest.fixture
def superuser(db):
    return get_user_model().objects.create_user(
        email="su@test.local", name="Su", password="x", is_staff=True, is_superuser=True
    )


def test_bandeau_affiche_en_evaluation_hors_cascade(
    client, nitrates_site, brouillon, superuser
):
    client.force_login(superuser)
    html = client.get(
        "/simulateur/", {"draft_tree_id": brouillon.pk, "occupation_sol": "x"}
    ).content.decode()
    assert "data-arbre-apercu" in html
    assert "Évaluation sur un arbre spécifique, hors cascade" in html
    assert "PAR Auvergne-Rhône-Alpes" in html
    assert f"draft_tree_id={brouillon.pk}" in html
    # Lien vers l'arbre dans l'editeur.
    assert (
        f"/admin/nitrates/arbre-decision/?tree_id={brouillon.pk}&amp;mode=lecture"
        in html
    )
    # Lien de sortie : meme URL, sans draft_tree_id.
    assert 'href="/simulateur/?occupation_sol=x" data-arbre-apercu-cascade' in html
    assert "bandeau_arbre_apercu.js" in html


def test_pas_de_bandeau_en_cascade_normale(client, nitrates_site, superuser):
    client.force_login(superuser)
    html = client.get("/simulateur/").content.decode()
    assert "data-arbre-apercu" not in html
    assert "bandeau_arbre_apercu.js" not in html


def test_pas_de_bandeau_si_le_parametre_est_refuse(client, nitrates_site, brouillon):
    """Anonyme : la garde retire draft_tree_id, la cascade normale s'applique."""
    html = client.get("/simulateur/", {"draft_tree_id": brouillon.pk}).content.decode()
    assert "data-arbre-apercu" not in html


def test_pas_de_bandeau_si_larbre_nexiste_pas(client, nitrates_site, superuser):
    client.force_login(superuser)
    html = client.get("/simulateur/", {"draft_tree_id": "999999"}).content.decode()
    assert "data-arbre-apercu" not in html

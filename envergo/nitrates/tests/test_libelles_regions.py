"""Les codes region INSEE ne s'affichent jamais seuls : libelle partout (#640)."""

import pytest
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.template import Context, Template
from django.test import RequestFactory
from django.urls import reverse

from envergo.nitrates.admin import RegionListFilter, RetourUtilisateurAdmin
from envergo.nitrates.models import RetourUtilisateur
from envergo.nitrates.models_referentiels import REGION_CODE_CHOICES
from envergo.nitrates.regions import REGIONS, libelle_region

pytestmark = pytest.mark.django_db

User = get_user_model()


def test_libelle_region():
    assert libelle_region("44") == "Grand Est"
    assert libelle_region("53") == "Bretagne"
    assert libelle_region("") == ""
    assert libelle_region(None) == ""


def test_choices_sans_code_dans_le_libelle():
    for code, label in REGION_CODE_CHOICES:
        assert label == REGIONS[code]
        assert f"({code})" not in label


def test_filtre_template_libelle_region():
    rendu = Template("{% load nitrates_tags %}{{ c|libelle_region }}").render(
        Context({"c": "44"})
    )
    assert rendu == "Grand Est"


def test_filtre_liste_libelles():
    f = RegionListFilter(
        RequestFactory().get("/"), {}, RetourUtilisateur, RetourUtilisateurAdmin
    )
    lookups = dict(f.lookups(None, None))
    assert lookups["44"] == "Grand Est"
    assert all(not label.isdigit() for label in lookups.values())


def test_changelist_retours_affiche_le_libelle(client):
    su = User.objects.create_user(
        email="su@test.local", name="Su", password="x", is_staff=True, is_superuser=True
    )
    client.force_login(su)
    RetourUtilisateur.objects.create(
        type=RetourUtilisateur.Type.INTERET_REGION, region_code="53"
    )
    url = reverse(
        "admin:%s_%s_changelist"
        % (RetourUtilisateur._meta.app_label, RetourUtilisateur._meta.model_name)
    )
    resp = client.get(url)
    assert resp.status_code == 200
    html = resp.content.decode()
    assert "Bretagne" in html
    assert RetourUtilisateur in admin.site._registry


@pytest.mark.parametrize("modele", ["decisiontree", "codeprescription"])
def test_changelists_region_sans_erreur(client, modele):
    su = User.objects.create_user(
        email="su2@test.local",
        name="Su",
        password="x",
        is_staff=True,
        is_superuser=True,
    )
    client.force_login(su)
    resp = client.get(
        reverse(f"admin:nitrates_{modele}_changelist") + "?region_code=44"
    )
    assert resp.status_code == 200

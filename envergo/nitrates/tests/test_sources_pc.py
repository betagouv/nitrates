"""Sources réglementaires structurées des PC (#700)."""

import importlib

import pytest
from django.apps import apps as django_apps
from django.contrib.sites.models import Site
from django.core.management import call_command

from envergo.nitrates import historique
from envergo.nitrates.admin import CodePrescriptionForm, SourcesReglementairesField
from envergo.nitrates.models import CodePrescription, LienReference
from envergo.nitrates.sources_pc import (
    blocs_affiches,
    extraire_sources_legacy,
    parser_citation,
)

PAR_ARA = "Arrêté préfectoral régional du 19/07/2024 (PAR 7 Auvergne-Rhône-Alpes)"
PAR_BZH = "PAR Bretagne modifié (arrêté préfectoral régional du 28/08/2026)"


def _blocs_legacy(citation):
    return {
        "schema": 1,
        "blocs": [
            {"type": "titre_principal", "data": {"texte": "Digestats en septembre"}},
            {"type": "paragraphe", "data": {"texte": "Le principe."}},
            {"type": "titre_paragraphe", "data": {"texte": "Référence"}},
            {"type": "paragraphe", "data": {"texte": citation}},
        ],
    }


# ─── Parseur ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "citation, attendu",
    [
        (
            f"{PAR_ARA}, art. 2-I 2° a ",
            [{"texte": PAR_ARA, "articles": "art. 2-I 2° a"}],
        ),
        (
            f"{PAR_BZH}, annexe 6, note (2).",
            [{"texte": PAR_BZH, "articles": "annexe 6, note (2)"}],
        ),
        (
            f"{PAR_BZH}, annexe 6, note (1) ; arrêté GREN Bretagne du 29/03/2023.",
            [
                {"texte": PAR_BZH, "articles": "annexe 6, note (1)"},
                {"texte": "Arrêté GREN Bretagne du 29/03/2023"},
            ],
        ),
        ("", []),
    ],
)
def test_parser_citation(citation, attendu):
    assert parser_citation(citation) == attendu


def test_extraction_depuis_les_blocs():
    blocs = _blocs_legacy(f"{PAR_ARA}, art. 2-I 3°.")
    assert extraire_sources_legacy(blocs) == [
        {"texte": PAR_ARA, "articles": "art. 2-I 3°"}
    ]
    # Pas de section Référence : rien à extraire.
    assert extraire_sources_legacy({"blocs": blocs["blocs"][:2]}) == []


# ─── Rendu ───────────────────────────────────────────────────────────────────


def test_sans_source_les_blocs_sont_rendus_tels_quels():
    blocs = _blocs_legacy("Texte libre")
    assert blocs_affiches(blocs, []) == blocs["blocs"]


def test_la_section_legacy_est_remplacee_par_la_section_generee():
    blocs = _blocs_legacy("Ancienne citation, art. 1")
    rendu = blocs_affiches(
        blocs, [{"texte": PAR_ARA, "articles": "art. 2-I", "lien": "https://x.fr"}]
    )
    textes = [str(b["data"].get("texte")) for b in rendu]
    assert not any("Ancienne citation" in t for t in textes)
    assert rendu[-2] == {"type": "titre_paragraphe", "data": {"texte": "Référence"}}
    assert rendu[-1]["data"]["texte"] == [
        {"texte": PAR_ARA, "lien": "https://x.fr"},
        {"texte": ", art. 2-I"},
    ]


def test_plusieurs_sources_en_liste():
    rendu = blocs_affiches({"blocs": []}, [{"texte": "A"}, {"texte": "B"}])
    assert rendu[0]["data"]["texte"] == "Références"
    assert rendu[1]["type"] == "liste"
    assert len(rendu[1]["data"]["items"]) == 2


@pytest.mark.django_db
def test_page_publique_affiche_la_source_avec_son_lien(client, settings):
    settings.ENVERGO_NITRATES_DOMAIN = "testserver"
    Site.objects.get_or_create(domain="testserver")
    LienReference.objects.create(identifiant="par_ara", url="/static/par_ara.pdf")
    pc = CodePrescription.objects.create(
        identifiant="pc_test_700",
        blocs=_blocs_legacy("Ancienne citation, art. 1"),
        sources_reglementaires=[
            {"texte": PAR_ARA, "articles": "art. 2-I", "lien_ref": "par_ara"}
        ],
    )
    html = client.get(f"/prescription/{pc.identifiant}/").content.decode()
    assert "Ancienne citation" not in html
    assert 'href="/static/par_ara.pdf"' in html
    assert "art. 2-I" in html


@pytest.mark.django_db
def test_loader_expose_les_sources_dans_les_blocs():
    from envergo.nitrates.yaml_tree.loader import _build_referentiels

    CodePrescription.objects.create(
        identifiant="pc_test_700",
        blocs=_blocs_legacy("x"),
        sources_reglementaires=[{"texte": PAR_BZH, "articles": "art. 4.1"}],
    )
    entry = _build_referentiels()["codes_prescription"]["pc_test_700"]
    assert entry["blocs"][-1]["data"]["texte"][0]["texte"] == PAR_BZH


# ─── Migration + commande ────────────────────────────────────────────────────


@pytest.mark.django_db
def test_migration_extrait_sans_toucher_aux_blocs():
    blocs = _blocs_legacy(f"{PAR_ARA}, art. 2-II.")
    pc = CodePrescription.objects.create(identifiant="pc_test_700", blocs=blocs)
    deja = CodePrescription.objects.create(
        identifiant="pc_test_700b",
        blocs=_blocs_legacy("Autre, art. 9"),
        sources_reglementaires=[{"texte": "Saisi à la main"}],
    )
    migration = importlib.import_module(
        "envergo.nitrates.migrations.0046_sources_reglementaires_pc"
    )
    migration.extraire_sources(django_apps, None)
    pc.refresh_from_db()
    deja.refresh_from_db()
    assert pc.sources_reglementaires == [{"texte": PAR_ARA, "articles": "art. 2-II"}]
    assert pc.blocs == blocs
    assert deja.sources_reglementaires == [{"texte": "Saisi à la main"}]


@pytest.mark.django_db
def test_commande_simulation_puis_application():
    CodePrescription.objects.create(
        identifiant="pc_test_700", blocs=_blocs_legacy(f"{PAR_BZH}, art. 6.1.")
    )
    call_command("extraire_sources_pc")
    assert (
        CodePrescription.objects.get(identifiant="pc_test_700").sources_reglementaires
        == []
    )
    call_command("extraire_sources_pc", "--appliquer")
    assert CodePrescription.objects.get(
        identifiant="pc_test_700"
    ).sources_reglementaires == [{"texte": PAR_BZH, "articles": "art. 6.1"}]


@pytest.mark.django_db
def test_insertion_sans_le_champ_recoit_le_defaut_en_base():
    """Compatibilité : du code qui ignore encore le champ (autre branche,
    script SQL) peut toujours insérer une PC."""
    from django.db import connection

    with connection.cursor() as cur:
        cur.execute(
            "INSERT INTO nitrates_codeprescription (identifiant, mots_cles, blocs, "
            "toujours_affiche, plafond, scope, region_code, ordre_affichage) "
            "VALUES ('pc_sql_700', '', '{}'::jsonb, false, false, 'national', '', 0)"
        )
    assert (
        CodePrescription.objects.get(identifiant="pc_sql_700").sources_reglementaires
        == []
    )


# ─── Historique + admin ──────────────────────────────────────────────────────


@pytest.mark.django_db
def test_instantane_sans_source_inchange():
    pc = CodePrescription.objects.create(identifiant="pc_test_700")
    assert "sources_reglementaires" not in historique.instantane(pc)
    pc.sources_reglementaires = [{"texte": "A"}]
    assert historique.instantane(pc)["sources_reglementaires"] == [{"texte": "A"}]


@pytest.mark.django_db
def test_champ_admin_aller_retour():
    LienReference.objects.create(identifiant="par_ara", url="/x.pdf")
    champ = SourcesReglementairesField(required=False)
    saisie = f"{PAR_ARA} | art. 2-I | ref:par_ara\nArrêté GREN\n\n"
    sources = champ.clean(saisie)
    assert sources == [
        {"texte": PAR_ARA, "articles": "art. 2-I", "lien_ref": "par_ara"},
        {"texte": "Arrêté GREN"},
    ]
    assert champ.prepare_value(sources) == (
        f"{PAR_ARA} | art. 2-I | ref:par_ara\nArrêté GREN"
    )


@pytest.mark.django_db
@pytest.mark.parametrize(
    "saisie", ["A | b | c | d", " | art. 1", "A | b | javascript:alert(1)", "A||ref:x"]
)
def test_champ_admin_refuse_les_saisies_invalides(saisie):
    from django import forms

    with pytest.raises(forms.ValidationError):
        SourcesReglementairesField(required=False).clean(saisie)


def test_le_formulaire_admin_porte_le_champ():
    assert isinstance(
        CodePrescriptionForm.base_fields["sources_reglementaires"],
        SourcesReglementairesField,
    )

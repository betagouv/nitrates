"""Titres et favicons d'onglet parlants (#701)."""

import re

import pytest
from django.contrib.sites.models import Site
from django.template import Context, Template

from envergo.nitrates.models import CodePrescription, DecisionTree
from envergo.nitrates.onglet import (
    onglet_arbre,
    onglet_prescription,
    onglet_simulation,
    territoire,
)
from envergo.users.tests.factories import UserFactory

pytestmark = pytest.mark.django_db


def _titre(html):
    return " ".join(re.search(r"<title>(.*?)</title>", html, re.S).group(1).split())


def _metas(html):
    return dict(re.findall(r'<meta name="onglet-(\w+)" content="([^"]*)"', html))


@pytest.fixture
def nitrates_site(settings):
    settings.ENVERGO_NITRATES_DOMAIN = "testserver"
    Site.objects.get_or_create(domain="testserver")


@pytest.fixture
def staff(client):
    user = UserFactory(is_staff=True, is_superuser=True)
    client.force_login(user)
    return user


# ─── Données d'onglet ────────────────────────────────────────────────────────


def test_territoire():
    assert territoire("national") == "PAN"
    assert territoire("region", "84") == "PAR AURA"
    assert territoire("zar", "44") == "ZAR GE"


def test_onglet_arbre_abrege_la_region_sans_doublon():
    tree = DecisionTree(
        name="ZAR Auvergne-Rhône-Alpes – v2", scope="zar", region_code="84"
    )
    og = onglet_arbre(tree)
    assert og["titre"] == "ZAR AURA – v2 (brouillon)"
    assert og["badge"] == "AURA"
    assert og["icone"] == "🌳"


def test_onglet_arbre_prefixe_le_territoire_absent_du_nom():
    tree = DecisionTree(name="Arbre maïs", scope="region", region_code="53")
    tree.status = DecisionTree.STATUS_ACTIVE
    assert onglet_arbre(tree)["titre"] == "PAR BZH · Arbre maïs"


def test_onglet_prescription_reprend_le_titre_du_contenu():
    pc = CodePrescription(
        identifiant="pc12_zar_ge",
        scope="zar",
        region_code="44",
        blocs={"blocs": [{"type": "titre_principal", "data": {"texte": "Plafond"}}]},
    )
    og = onglet_prescription(pc)
    assert og["titre"] == "PC12_ZAR_GE · Plafond"
    assert og["badge"] == "GE"


def test_onglet_simulation_resume_le_cas():
    referentiels = {
        "sous_cultures": {"vignes": {"libelle_public": "Vignes"}},
        "sous_fertilisants": {"fv": {"libelle_public": "Fumier de volailles"}},
    }
    data = {"sous_culture_form": "vignes", "sous_fertilisant": "fv"}
    catalog = {"region_code": "44", "department_code": "51", "en_zar": True}
    qc = [{"libelle": "Oui, plan d'épandage"}, {"libelle": "true"}]
    og = onglet_simulation(data, referentiels, catalog, qc, qc_en_attente=False)
    assert og["titre"] == (
        "Vignes · Fumier de volailles · Grand Est (51) · ZAR · Oui, plan d'épandage"
    )
    assert og["defilant"] is True
    assert og["icone"] == "🗓️" and og["badge"] == "GE"
    # Libellés de type réglementaire = traductions paresseuses.
    from django.utils.functional import lazy

    paresseux = lazy(lambda: "Type II", str)()
    og2 = onglet_simulation(
        {"type_fertilisant": "type_II"},
        {"types_fertilisants": {"type_II": {"libelle_public": paresseux}}},
        {},
        [],
        qc_en_attente=False,
    )
    assert og2["titre"] == "Type II"
    attente = onglet_simulation(data, referentiels, catalog, [], qc_en_attente=True)
    assert attente["titre"].startswith("Questions · ")
    assert attente["defilant"] is False


# ─── Tag ─────────────────────────────────────────────────────────────────────


def _rendre(source, **ctx):
    return Template("{% load onglet_tags %}" + source).render(Context(ctx))


def test_tag_sans_favicon_ne_pose_que_le_defilement():
    html = _rendre(
        "{% onglet_meta onglet=og favicon=False %}",
        og={"icone": "🗓️", "badge": "GE", "defilant": True},
    )
    assert _metas(html) == {"defilant": "1"}
    assert "nitrates/onglet.js" in html


def test_tag_echappe_les_valeurs():
    html = _rendre('{% onglet_meta icone="🌳" badge=b %}', b='"><script>')
    assert "<script>" not in html.replace('<script defer src="', "")


# ─── Pages ───────────────────────────────────────────────────────────────────

URL_RESULTAT = (
    "/simulateur/?lat=49.2583&lng=4.0345&code_insee=51454"
    "&categorie_culture=autres_cultures_principales"
    "&sous_culture_form=cultures_perennes_vignes&occupation_sol=culture_principale"
    "&sous_culture=autres_cultures&categorie_fertilisant=fumiers"
    "&sous_fertilisant=fumier_volaille&type_fertilisant=type_II"
)


def test_admin_fiche_pc_titree_par_la_pc(client, staff):
    pc = CodePrescription.objects.get(identifiant="pc11_ge")
    html = client.get(f"/admin/nitrates/codeprescription/{pc.pk}/change/").content
    html = html.decode()
    assert _titre(html).startswith("PC11_GE")
    assert _metas(html) == {"icone": "📜", "badge": "GE"}


def test_admin_liste_pc_titree_prescriptions_conditionnees(client, staff):
    html = client.get("/admin/nitrates/codeprescription/").content.decode()
    assert _titre(html).startswith("Prescriptions conditionnées")
    assert _metas(html)["icone"] == "📜"


def test_admin_fiche_arbre(client, staff):
    tree = DecisionTree.objects.create(
        name="PAR Auvergne-Rhône-Alpes",
        scope="region",
        region_code="84",
        contenu={},
    )
    html = client.get(f"/admin/nitrates/decisiontree/{tree.pk}/change/").content
    html = html.decode()
    assert _titre(html).startswith("PAR AURA (brouillon)")
    assert _metas(html) == {"icone": "🌳", "badge": "AURA"}


def test_page_pc_publique_sans_favicon_pour_un_visiteur(client, nitrates_site):
    html = client.get("/prescription/pc11_ge/").content.decode()
    assert _titre(html).startswith("PC11_GE")
    assert "icone" not in _metas(html)
    assert "dsfr/dist/favicon" in html


@pytest.mark.parametrize("connecte", [False, True])
def test_resultat_titre_defilant(client, nitrates_site, connecte, settings):
    if connecte:
        client.force_login(UserFactory(is_staff=True))
    html = client.get(URL_RESULTAT).content.decode()
    assert "Vignes" in _titre(html)
    metas = _metas(html)
    assert metas["defilant"] == "1"
    # Site officiel : la Marianne reste, même pour l'équipe connectée.
    assert "icone" not in metas
    assert "dsfr/dist/favicon" in html


def test_simulateur_vide_garde_son_titre(client, nitrates_site):
    html = client.get("/simulateur/").content.decode()
    assert _titre(html).startswith("Conditions d'épandage")
    assert "defilant" not in _metas(html)


def test_accueil_admin_nitrates_pastille_chaque_modele(client, staff, settings):
    settings.NITRATES_POC_APLSH = True
    html = client.get("/admin/nitrates/").content.decode()
    pastilles = dict(
        re.findall(
            r'class="model-(\w+)">\s*<th scope="row">\s*'
            r'<span class="nitrates-model-icon">([^<]*)</span>',
            html,
        )
    )
    assert pastilles["revisioncontenu"] == "🕰️"
    assert pastilles["lienreference"] == "🔗"
    assert pastilles["referentielaplsh"] == "🧪"
    assert pastilles["retourutilisateur"] == "💬"
    assert pastilles["decisiontree"] == "🌳"
    assert all(pastilles.values()), pastilles

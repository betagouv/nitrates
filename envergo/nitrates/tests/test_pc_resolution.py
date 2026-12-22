"""Survol d'une PC dans un arbre : la PC résolue par la cascade (#757).

Un PAR Bretagne cite pc12 ; s'il existe une pc12_bzh, c'est elle que le
simulateur affiche. Le survol doit le dire : code de l'arbre barré, PC
résolue à côté.
"""

import pytest

from envergo.nitrates.models import CodePrescription, DecisionTree
from envergo.users.tests.factories import UserFactory

pytestmark = pytest.mark.django_db

URL = "/admin/nitrates/pc-resolution/"


@pytest.fixture
def staff(client):
    user = UserFactory(is_staff=True, is_superuser=True)
    client.force_login(user)
    return user


@pytest.fixture
def pcs(db):
    """Deux PC de base dédiées, une déclinaison Bretagne, une ZAR Grand Est,
    une fusion et sa déclinaison Bretagne."""
    a = CodePrescription.objects.create(identifiant="pct_a")
    b = CodePrescription.objects.create(identifiant="pct_b")
    CodePrescription.objects.create(
        identifiant="pct_b_bzh", scope="region", region_code="53", variante_de=b
    )
    CodePrescription.objects.create(
        identifiant="pct_b_zar_ge", scope="zar", region_code="44", variante_de=b
    )
    fusion = CodePrescription.objects.create(identifiant="pct_a_pct_b")
    fusion.composants_fusion.set([a, b])
    CodePrescription.objects.create(
        identifiant="pct_a_pct_b_bzh",
        scope="region",
        region_code="53",
        variante_de=fusion,
    )


def _arbre(scope, region=""):
    return DecisionTree.objects.create(
        name=f"arbre {scope} {region}",
        status=DecisionTree.STATUS_ACTIVE,
        scope=scope,
        region_code=region,
        contenu={},
    )


def test_par_regional_montre_la_declinaison(client, staff, pcs):
    par = _arbre("region", "53")
    r = client.get(URL, {"code": "pct_b", "tree": par.pk}).json()
    assert r["resolue"] == "pct_b_bzh"
    assert r["differe"] is True
    assert r["fusion"] is None
    assert r["geo"] == "Bretagne"


def test_arbre_d_une_autre_region_garde_la_base(client, staff, pcs):
    par = _arbre("region", "32")
    r = client.get(URL, {"code": "pct_b", "tree": par.pk}).json()
    assert r["resolue"] == "pct_b" and r["differe"] is False


def test_zar_prend_la_declinaison_zar_pas_un_par(client, staff, pcs):
    zar = _arbre("zar", "44")
    assert client.get(URL, {"code": "pct_b", "tree": zar.pk}).json()["resolue"] == (
        "pct_b_zar_ge"
    )
    par = _arbre("region", "44")
    assert client.get(URL, {"code": "pct_b", "tree": par.pk}).json()["resolue"] == (
        "pct_b"
    )


def test_fusion_des_codes_de_la_feuille_puis_declinaison(client, staff, pcs):
    par = _arbre("region", "53")
    r = client.get(
        URL, {"code": "pct_b", "groupe": "pct_a,pct_b", "tree": par.pk}
    ).json()
    assert r["fusion"] == {"code": "pct_a_pct_b", "composants": ["pct_a", "pct_b"]}
    assert r["resolue"] == "pct_a_pct_b_bzh"
    # même réponse depuis l'autre composant de la feuille
    r = client.get(
        URL, {"code": "pct_a", "groupe": "pct_a,pct_b", "tree": par.pk}
    ).json()
    assert r["resolue"] == "pct_a_pct_b_bzh"
    # seule sur sa feuille, pct_a n'est ni fusionnée ni déclinée
    r = client.get(URL, {"code": "pct_a", "tree": par.pk}).json()
    assert r["resolue"] == "pct_a" and r["differe"] is False


def test_arbre_national_liste_les_declinaisons(client, staff, pcs):
    # un seul arbre national actif par contrainte : on prend celui du seed
    pan = DecisionTree.objects.filter(
        scope="national", status=DecisionTree.STATUS_ACTIVE
    ).first() or _arbre("national")
    r = client.get(URL, {"code": "pct_b", "tree": pan.pk}).json()
    assert r["resolue"] == "pct_b" and r["differe"] is False and r["geo"] == ""
    assert r["declinaisons"] == [
        {"code": "pct_b_bzh", "zone": "Bretagne"},
        {"code": "pct_b_zar_ge", "zone": "ZAR Grand Est"},
    ]


def test_region_explicite_sans_arbre(client, staff, pcs):
    """Vue cascade : pas d'arbre unique, la région choisie fait foi."""
    r = client.get(URL, {"code": "pct_b", "region": "53"}).json()
    assert r["resolue"] == "pct_b_bzh"
    r = client.get(URL, {"code": "pct_b", "region": "44", "zar": "1"}).json()
    assert r["resolue"] == "pct_b_zar_ge"


def test_code_inconnu_ou_absent(client, staff, pcs):
    r = client.get(URL, {"code": "pc_nexiste_pas"}).json()
    assert r["connue"] is False and r["resolue"] == "pc_nexiste_pas"
    assert client.get(URL).status_code == 400


def test_reserve_au_staff(client, pcs):
    r = client.get(URL, {"code": "pct_b"})
    assert r.status_code == 302


@pytest.mark.urls("config.urls_nitrates")
def test_les_liens_d_une_feuille_portent_le_groupe():
    from envergo.nitrates.templatetags.yaml_admin_extras import lien_pc, liens_pc

    html = liens_pc(["pc1", "pc12"])
    assert html.count('data-pc-groupe="pc1,pc12"') == 2
    assert 'data-pc-groupe="pc4"' in lien_pc("pc4")

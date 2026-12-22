"""Prescription limitee a une periode (#729) : editeur d'arbre.

Dans le formulaire d'une regle, chaque prescription dit a quoi elle
s'applique : toutes les periodes sous condition (defaut) ou une seule.
"""

import re
import textwrap

import pytest
from django.contrib.auth import get_user_model
from django.http import QueryDict
from django.urls import reverse

from envergo.nitrates.models import DecisionTree
from envergo.nitrates.yaml_admin.forms import RegleForm

pytestmark = pytest.mark.django_db

ASC = "autorisation_sous_condition"


# ─── Editeur admin ───────────────────────────────────────────────────────────


def _form(lignes, periodes=2):
    q = QueryDict(mutable=True)
    q.update({"id": "r_x", "type": "mixte"})
    for i in range(periodes):
        q[f"periodes-{i}-du"] = "01/07" if i == 0 else "01/02"
        q[f"periodes-{i}-au"] = "31/08" if i == 0 else "28/02"
        q[f"periodes-{i}-regime"] = ASC
    for code, periode in lignes:
        q.appendlist("code_prescription", code)
        q.appendlist("code_prescription_periode", periode)
    form = RegleForm(q)
    form.is_valid()
    return form


def test_form_range_chaque_prescription_a_sa_place():
    data = _form([("pc1", ""), ("pc_ete", "0"), ("pc_hiver", "1")]).to_new_data()
    assert data["code_prescription"] == "pc1"
    assert [p.get("code_prescription") for p in data["periodes"]] == [
        "pc_ete",
        "pc_hiver",
    ]


def test_form_plusieurs_prescriptions_sur_la_meme_periode():
    data = _form([("pc_a", "1"), ("pc_b", "1")]).to_new_data()
    assert data["code_prescription"] is None
    assert [p.get("code_prescription") for p in data["periodes"]] == [
        None,
        ["pc_a", "pc_b"],
    ]


def test_form_meme_prescription_sur_deux_periodes():
    data = _form([("pc_x", "0"), ("pc_x", "1")]).to_new_data()
    assert [p.get("code_prescription") for p in data["periodes"]] == ["pc_x", "pc_x"]


def test_form_ligne_vide_ignoree_sans_decaler_les_periodes():
    data = _form([("", "0"), ("pc_hiver", "1")]).to_new_data()
    assert [p.get("code_prescription") for p in data["periodes"]] == [None, "pc_hiver"]


def test_form_sans_champ_de_periode_tout_va_sur_la_regle():
    """Ancien formulaire ou appel direct : comportement historique."""
    q = QueryDict(mutable=True)
    q.update({"id": "r_x", "type": "interdiction"})
    q.appendlist("code_prescription", "pc4")
    q.appendlist("code_prescription", "pc11")
    form = RegleForm(q)
    form.is_valid()
    assert form.to_new_data()["code_prescription"] == ["pc4", "pc11"]


def test_form_periode_inexistante():
    form = _form([("pc_x", "5")])
    assert not form.is_valid()
    assert "période #6" in str(form.errors)


@pytest.fixture
def staff(db):
    return get_user_model().objects.create_user(
        email="staff729@test.local", name="Staff", password="x", is_staff=True
    )


@pytest.fixture
def brouillon(make_active_tree):
    DecisionTree.objects.all().delete()
    texte = textwrap.dedent(
        """\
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
                  id: "r_main"
                  type: "mixte"
                  code_prescription: "pc1"
                  periodes:
                    - du: "01/07"
                      au: "31/08"
                      regime: "autorisation_sous_condition"
                      code_prescription: "pc6"
                    - du: "01/09"
                      au: "31/01"
                      regime: "interdiction"
                    - du: "01/02"
                      au: "28/02"
                      regime: "autorisation_sous_condition"
        """
    )
    actif = make_active_tree(texte)
    return DecisionTree.objects.create(
        name=actif.name,
        status=DecisionTree.STATUS_DRAFT,
        contenu=actif.contenu,
        contenu_yaml_brut=actif.contenu_yaml_brut,
        parent=actif,
    )


def _url_edition(tree):
    return (
        reverse("nitrates_admin_yaml_edit_regle", kwargs={"tree_pk": tree.pk})
        + "?path=n_root&valeur=True"
    )


def _lignes_du_formulaire(html):
    """(code choisi, periode choisie) pour chaque ligne du widget."""
    lignes = []
    for bloc in re.findall(r"<div class=\"yaml-tree__pc-row\".*?</div>", html, re.S):
        code = re.search(r'name="code_prescription"\s+value="([^"]*)"', bloc)
        if code is None:
            code = re.search(r'<option value="([^"]*)"\s+selected', bloc)
        periode = re.search(
            r'name="code_prescription_periode".*?<option value="(\d+)"\s+selected',
            bloc,
            re.S,
        )
        lignes.append(
            (code.group(1) if code else "", periode.group(1) if periode else "")
        )
    return lignes


POST_VALIDE = {
    "id": "r_main",
    "type": "mixte",
    "periodes-0-du": "01/07",
    "periodes-0-au": "31/08",
    "periodes-0-regime": ASC,
    "periodes-1-du": "01/09",
    "periodes-1-au": "31/01",
    "periodes-1-regime": "interdiction",
    "periodes-2-du": "01/02",
    "periodes-2-au": "28/02",
    "periodes-2-regime": ASC,
}


@pytest.mark.urls("config.urls_nitrates")
def test_formulaire_affiche_la_periode_de_chaque_prescription(client, staff, brouillon):
    client.force_login(staff)
    html = client.get(_url_edition(brouillon)).content.decode()
    assert _lignes_du_formulaire(html) == [("pc1", ""), ("pc6", "0")]
    # Periodes sous condition, et interdictions depuis #755.
    assert "seulement période #1 : 01/07 → 31/08" in html
    assert "seulement période #3 : 01/02 → 28/02" in html
    assert re.search(r"seulement période #2 : 01/09 → 31/01\s+\(interdiction\)", html)
    # le mode d'affichage est propose sur chaque ligne, tiroir par defaut
    assert html.count('name="code_prescription_affichage"') == 2
    assert not re.search(r'<option value="sous_(periode|calendrier)"\s+selected', html)


@pytest.mark.urls("config.urls_nitrates")
def test_enregistrer_deplace_une_prescription_vers_une_periode(
    client, staff, brouillon
):
    client.force_login(staff)
    reponse = client.post(
        _url_edition(brouillon),
        data={
            **POST_VALIDE,
            "code_prescription": ["pc6", "pc1"],
            "code_prescription_periode": ["0", "2"],
        },
    )
    assert reponse.status_code == 200, reponse.content[:400]
    brouillon.refresh_from_db()
    regle = brouillon.contenu["arbre"]["noeud"]["branches"][0]["regle"]
    assert "code_prescription" not in regle
    assert [p.get("code_prescription") for p in regle["periodes"]] == [
        "pc6",
        None,
        "pc1",
    ]
    # L'arbre affiche la prescription a cote de sa periode.
    html = reponse.content.decode()
    assert html.count("yaml-tree__periode-pc") == 2


@pytest.mark.urls("config.urls_nitrates")
def test_enregistrer_refuse_une_prescription_hors_periode_sous_condition(
    client, staff, brouillon
):
    """Erreur signalee, et le formulaire rendu garde les lignes saisies."""
    client.force_login(staff)
    reponse = client.post(
        _url_edition(brouillon),
        data={
            **POST_VALIDE,
            "periodes-1-regime": "plafonnement",
            "code_prescription": ["pc1", "pc6"],
            "code_prescription_periode": ["", "1"],
        },
    )
    assert reponse.status_code == 422
    html = reponse.content.decode()
    assert "autorisation sous condition" in html
    assert _lignes_du_formulaire(html) == [("pc1", ""), ("pc6", "1")]
    brouillon.refresh_from_db()
    regle = brouillon.contenu["arbre"]["noeud"]["branches"][0]["regle"]
    assert regle["periodes"][0]["code_prescription"] == "pc6"


@pytest.mark.urls("config.urls_nitrates")
def test_erreur_de_saisie_garde_les_prescriptions(client, staff, brouillon):
    """Date invalide : le formulaire revient avec toutes les lignes."""
    client.force_login(staff)
    reponse = client.post(
        _url_edition(brouillon),
        data={
            **POST_VALIDE,
            "periodes-2-au": "PASUNEDATE!",
            "code_prescription": ["pc1", "pc6"],
            "code_prescription_periode": ["", "2"],
        },
    )
    assert reponse.status_code == 422
    assert _lignes_du_formulaire(reponse.content.decode()) == [
        ("pc1", ""),
        ("pc6", "2"),
    ]

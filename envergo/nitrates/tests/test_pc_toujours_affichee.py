"""PC « toujours affichée » (#750) : rendue sous le calendrier, comme un plafond.

Une PC cochée « toujours affichée », portée par la règle, sort du tiroir
« Voir les conditions d'épandage spécifiques » et s'affiche en permanence sous
le calendrier, au même endroit et avec le même composant que les PC plafond.
Contrairement à un plafond, elle ne repeint pas en vert les périodes sous
condition. C'est la PC résolue (fusion, déclinaison régionale) qui compte.
"""

import json
import re
from types import SimpleNamespace

import pytest

from envergo.nitrates.models_referentiels import CodePrescription
from envergo.nitrates.templatetags.nitrates_tags import (
    calculatrice_data_json,
    codes_prescription_sous_calendrier,
    codes_prescription_tiroir,
    conditions_generales_a_du_contenu,
    drawer_conditions_a_du_contenu,
    lien_conditions_hors_periode,
    periodes_par_section,
    regle_uniquement_plafonds,
)
from envergo.nitrates.tests import test_moulinette_view as vue
from envergo.nitrates.tests import test_pc_par_periode as moteur
from envergo.nitrates.yaml_tree.parcours import _faire_resultat
from envergo.nitrates.yaml_tree.prescriptions import resoudre_codes_prescription

pytestmark = pytest.mark.django_db

nitrates_site = vue.nitrates_site
setup_geodata = vue.setup_geodata
_cache_referentiels_propre = moteur._cache_referentiels_propre
_yaml = moteur._yaml
ASC = moteur.ASC

REF = {
    "pc_cond": {},
    "pc_tjrs": {"toujours_affiche": True},
    "pc12": {"plafond": True},
}

SECTION_ASC = "Période d’autorisation sous condition"


def _regle(codes, **champs):
    return _faire_resultat(
        {
            "id": "r_test",
            "type": "mixte",
            "periodes": [
                {"du": "01/07", "au": "31/08", "regime": ASC},
                {"du": "01/09", "au": "30/06", "regime": "interdiction"},
            ],
            "code_prescription": codes,
            **champs,
        },
        [],
    )


# ─── Tags ────────────────────────────────────────────────────────────────────


def test_pc_toujours_affichee_rendue_sous_le_calendrier():
    regle = _regle(["pc_cond", "pc12", "pc_tjrs"])
    assert codes_prescription_sous_calendrier(regle, REF) == ["pc12", "pc_tjrs"]
    assert codes_prescription_tiroir(regle, REF) == ["pc_cond"]


def test_regle_qui_n_a_que_des_pc_toujours_affichees_n_a_pas_de_tiroir():
    regle = _regle(["pc_tjrs"])
    assert not conditions_generales_a_du_contenu(regle, REF)
    assert not drawer_conditions_a_du_contenu(regle, REF)
    # Une note garde le tiroir.
    assert drawer_conditions_a_du_contenu(_regle(["pc_tjrs"], note="note_1"), REF)


def test_pc_toujours_affichee_ne_repeint_pas_la_periode_sous_condition():
    """Propre aux plafonds : une PC toujours affichée n'est pas un plafond."""
    for codes in (["pc_tjrs"], ["pc12", "pc_tjrs"]):
        regle = _regle(codes)
        assert not regle_uniquement_plafonds(regle, REF)
        titres = [s["titre"] for s in periodes_par_section(regle, REF)]
        assert SECTION_ASC in titres
    assert regle_uniquement_plafonds(_regle(["pc12"]), REF)


def test_json_de_la_calculatrice():
    regle = _regle(["pc_cond", "pc12", "pc_tjrs"])
    data = calculatrice_data_json(regle, REF)
    assert data["codes_prescription_sous_calendrier"] == ["pc12", "pc_tjrs"]
    assert data["codes_prescription_plafond"] == ["pc12"]
    assert data["tous_plafonds"] is False
    assert calculatrice_data_json(_regle(["pc_tjrs"]), REF)["tous_plafonds"] is False


def test_pc_resolue_qui_compte():
    """Base non cochée, déclinaison régionale cochée : la parcelle de la région
    voit la déclinaison sous le calendrier, les autres la base au tiroir."""
    ref = {
        "pc_base": {},
        "pc_base_ge": {
            "toujours_affiche": True,
            "scope": "region",
            "region_code": "44",
            "variante_de": "pc_base",
        },
    }
    en_ge = resoudre_codes_prescription(["pc_base"], ref, region_code="44")
    assert codes_prescription_sous_calendrier(_regle(en_ge), ref) == ["pc_base_ge"]
    ailleurs = resoudre_codes_prescription(["pc_base"], ref, region_code="32")
    assert codes_prescription_sous_calendrier(_regle(ailleurs), ref) == []
    assert codes_prescription_tiroir(_regle(ailleurs), ref) == ["pc_base"]


def test_pc_de_post_traitement_toujours_affichee_sans_lien_hors_periode():
    """#703 : une PC de post-traitement rendue sous le calendrier n'a pas
    besoin du lien posé seul sous le récapitulatif."""

    def regle(code):
        return SimpleNamespace(
            type="interdiction",
            periodes=[{"du": "15/10", "au": "31/01", "regime": "interdiction"}],
            codes_prescription=[code],
            note=None,
            origines={
                "periodes": [],
                "codes_prescription": [
                    {"code": code, "source": "post_traitement", "id": "pt_a"}
                ],
            },
            to_json_dict=lambda: {"type": "calculatrice"},
        )

    assert lien_conditions_hors_periode(regle("pc_cond"), REF) is True
    assert lien_conditions_hors_periode(regle("pc_tjrs"), REF) is False
    # La trace garde le code de base ; la PC affichée (déclinée) est toujours
    # affichée : le tiroir est vide, pas de lien.
    declinee = regle("pc_cond")
    declinee.codes_prescription = ["pc_tjrs"]
    assert lien_conditions_hors_periode(declinee, REF) is False
    data = calculatrice_data_json(regle("pc_tjrs"), REF)
    assert data["conditions_hors_periode"] is False


# ─── Page de résultat ────────────────────────────────────────────────────────

URL = "/simulateur/?lng=4.0345&lat=49.2583"
TEXTE_TJRS = "Texte de la prescription toujours affichée."
TEXTE_COND = "Texte de la prescription conditionnelle."


def _bloc(texte):
    return {"schema": 1, "blocs": [{"type": "paragraphe", "data": {"texte": texte}}]}


@pytest.fixture
def prescriptions(db):
    CodePrescription.objects.create(
        identifiant="pc_tjrs", toujours_affiche=True, blocs=_bloc(TEXTE_TJRS)
    )
    CodePrescription.objects.create(identifiant="pc_cond", blocs=_bloc(TEXTE_COND))


def _arbre_statique(codes, **champs):
    return _yaml(
        {
            "id": "r_test",
            "type": "mixte",
            "periodes": [
                {"du": "01/07", "au": "31/08", "regime": ASC},
                {"du": "01/09", "au": "30/06", "regime": "interdiction"},
            ],
            "code_prescription": codes,
            **champs,
        }
    )


def _tiroir(html):
    debut = html.find('id="drawer-conditions"')
    return "" if debut < 0 else html[debut:]


def _sous_le_calendrier(html):
    """Ce qui est rendu entre le récapitulatif des périodes et le tiroir."""
    debut = html.index('<p class="periodes-section-titre">')
    fin = html.find('id="drawer-conditions"')
    if fin < 0:
        fin = len(html)
    return html[debut:fin]


def test_page_pc_toujours_affichee_sous_le_calendrier(
    client, nitrates_site, setup_geodata, make_active_tree, prescriptions
):
    make_active_tree(_arbre_statique(["pc_cond", "pc_tjrs"]))
    html = client.get(URL).content.decode()
    assert html.count(TEXTE_TJRS) == 1
    assert TEXTE_TJRS in _sous_le_calendrier(html)
    assert TEXTE_TJRS not in _tiroir(html)
    # Même composant que les PC plafond.
    assert re.search(
        r'<div class="fr-accordions-group fr-mt-3w">.*?' + re.escape(TEXTE_TJRS),
        _sous_le_calendrier(html),
        re.S,
    )
    # La PC conditionnelle reste au tiroir, derrière son lien.
    assert TEXTE_COND in _tiroir(html)
    assert "Voir les conditions d'épandage spécifiques" in html


def test_page_que_des_pc_toujours_affichees_sans_tiroir_ni_lien(
    client, nitrates_site, setup_geodata, make_active_tree, prescriptions
):
    make_active_tree(_arbre_statique(["pc_tjrs"]))
    html = client.get(URL).content.decode()
    assert TEXTE_TJRS in _sous_le_calendrier(html)
    assert 'id="drawer-conditions"' not in html
    assert 'href="#drawer-conditions"' not in html
    # La période reste sous condition (pas de vert comme pour un plafond).
    assert "Période d’autorisation sous condition :" in html


def test_page_pc_toujours_affichee_sur_une_periode_reste_au_tiroir(
    client, nitrates_site, setup_geodata, make_active_tree, prescriptions
):
    """Une PC posée sur une période (#729) vaut pour cette seule période :
    elle reste au tiroir, rattachée à sa période."""
    regle = {
        "id": "r_test",
        "type": "mixte",
        "periodes": [
            {
                "du": "01/07",
                "au": "31/08",
                "regime": ASC,
                "code_prescription": "pc_tjrs",
            },
            {"du": "01/09", "au": "30/06", "regime": "interdiction"},
        ],
    }
    make_active_tree(_yaml(regle))
    html = client.get(URL).content.decode()
    assert TEXTE_TJRS in _tiroir(html)
    assert TEXTE_TJRS not in _sous_le_calendrier(html)


def test_page_pc_resolue_qui_compte(
    client, nitrates_site, setup_geodata, make_active_tree, prescriptions
):
    """La feuille cite la base (non cochée) ; en Grand Est c'est la
    déclinaison cochée qui s'affiche, donc sous le calendrier."""
    base = CodePrescription.objects.create(
        identifiant="pc_base", blocs=_bloc("Texte de la base.")
    )
    CodePrescription.objects.create(
        identifiant="pc_base_ge",
        scope="region",
        region_code="44",
        variante_de=base,
        toujours_affiche=True,
        blocs=_bloc("Texte de la déclinaison Grand Est."),
    )
    make_active_tree(_arbre_statique(["pc_base"]))
    html = client.get(URL).content.decode()
    assert "Texte de la base." not in html
    assert "Texte de la déclinaison Grand Est." in _sous_le_calendrier(html)
    assert 'id="drawer-conditions"' not in html


def test_page_calendrier_dynamique(
    client, nitrates_site, setup_geodata, make_active_tree, prescriptions
):
    regle = {
        "id": "r_dynamique",
        "type": "calculatrice",
        "composant": "calendrier_dynamique_couvert",
        "inputs_requis": [
            {
                "id": "date_semis_culture",
                "label": "Date de semis",
                "type": "date",
                "placeholder": "15/04",
            }
        ],
        "periodes": [
            {"du": "01/07", "au": "31/08", "regime": ASC},
            {
                "du": "01/09",
                "au": "date_semis_culture-15jours",
                "regime": "interdiction",
            },
        ],
        "code_prescription": ["pc_tjrs"],
    }
    make_active_tree(_yaml(regle))
    html = client.get(URL).content.decode()
    data = json.loads(
        re.search(
            r'<script id="nitrates-calculatrice-data"[^>]*>(.*?)</script>', html, re.S
        ).group(1)
    )
    assert data["codes_prescription_sous_calendrier"] == ["pc_tjrs"]
    assert data["tous_plafonds"] is False
    assert TEXTE_TJRS in html
    assert 'id="drawer-conditions"' not in html

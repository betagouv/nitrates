"""Prescription limitee a une periode (#729) : affichage du simulateur.

Le lien commun « pour ces periodes » ne vaut que pour des conditions communes
a toutes les periodes sous condition. Une periode qui porte sa propre
prescription recoit son lien, sous sa puce, et le tiroir se range par groupe.
"""

import json
import re

import pytest

from envergo.nitrates.models_referentiels import CodePrescription
from envergo.nitrates.templatetags.nitrates_tags import (
    calculatrice_data_json,
    conditions_generales_a_du_contenu,
    drawer_conditions_a_du_contenu,
    groupes_conditions_periodes,
    pc_par_periode,
    periodes_par_section,
    regle_uniquement_plafonds,
)
from envergo.nitrates.tests import test_moulinette_view as vue
from envergo.nitrates.tests import test_pc_par_periode as moteur
from envergo.nitrates.yaml_tree.parcours import _faire_resultat

pytestmark = pytest.mark.django_db

nitrates_site = vue.nitrates_site
setup_geodata = vue.setup_geodata
_cache_referentiels_propre = moteur._cache_referentiels_propre
_regle_deux_asc = moteur._regle_deux_asc
_yaml = moteur._yaml
ASC = moteur.ASC


# ─── Affichage : tags ────────────────────────────────────────────────────────

REF_AFFICHAGE = {"pc1": {}, "pc_ete": {}, "pc_hiver": {}, "pc12": {"plafond": True}}


def _resultat(**champs):
    return _faire_resultat(_regle_deux_asc(**champs), [])


def _puces_asc(regle):
    for section in periodes_par_section(regle, REF_AFFICHAGE):
        if section["titre"] == "Période d’autorisation sous condition":
            return section["periodes"]
    return []


def test_chaque_puce_sous_condition_porte_sa_cle_et_ses_codes():
    puces = _puces_asc(_resultat())
    assert [(p["cle"], p["codes"]) for p in puces] == [
        ("asc-1", ["pc_ete"]),
        ("asc-2", ["pc_hiver"]),
    ]


def test_puces_sans_prescription_de_periode():
    puces = _puces_asc(_resultat(pc_ete=None, pc_hiver=None, code_prescription="pc1"))
    assert [(p["cle"], p["codes"]) for p in puces] == [("asc-1", []), ("asc-2", [])]


def test_lien_commun_seulement_pour_des_conditions_communes():
    seulement_periodes = _resultat()
    assert not conditions_generales_a_du_contenu(seulement_periodes, REF_AFFICHAGE)
    assert drawer_conditions_a_du_contenu(seulement_periodes, REF_AFFICHAGE)
    avec_commune = _resultat(code_prescription="pc1")
    assert conditions_generales_a_du_contenu(avec_commune, REF_AFFICHAGE)
    avec_note = _resultat(note="note_1")
    assert conditions_generales_a_du_contenu(avec_note, REF_AFFICHAGE)


def test_groupes_du_tiroir_par_prescription():
    groupes = groupes_conditions_periodes(_resultat(), REF_AFFICHAGE)
    assert [(g["code"], [p["cle"] for p in g["periodes"]]) for g in groupes] == [
        ("pc_ete", ["asc-1"]),
        ("pc_hiver", ["asc-2"]),
    ]
    assert groupes[0]["periodes"][0]["phrase"] == "du 1er juillet au 31 août"
    # Une meme prescription sur deux periodes : un groupe, deux periodes.
    groupes = groupes_conditions_periodes(
        _resultat(pc_ete="pc_x", pc_hiver="pc_x"), REF_AFFICHAGE
    )
    assert [(g["code"], [p["cle"] for p in g["periodes"]]) for g in groupes] == [
        ("pc_x", ["asc-1", "asc-2"])
    ]
    assert groupes_conditions_periodes(_resultat(pc_ete=None, pc_hiver=None)) == []


def test_groupes_d_un_calendrier_dynamique_sans_dates():
    """Les dates dependent de la saisie : le JS pose les badges."""
    regle = _regle_deux_asc()
    regle["type"] = "calculatrice"
    groupes = groupes_conditions_periodes(_faire_resultat(regle, []), REF_AFFICHAGE)
    assert groupes == [
        {"code": "pc_ete", "periodes": []},
        {"code": "pc_hiver", "periodes": []},
    ]


def test_feuille_plus_100_pourcent_plafond_avec_une_prescription_de_periode():
    """Regle dont la seule PC est un plafond : ses periodes sous condition
    passent en vert. Une prescription de periode est une vraie condition :
    les periodes restent sous condition, sinon son lien disparaitrait."""
    que_plafond = _resultat(pc_ete=None, pc_hiver=None, code_prescription="pc12")
    assert regle_uniquement_plafonds(que_plafond, REF_AFFICHAGE)
    assert calculatrice_data_json(que_plafond, REF_AFFICHAGE)["tous_plafonds"]
    avec_periode = _resultat(pc_hiver=None, code_prescription="pc12")
    assert not regle_uniquement_plafonds(avec_periode, REF_AFFICHAGE)
    assert not calculatrice_data_json(avec_periode, REF_AFFICHAGE)["tous_plafonds"]
    assert [p["cle"] for p in _puces_asc(avec_periode)] == ["asc-1", "asc-2"]


def test_panneau_de_debug():
    assert pc_par_periode(_resultat()) == [
        {"periode": "01/07 → 31/08", "codes": ["pc_ete"]},
        {"periode": "01/02 → 28/02", "codes": ["pc_hiver"]},
    ]
    assert pc_par_periode(_resultat(pc_ete=None, pc_hiver=None)) == []


# ─── Affichage : page de resultat ────────────────────────────────────────────

URL = "/simulateur/?lng=4.0345&lat=49.2583"


def _bloc(texte):
    return {"schema": 1, "blocs": [{"type": "paragraphe", "data": {"texte": texte}}]}


@pytest.fixture
def prescriptions(db):
    for ident, texte in (
        ("pc_ete", "Texte de la prescription estivale."),
        ("pc_hiver", "Texte de la prescription hivernale."),
        ("pc_commune", "Texte de la prescription commune."),
    ):
        CodePrescription.objects.create(identifiant=ident, blocs=_bloc(texte))


def _liens(html):
    """Liens vers le tiroir : (texte, cle de periode, codes)."""
    liens = []
    for m in re.finditer(r'<a href="#drawer-conditions"(.*?)>(.*?)</a>', html, re.S):
        attrs, corps = m.groups()
        cle = re.search(r'data-drawer-periode="([^"]*)"', attrs)
        codes = re.search(r'data-drawer-codes="([^"]*)"', attrs)
        texte = re.sub(r"<[^>]+>|⚠️", "", corps).strip()
        liens.append(
            (
                " ".join(texte.split()),
                cle.group(1) if cle else None,
                codes.group(1) if codes else None,
            )
        )
    return liens


LIEN_PERIODE = "Voir les conditions d'épandage spécifiques pour cette période"
LIEN_COMMUN = "Voir les conditions d'épandage spécifiques pour ces périodes"


def test_page_un_lien_sous_chaque_periode(
    client, nitrates_site, setup_geodata, make_active_tree, prescriptions
):
    make_active_tree(_yaml(_regle_deux_asc()))
    html = client.get(URL).content.decode()
    assert _liens(html) == [
        (LIEN_PERIODE, "asc-1", "pc_ete"),
        (LIEN_PERIODE, "asc-2", "pc_hiver"),
    ]
    # Tiroir : pas de groupe commun, un groupe par prescription avec le badge
    # de sa periode.
    assert 'data-drawer-groupe="general"' not in html
    assert re.search(
        r'data-drawer-pc="pc_ete".*?data-drawer-periode-badge="asc-1">'
        r"du 1er juillet au 31 août</p>.*?Texte de la prescription estivale",
        html,
        re.S,
    )
    assert re.search(
        r'data-drawer-pc="pc_hiver".*?data-drawer-periode-badge="asc-2">'
        r"du 1er février au 28 février</p>.*?Texte de la prescription hivernale",
        html,
        re.S,
    )
    # Le lien suit la puce de sa periode.
    assert html.index("du 1er juillet au 31 août") < html.index(
        'data-drawer-periode="asc-1"'
    )


def test_page_conditions_communes_et_de_periode(
    client, nitrates_site, setup_geodata, make_active_tree, prescriptions
):
    """Le lien commun reste en tete de la liste, une periode qui a sa propre
    prescription recoit en plus son lien."""
    make_active_tree(
        _yaml(_regle_deux_asc(pc_hiver=None, code_prescription="pc_commune"))
    )
    html = client.get(URL).content.decode()
    assert _liens(html) == [
        (LIEN_COMMUN, None, None),
        (LIEN_PERIODE, "asc-1", "pc_ete"),
    ]
    general = html.index('data-drawer-groupe="general"')
    periode = html.index('data-drawer-groupe="periode"')
    assert general < html.index("Texte de la prescription commune") < periode
    assert periode < html.index("Texte de la prescription estivale")
    # Le groupe commun porte les badges des deux periodes.
    assert html[general:periode].count("data-drawer-periode-badge=") == 2


def test_page_inchangee_sans_prescription_de_periode(
    client, nitrates_site, setup_geodata, make_active_tree, prescriptions
):
    make_active_tree(
        _yaml(
            _regle_deux_asc(pc_ete=None, pc_hiver=None, code_prescription="pc_commune")
        )
    )
    html = client.get(URL).content.decode()
    assert _liens(html) == [(LIEN_COMMUN, None, None)]
    assert 'data-drawer-groupe="periode"' not in html
    assert html.count('data-drawer-groupe="general"') == 1


def test_page_une_seule_periode_sous_condition(
    client, nitrates_site, setup_geodata, make_active_tree, prescriptions
):
    """Une seule periode : rien a distinguer, un seul lien qui ouvre tout."""
    regle = {
        "id": "r_une_asc",
        "type": ASC,
        "periodes": [{"du": "01/02", "au": "28/02", "code_prescription": "pc_hiver"}],
    }
    make_active_tree(_yaml(regle))
    html = client.get(URL).content.decode()
    assert _liens(html) == [(LIEN_PERIODE, None, None)]
    assert "Texte de la prescription hivernale" in html


def test_page_calendrier_dynamique(
    client, nitrates_site, setup_geodata, make_active_tree, prescriptions
):
    """Feuille a date saisie : les periodes partent au JS avec leurs codes,
    le tiroir attend les badges."""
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
            {
                "du": "01/07",
                "au": "31/08",
                "regime": ASC,
                "code_prescription": "pc_ete",
            },
            {"du": "01/09", "au": "31/01", "regime": "interdiction"},
            {
                "du": "01/02",
                "au": "date_semis_culture-15jours",
                "regime": ASC,
                "code_prescription": "pc_hiver",
            },
        ],
    }
    make_active_tree(_yaml(regle))
    html = client.get(URL).content.decode()
    data = json.loads(
        re.search(
            r'<script id="nitrates-calculatrice-data"[^>]*>(.*?)</script>', html, re.S
        ).group(1)
    )
    assert [p.get("codes_prescription") for p in data["periodes"]] == [
        ["pc_ete"],
        None,
        ["pc_hiver"],
    ]
    assert data["codes_prescription"] == []
    assert 'data-drawer-badges-pc="pc_ete"' in html
    assert 'data-drawer-badges-pc="pc_hiver"' in html

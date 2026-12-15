"""PAR et ZAR Normandie en revue : PC (specs/pc_normandie.json) et arbres
(specs/arbres_en_revue/region_28.yaml, zar_28.yaml)."""

import json
from pathlib import Path

import pytest
import yaml
from django.conf import settings
from django.core.management import call_command

from envergo.nitrates.models_referentiels import CodePrescription, LienReference
from envergo.nitrates.sources_pc import trouver_reference_legacy
from envergo.nitrates.yaml_admin.catalogue_refs import CATALOGUE_RESOLVERS
from envergo.nitrates.yaml_tree import ParcoursError, RenvoiArbre, parcours
from envergo.nitrates.yaml_tree.loader import invalider_cache_referentiels
from envergo.nitrates.yaml_tree.prescriptions import resoudre_codes_prescription
from envergo.nitrates.yaml_tree.validator import validate_arbre

pytestmark = pytest.mark.django_db

SPECS = Path(settings.NITRATES_SPECS_DIR)
SOURCE_PC = SPECS / "pc_normandie.json"
ARBRE_PAR = SPECS / "arbres_en_revue" / "region_28.yaml"
ARBRE_ZAR = SPECS / "arbres_en_revue" / "zar_28.yaml"


def _spec():
    return json.loads(SOURCE_PC.read_text(encoding="utf-8"))


def _identifiants():
    return {pc["identifiant"] for pc in _spec()["pc"]}


def _arbre(chemin):
    return yaml.safe_load(chemin.read_text(encoding="utf-8"))


@pytest.fixture
def pc_normandie():
    call_command("provisionner_pc_normandie")
    invalider_cache_referentiels()
    yield
    invalider_cache_referentiels()


# ─── Prescriptions ──────────────────────────────────────────────────────


def test_cree_les_pc_normandie_en_region_28(pc_normandie):
    pcs = CodePrescription.objects.filter(identifiant__in=_identifiants())
    assert pcs.count() == 4
    assert set(pcs.values_list("scope", "region_code").distinct()) == {("region", "28")}
    assert all(pc.blocs and pc.sources_reglementaires for pc in pcs)
    assert LienReference.objects.filter(
        identifiant="par-normandie-art3-annexes-reliquats"
    ).exists()


def test_seule_pc11_est_une_declinaison(pc_normandie):
    """Le dispositif de reliquats passe par des PC autonomes posées en patch,
    pas par des déclinaisons des PC nationales des notes 1 à 3 et 12."""
    variantes = {
        pc.identifiant: pc.variante_de.identifiant
        for pc in CodePrescription.objects.filter(
            identifiant__in=_identifiants(), variante_de__isnull=False
        )
    }
    assert variantes == {"pc11_normandie": "pc11"}


def test_reference_dans_le_champ_pas_dans_le_texte():
    """La référence réglementaire vit dans `sources_reglementaires`, jamais
    dans une section « Référence » du texte."""
    for pc in _spec()["pc"]:
        assert pc["sources_reglementaires"], pc["identifiant"]
        assert trouver_reference_legacy(pc["blocs"]) is None, pc["identifiant"]


def _codes_des_arbres():
    codes = set()

    def visiter(noeud):
        if isinstance(noeud, dict):
            code = noeud.get("code_prescription")
            if isinstance(code, str):
                codes.add(code)
            elif isinstance(code, list):
                codes.update(code)
            elif isinstance(code, dict):  # patch d'un renvoi : {ancien: nouveau}
                codes.update(code.values())
            codes.update(noeud.get("ajouter_code_prescription") or [])
            for valeur in noeud.values():
                visiter(valeur)
        elif isinstance(noeud, list):
            for valeur in noeud:
                visiter(valeur)

    for chemin in (ARBRE_PAR, ARBRE_ZAR):
        visiter(_arbre(chemin))
    return codes


def test_codes_poses_par_les_arbres():
    """Le fractionnement (mesure 3) est fourni mais posé par aucun arbre."""
    assert "pc_normandie_fractionnement" in _identifiants()
    assert _codes_des_arbres() == {
        "pc6",
        "pc11",
        "pc_normandie_reliquats_couvert",
        "pc_normandie_reliquats_luzerne",
    }


def test_idempotent_sans_ecraser_une_retouche(pc_normandie):
    CodePrescription.objects.filter(identifiant="pc11_normandie").update(
        mots_cles="retouche juriste"
    )
    call_command("provisionner_pc_normandie")
    assert (
        CodePrescription.objects.get(identifiant="pc11_normandie").mots_cles
        == "retouche juriste"
    )
    call_command("provisionner_pc_normandie", maj=True)
    assert (
        CodePrescription.objects.get(identifiant="pc11_normandie").mots_cles
        != "retouche juriste"
    )


def test_dry_run_ne_cree_rien():
    CodePrescription.objects.filter(identifiant__in=_identifiants()).delete()
    call_command("provisionner_pc_normandie", dry_run=True)
    assert not CodePrescription.objects.filter(identifiant__in=_identifiants()).exists()


def test_selection_des_pc_en_normandie(pc_normandie):
    """pc11 est déclinée en Normandie ; la PC des reliquats s'ajoute aux PC du
    PAN de la feuille sans les remplacer."""
    from envergo.nitrates.yaml_tree import load_referentiels

    referentiel = load_referentiels()["codes_prescription"]

    def affiches(codes, region):
        return resoudre_codes_prescription(codes, referentiel, region_code=region)

    assert affiches(["pc11"], "28") == ["pc11_normandie"]
    assert affiches(["pc11"], "44") != ["pc11_normandie"]
    assert affiches(["pc4", "pc13", "pc_normandie_reliquats_couvert"], "28") == [
        "pc4",
        "pc13",
        "pc_normandie_reliquats_couvert",
    ]


# ─── Arbres ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "chemin, scope", [(ARBRE_PAR, "region"), (ARBRE_ZAR, "zar")], ids=["par", "zar"]
)
def test_arbres_valides(pc_normandie, chemin, scope):
    validate_arbre(
        _arbre(chemin),
        scope=scope,
        references_sig_supportees={r.reference for r in CATALOGUE_RESOLVERS},
    )


def _contexte(**champs):
    return {"en_zone_vulnerable": True, **champs}


def _feuille(arbre, **champs):
    res = parcours(arbre, _contexte(**champs))
    return res.regle_id, [(p["du"], p["au"]) for p in res.periodes]


def test_par_selune_couesnon():
    arbre = _arbre(ARBRE_PAR)
    hiver = dict(
        occupation_sol="culture_principale",
        sous_culture="culture_hiver_hors_colza",
        zone_selune_couesnon_normandie=True,
    )
    assert _feuille(arbre, type_fertilisant="type_II", **hiver) == (
        "r_hiver_selune_couesnon_type_II",
        [("01/07", "31/01")],
    )
    assert _feuille(arbre, type_fertilisant="type_III", **hiver) == (
        "r_hiver_selune_couesnon_type_III",
        [("01/07", "31/01")],
    )
    colza = dict(hiver, sous_culture="colza")
    assert _feuille(arbre, type_fertilisant="type_II", **colza) == (
        "r_colza_selune_couesnon_type_II",
        [("15/10", "15/02")],
    )
    res = parcours(arbre, _contexte(type_fertilisant="type_III", **colza))
    assert res.regle_id == "r_colza_selune_couesnon_type_III"
    assert [(p["du"], p["au"], p["regime"]) for p in res.periodes] == [
        ("01/09", "15/10", "autorisation_sous_condition"),
        ("15/10", "15/02", "interdiction"),
    ]
    assert list(res.codes_prescription) == ["pc11"]


@pytest.mark.parametrize(
    "champs",
    [
        # Hors sous-zonage : le PAN s'applique.
        dict(
            sous_culture="culture_hiver_hors_colza",
            zone_selune_couesnon_normandie=False,
            type_fertilisant="type_II",
        ),
        # Type non visé par l'arrêté.
        dict(
            sous_culture="colza",
            zone_selune_couesnon_normandie=True,
            type_fertilisant="type_I",
        ),
        # Culture non visée.
        dict(sous_culture="culture_printemps", type_fertilisant="type_II"),
    ],
)
def test_par_cas_non_vises_retombent_sur_le_pan(champs):
    with pytest.raises(ParcoursError):
        parcours(
            _arbre(ARBRE_PAR), _contexte(occupation_sol="culture_principale", **champs)
        )


@pytest.mark.parametrize(
    "occupation_sol, sous_culture, cible, pc",
    [
        (
            "couvert_intercultures",
            "cie_avant_3112",
            "q_cie_avant_3112_fertilisant",
            "pc_normandie_reliquats_couvert",
        ),
        (
            "couvert_intercultures",
            "cie_apres_0101",
            "q_cie_apres_0101",
            "pc_normandie_reliquats_couvert",
        ),
        (
            "couvert_intercultures",
            "cine_avant_3112",
            "q_cine_avant_3112_fertilisant",
            "pc_normandie_reliquats_couvert",
        ),
        (
            "couvert_intercultures",
            "cine_apres_0101",
            "q_cine_apres_0101_fertilisant",
            "pc_normandie_reliquats_couvert",
        ),
        (
            "culture_principale",
            "luzerne",
            "q_luzerne_fertilisant",
            "pc_normandie_reliquats_luzerne",
        ),
    ],
)
def test_par_reliquats_renvoi_au_pan_avec_ajout_de_pc(
    occupation_sol, sous_culture, cible, pc
):
    """Art. 3-I 3° et 4° : périodes et PC du PAN inchangées, la PC régionale
    du dispositif de reliquats est ajoutée sur toutes les feuilles."""
    res = parcours(
        _arbre(ARBRE_PAR),
        _contexte(occupation_sol=occupation_sol, sous_culture=sous_culture),
    )
    assert isinstance(res, RenvoiArbre)
    assert (res.scope_cible, res.noeud_cible) == ("national", cible)
    assert res.patch == {"ajouter_code_prescription": [pc]}


def test_par_couverts_courts_non_vises():
    with pytest.raises(ParcoursError):
        parcours(
            _arbre(ARBRE_PAR),
            _contexte(
                occupation_sol="couvert_intercultures", sous_culture="cie_courte"
            ),
        )


def test_zar_territoire_est():
    arbre = _arbre(ARBRE_ZAR)
    est = dict(occupation_sol="culture_principale", zone_territoire_normandie="est")
    hiver = dict(
        est,
        sous_culture="culture_hiver_hors_colza",
        sous_culture_form="culture_principale_hiver_autre_que_colza",
    )
    assert _feuille(arbre, type_fertilisant="type_II", **hiver) == (
        "r_zar_est_hiver_type_II",
        [("01/10", "15/02")],
    )
    assert _feuille(arbre, type_fertilisant="type_III", **hiver) == (
        "r_zar_est_hiver_type_III",
        [("01/09", "15/02")],
    )
    printemps = dict(est, sous_culture="culture_printemps", sous_culture_form="mais")
    assert _feuille(
        arbre, type_fertilisant="type_II", fertirrigation=False, **printemps
    ) == ("r_zar_est_printemps_II_sans_fertirrig", [("01/07", "15/02")])
    res = parcours(
        arbre, _contexte(type_fertilisant="type_II", fertirrigation=True, **printemps)
    )
    assert res.regle_id == "r_zar_est_printemps_II_fertirrig"
    assert list(res.codes_prescription) == ["pc6"]
    autres = dict(
        est,
        sous_culture="autres_cultures",
        sous_culture_form="cultures_perennes_vergers",
    )
    for type_fertilisant in ("type_II", "type_III"):
        _, periodes = _feuille(arbre, type_fertilisant=type_fertilisant, **autres)
        assert periodes == [("15/12", "15/02")]


@pytest.mark.parametrize(
    "champs",
    [
        # Colza, prairies, luzerne : exclus par l'arrêté.
        dict(sous_culture="colza", type_fertilisant="type_II"),
        dict(sous_culture="prairie_plus_6_mois", type_fertilisant="type_III"),
        dict(sous_culture="luzerne", type_fertilisant="type_II"),
        # Type III sur culture de printemps : déjà interdit jusqu'au 15 février.
        dict(
            sous_culture="culture_printemps",
            sous_culture_form="mais",
            type_fertilisant="type_III",
        ),
        # Types non visés.
        dict(
            sous_culture="culture_hiver_hors_colza",
            sous_culture_form="culture_principale_hiver_autre_que_colza",
            type_fertilisant="type_I",
        ),
    ],
)
def test_zar_est_cas_non_vises_retombent_sur_le_par_ou_le_pan(champs):
    with pytest.raises(ParcoursError):
        parcours(
            _arbre(ARBRE_ZAR),
            _contexte(
                occupation_sol="culture_principale",
                zone_territoire_normandie="est",
                **champs,
            ),
        )


@pytest.mark.parametrize(
    "sous_culture, sous_culture_form",
    [
        ("culture_hiver_hors_colza", "prairie_moins_6_mois_automne"),
        ("culture_printemps", "prairie_moins_6_mois_printemps"),
    ],
)
def test_zar_est_prairies_de_moins_de_six_mois_exclues(sous_culture, sous_culture_form):
    """« Cultures principales (hors prairies) » : la jeune prairie reste au PAN
    (feuille vide : l'arbre ZAR ne rend pas de règle, la cascade continue)."""
    with pytest.raises(ParcoursError, match="feuille_vide"):
        parcours(
            _arbre(ARBRE_ZAR),
            _contexte(
                occupation_sol="culture_principale",
                zone_territoire_normandie="est",
                sous_culture=sous_culture,
                sous_culture_form=sous_culture_form,
                type_fertilisant="type_II",
            ),
        )


def test_zar_territoire_ouest_type_ii_interdit_sur_cine():
    arbre = _arbre(ARBRE_ZAR)
    for sous_culture in ("cine_avant_3112", "cine_apres_0101", "cine_courte"):
        res = parcours(
            arbre,
            _contexte(
                occupation_sol="couvert_intercultures",
                sous_culture=sous_culture,
                zone_territoire_normandie="ouest",
                type_fertilisant="type_II",
            ),
        )
        assert res.regle_id == f"r_zar_ouest_{sous_culture}_type_II"
        assert res.type == "interdiction"
        assert [(p["du"], p["au"]) for p in res.periodes] == [("01/07", "30/06")]


@pytest.mark.parametrize(
    "champs",
    [
        # Territoire Est : la mesure est propre au territoire Ouest.
        dict(
            sous_culture="cine_apres_0101",
            zone_territoire_normandie="est",
            type_fertilisant="type_II",
        ),
        # Autres types : le PAN s'applique.
        dict(
            sous_culture="cine_apres_0101",
            zone_territoire_normandie="ouest",
            type_fertilisant="type_Ib",
        ),
        # Couverts exportés : non visés.
        dict(
            sous_culture="cie_apres_0101",
            zone_territoire_normandie="ouest",
            type_fertilisant="type_II",
        ),
        # Territoire Ouest : pas d'allongement sur culture principale.
    ],
)
def test_zar_ouest_cas_non_vises(champs):
    with pytest.raises(ParcoursError):
        parcours(
            _arbre(ARBRE_ZAR),
            _contexte(occupation_sol="couvert_intercultures", **champs),
        )


def test_retire_les_pc_d_une_version_precedente():
    ancienne = CodePrescription.objects.create(
        identifiant="pc_12_cie_normandie", scope="region", region_code="28"
    )
    fusion = CodePrescription.objects.create(
        identifiant="pc1_pc12_cie_normandie", scope="region", region_code="28"
    )
    fusion.composants_fusion.set([ancienne])
    call_command("provisionner_pc_normandie")
    assert not CodePrescription.objects.filter(
        identifiant__in=["pc_12_cie_normandie", "pc1_pc12_cie_normandie"]
    ).exists()
    call_command("provisionner_pc_normandie")  # idempotent

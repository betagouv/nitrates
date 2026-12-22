"""Retrait de PC par patch de renvoi (#756) croise avec les PC fusion et la
cascade ZAR > PAR > PAN.

Rappel de la mecanique : une regle porte des codes de BASE (pc1, pc12). Les
patchs des renvois traverses modifient cette liste, le plus proche de la
feuille d'abord. C'est seulement ensuite que le resolveur choisit ce qui
s'affiche : la PC fusion si tous ses composants sont encore la (pc1 + pc12 ->
pc1_pc12), puis la declinaison regionale ou ZAR. Retirer pc12 d'une regle
[pc1, pc12] doit donc laisser pc1 seule, sans trace de la fusion.

Trois etages :
  1. patch puis resolveur, sur un referentiel synthetique (table de cas) ;
  2. le parcours d'un arbre : renvois internes, sous-arbre repris, renvois
     imbriques, PC posees sur une periode ;
  3. l'evaluateur reel avec des arbres en base : PAR -> PAN, ZAR -> PAR -> PAN,
     declinaisons geographiques.
"""

import pytest
from django.contrib.gis.geos import MultiPolygon, Polygon

from envergo.geodata.models import MAP_TYPES, Department, Map, Zone
from envergo.moulinette.models import Criterion, Regulation
from envergo.nitrates.models import CodePrescription, DecisionTree, MoulinetteNitrates
from envergo.nitrates.yaml_tree import (
    resoudre_codes_periodes,
    resoudre_codes_prescription,
)
from envergo.nitrates.yaml_tree.loader import invalider_cache_referentiels
from envergo.nitrates.yaml_tree.parcours import (
    Resultat,
    appliquer_patch,
    codes_prescription_periode,
    parcours,
)

# ─── 1. Patch puis resolveur (referentiel synthetique) ──────────────────────

REF = {
    "pc1": {},
    "pc4": {},
    "pc12": {"plafond": True},
    "pc13": {"plafond": True},
    "pc14": {"plafond": True},
    "pc1_pc12": {"composants_fusion": ["pc1", "pc12"]},
    "pc1_pc13": {"composants_fusion": ["pc1", "pc13"]},
    "pc4_pc12": {"composants_fusion": ["pc12", "pc4"]},
    "pc1_pc4_pc12": {"composants_fusion": ["pc1", "pc12", "pc4"]},
    "pc1_ge": {"scope": "region", "region_code": "44", "variante_de": "pc1"},
    "pc1_pc12_ge": {"scope": "region", "region_code": "44", "variante_de": "pc1_pc12"},
    "pc12_zar_ge": {"scope": "zar", "region_code": "44", "variante_de": "pc12"},
    "pc1_pc12_zar_ge": {
        "scope": "zar",
        "region_code": "44",
        "variante_de": "pc1_pc12",
    },
}

RETIRER = "retirer_code_prescription"
AJOUTER = "ajouter_code_prescription"
REMPLACER = "code_prescription"


def _affiches(codes, *patches, region_code=None, en_zar=False):
    """Ce que le simulateur affiche pour une regle portant `codes`, atteinte a
    travers des renvois dont les patchs sont donnes du plus proche de la
    feuille au plus eloigne."""
    res = Resultat(regle_id="r", type="interdiction", codes_prescription=list(codes))
    for patch in patches:
        appliquer_patch(res, patch)
    return resoudre_codes_prescription(
        res.codes_prescription, REF, region_code=region_code, en_zar=en_zar
    )


@pytest.mark.parametrize(
    "codes, patch, attendu",
    [
        # Une seule PC sur la regle.
        (["pc1"], {RETIRER: ["pc1"]}, []),
        (["pc1"], {RETIRER: ["pc12"]}, ["pc1"]),
        ([], {RETIRER: ["pc12"]}, []),
        # Deux PC sans fusion entre elles.
        (["pc4", "pc13"], {RETIRER: ["pc13"]}, ["pc4"]),
        (["pc4", "pc13"], {RETIRER: ["pc4"]}, ["pc13"]),
        (["pc4", "pc13"], {RETIRER: ["pc4", "pc13"]}, []),
        # Deux PC qui fusionnent : le cas de la carte.
        (["pc1", "pc12"], {}, ["pc1_pc12"]),
        (["pc1", "pc12"], {RETIRER: ["pc12"]}, ["pc1"]),
        (["pc1", "pc12"], {RETIRER: ["pc1"]}, ["pc12"]),
        (["pc1", "pc12"], {RETIRER: ["pc1", "pc12"]}, []),
        # Retirer une PC que la regle ne porte pas ne defait pas la fusion.
        (["pc1", "pc12"], {RETIRER: ["pc13"]}, ["pc1_pc12"]),
        # L'ordre d'ecriture dans la regle ne compte pas.
        (["pc12", "pc1"], {RETIRER: ["pc12"]}, ["pc1"]),
        # Trois PC, fusion a trois : il reste la fusion a deux si elle existe.
        (["pc1", "pc4", "pc12"], {}, ["pc1_pc4_pc12"]),
        (["pc1", "pc4", "pc12"], {RETIRER: ["pc4"]}, ["pc1_pc12"]),
        (["pc1", "pc4", "pc12"], {RETIRER: ["pc1"]}, ["pc4_pc12"]),
        (["pc1", "pc4", "pc12"], {RETIRER: ["pc12"]}, ["pc1", "pc4"]),
        (["pc1", "pc4", "pc12"], {RETIRER: ["pc4", "pc12"]}, ["pc1"]),
        # Une PC hors fusion a cote d'une fusion.
        (["pc1", "pc12", "pc14"], {RETIRER: ["pc14"]}, ["pc1_pc12"]),
        (["pc1", "pc12", "pc14"], {RETIRER: ["pc12"]}, ["pc1", "pc14"]),
        # Retrait et remplacement dans le meme patch : nouvelle fusion.
        (["pc1", "pc12"], {REMPLACER: {"pc12": "pc13"}}, ["pc1_pc13"]),
        (
            ["pc1", "pc4", "pc12"],
            {RETIRER: ["pc4"], REMPLACER: {"pc12": "pc13"}},
            ["pc1_pc13"],
        ),
        # Retrait et ajout dans le meme patch.
        (["pc1", "pc12"], {RETIRER: ["pc12"], AJOUTER: ["pc13"]}, ["pc1_pc13"]),
        (["pc4", "pc13"], {RETIRER: ["pc13"], AJOUTER: ["pc12"]}, ["pc4_pc12"]),
        # Un ajout seul peut creer une fusion, un retrait la defaire.
        (["pc1"], {AJOUTER: ["pc12"]}, ["pc1_pc12"]),
    ],
)
def test_retrait_puis_fusion(codes, patch, attendu):
    assert _affiches(codes, patch) == attendu


@pytest.mark.parametrize(
    "patch, region_code, en_zar, attendu",
    [
        # Sans patch : la fusion, declinee selon la parcelle.
        ({}, None, False, ["pc1_pc12"]),
        ({}, "44", False, ["pc1_pc12_ge"]),
        ({}, "44", True, ["pc1_pc12_zar_ge"]),
        ({}, "53", False, ["pc1_pc12"]),
        # pc12 retiree : pc1 seule, declinee si elle a une declinaison.
        ({RETIRER: ["pc12"]}, None, False, ["pc1"]),
        ({RETIRER: ["pc12"]}, "44", False, ["pc1_ge"]),
        ({RETIRER: ["pc12"]}, "44", True, ["pc1_ge"]),
        ({RETIRER: ["pc12"]}, "53", False, ["pc1"]),
        # pc1 retiree : le plafond seul, decline en ZAR seulement.
        ({RETIRER: ["pc1"]}, "44", False, ["pc12"]),
        ({RETIRER: ["pc1"]}, "44", True, ["pc12_zar_ge"]),
    ],
)
def test_retrait_puis_declinaison_geographique(patch, region_code, en_zar, attendu):
    """Le retrait vise la PC de base : la declinaison affichee suit."""
    assert (
        _affiches(["pc1", "pc12"], patch, region_code=region_code, en_zar=en_zar)
        == attendu
    )


def test_renvois_imbriques_le_plus_proche_de_la_feuille_d_abord():
    # Le renvoi interne retire pc12, le renvoi externe la remet : fusion.
    assert _affiches(["pc1", "pc12"], {RETIRER: ["pc12"]}, {AJOUTER: ["pc12"]}) == [
        "pc1_pc12"
    ]
    # L'inverse : le renvoi interne ajoute pc12, le renvoi externe la retire.
    assert _affiches(["pc1"], {AJOUTER: ["pc12"]}, {RETIRER: ["pc12"]}) == ["pc1"]
    # Le renvoi interne remplace pc12 par pc13, l'externe retire pc13.
    assert _affiches(
        ["pc1", "pc12"], {REMPLACER: {"pc12": "pc13"}}, {RETIRER: ["pc13"]}
    ) == ["pc1"]
    # L'externe retire pc12, deja remplacee par l'interne : sans effet.
    assert _affiches(
        ["pc1", "pc12"], {REMPLACER: {"pc12": "pc13"}}, {RETIRER: ["pc12"]}
    ) == ["pc1_pc13"]
    # Deux retraits successifs vident la regle.
    assert _affiches(["pc1", "pc12"], {RETIRER: ["pc12"]}, {RETIRER: ["pc1"]}) == []


def test_retrait_sur_une_periode_la_fusion_se_fait_par_periode():
    """#729 : les PC d'une periode fusionnent entre elles, pas avec celles de
    la regle. Le retrait vise les deux niveaux."""
    periodes = [
        {"du": "01/07", "au": "31/08", "codes_prescription": ["pc1", "pc12"]},
        {"du": "01/09", "au": "31/01", "codes_prescription": ["pc1"]},
        {"du": "01/02", "au": "28/02"},
    ]

    def par_periode(patch, codes_regle=()):
        res = Resultat(
            regle_id="r",
            type="interdiction",
            codes_prescription=list(codes_regle),
            periodes=[dict(p) for p in periodes],
        )
        appliquer_patch(res, patch)
        feuille = resoudre_codes_prescription(res.codes_prescription, REF)
        resolues = resoudre_codes_periodes(res.periodes, feuille, REF)
        return feuille, [codes_prescription_periode(p) for p in resolues]

    assert par_periode({}) == ([], [["pc1_pc12"], ["pc1"], []])
    assert par_periode({RETIRER: ["pc12"]}) == ([], [["pc1"], ["pc1"], []])
    assert par_periode({RETIRER: ["pc1"]}) == ([], [["pc12"], [], []])
    # pc12 sur la regle et pc1 sur une periode ne fusionnent pas ; retirer
    # pc12 la retire de la regle ET de la periode.
    assert par_periode({}, ["pc12"]) == (["pc12"], [["pc1_pc12"], ["pc1"], []])
    assert par_periode({RETIRER: ["pc12"]}, ["pc12"]) == ([], [["pc1"], ["pc1"], []])


# ─── 2. Parcours d'un arbre ─────────────────────────────────────────────────


def _regle(rid, codes, **extra):
    return {"id": rid, "type": "interdiction", "code_prescription": codes, **extra}


def _question(nid, champ, branches, niveau="complement"):
    return {
        "type_noeud": "formulaire",
        "niveau": niveau,
        "id": nid,
        "champ": champ,
        "texte": f"{champ} ?",
        "branches": branches,
    }


def _renvoi(valeur, cible, patch=None):
    branche = {"valeur": valeur, "renvoi_vers": cible}
    if patch:
        branche["patch"] = patch
    return branche


SOUS_ARBRE = _question(
    "q_detail",
    "detail",
    [
        {"valeur": "fusion", "regle": _regle("r_fusion", ["pc1", "pc12"])},
        {"valeur": "seule", "regle": _regle("r_seule", ["pc1"])},
        {"valeur": "plafond", "regle": _regle("r_plafond", ["pc12"])},
        {"valeur": "sans", "regle": _regle("r_sans", [])},
        {"valeur": "trois", "regle": _regle("r_trois", ["pc1", "pc4", "pc12"])},
    ],
)

ARBRE = {
    "arbre": {
        "noeud": _question(
            "q_cas",
            "cas",
            [
                {"valeur": "direct", "noeud": SOUS_ARBRE},
                # Renvoi vers une regle precise, pc12 retiree.
                _renvoi("regle_sans_pc12", "r_fusion", {RETIRER: ["pc12"]}),
                # Renvoi vers tout le sous-arbre, pc12 retiree partout.
                _renvoi("sous_arbre_sans_pc12", "q_detail", {RETIRER: ["pc12"]}),
                # Renvoi vers un renvoi : retraits cumules.
                _renvoi("sans_pc12_ni_pc4", "q_relais", {RETIRER: ["pc4"]}),
                # Le relais retire pc12, ce renvoi la remet.
                _renvoi("pc12_remise", "q_relais", {AJOUTER: ["pc12"]}),
                {
                    "valeur": "relais",
                    "noeud": _question(
                        "q_relais",
                        "relais",
                        [_renvoi("oui", "q_detail", {RETIRER: ["pc12"]})],
                    ),
                },
            ],
            niveau="culture",
        )
    }
}


def _affiches_arbre(**contexte):
    res = parcours(ARBRE, contexte)
    assert isinstance(res, Resultat), res
    return res.regle_id, resoudre_codes_prescription(res.codes_prescription, REF)


@pytest.mark.parametrize(
    "contexte, attendu",
    [
        # Temoins : sans renvoi, la fusion s'affiche.
        ({"cas": "direct", "detail": "fusion"}, ("r_fusion", ["pc1_pc12"])),
        ({"cas": "direct", "detail": "trois"}, ("r_trois", ["pc1_pc4_pc12"])),
        # Renvoi vers la regle.
        ({"cas": "regle_sans_pc12"}, ("r_fusion", ["pc1"])),
        # Renvoi vers le sous-arbre : chaque feuille atteinte perd pc12.
        ({"cas": "sous_arbre_sans_pc12", "detail": "fusion"}, ("r_fusion", ["pc1"])),
        ({"cas": "sous_arbre_sans_pc12", "detail": "seule"}, ("r_seule", ["pc1"])),
        ({"cas": "sous_arbre_sans_pc12", "detail": "plafond"}, ("r_plafond", [])),
        ({"cas": "sous_arbre_sans_pc12", "detail": "sans"}, ("r_sans", [])),
        (
            {"cas": "sous_arbre_sans_pc12", "detail": "trois"},
            ("r_trois", ["pc1", "pc4"]),
        ),
        # Renvois imbriques : pc12 retiree par le relais, pc4 par le renvoi.
        (
            {"cas": "sans_pc12_ni_pc4", "relais": "oui", "detail": "trois"},
            ("r_trois", ["pc1"]),
        ),
        (
            {"cas": "sans_pc12_ni_pc4", "relais": "oui", "detail": "fusion"},
            ("r_fusion", ["pc1"]),
        ),
        # Le relais retire pc12, le renvoi externe la remet : fusion revenue.
        (
            {"cas": "pc12_remise", "relais": "oui", "detail": "fusion"},
            ("r_fusion", ["pc1_pc12"]),
        ),
        (
            {"cas": "pc12_remise", "relais": "oui", "detail": "seule"},
            ("r_seule", ["pc1_pc12"]),
        ),
    ],
)
def test_parcours_renvois_internes_et_fusion(contexte, attendu):
    assert _affiches_arbre(**contexte) == attendu


def test_parcours_le_retrait_ne_modifie_pas_l_arbre():
    """La regle est partagee par tous les chemins : apres un parcours qui la
    patche, le chemin direct la retrouve intacte."""
    assert _affiches_arbre(cas="regle_sans_pc12") == ("r_fusion", ["pc1"])
    assert _affiches_arbre(cas="direct", detail="fusion") == ("r_fusion", ["pc1_pc12"])
    regle = SOUS_ARBRE["branches"][0]["regle"]
    assert regle["code_prescription"] == ["pc1", "pc12"]


# ─── 3. Evaluateur reel : cascade ZAR > PAR > PAN en base ───────────────────

LNG_REIMS, LAT_REIMS = 4.0345, 49.2583  # Marne, region 44 (Grand Est)
BBOX_MARNE = (3.5, 48.7, 5.0, 49.7)


@pytest.fixture(autouse=True)
def _cache_referentiels_propre():
    invalider_cache_referentiels()
    yield
    invalider_cache_referentiels()


def _racine(branches_cas, suffixe):
    """ZV -> occupation_sol=prairie -> question « cas » (libre)."""
    return {
        "arbre": {
            "noeud": {
                "type_noeud": "catalogue",
                "id": "n_zvn",
                "champ": "en_zone_vulnerable",
                "source": "sig",
                "reference": "zone_vulnerable_nitrates",
                "branches": [
                    {
                        "valeur": True,
                        "noeud": _question(
                            f"q_occ_{suffixe}",
                            "occupation_sol",
                            [
                                {
                                    "valeur": "prairie",
                                    # Niveau principal (pas « complement ») :
                                    # une valeur absente de l'arbre est un
                                    # no-match, la cascade passe au suivant.
                                    "noeud": _question(
                                        f"q_cas_{suffixe}",
                                        "cas",
                                        branches_cas,
                                        niveau="sous_culture",
                                    ),
                                }
                            ],
                            niveau="culture",
                        ),
                    }
                ],
            }
        }
    }


def _pc(identifiant, composants=(), **champs):
    pc = CodePrescription.objects.create(identifiant=identifiant, **champs)
    if composants:
        pc.composants_fusion.set(
            CodePrescription.objects.filter(identifiant__in=composants)
        )
    return pc


def _declinaison(identifiant, base, scope="region"):
    return CodePrescription.objects.create(
        identifiant=identifiant,
        scope=scope,
        region_code="44",
        variante_de=CodePrescription.objects.get(identifiant=base),
    )


@pytest.fixture
def cascade(db):
    """Geo de Reims, PC de test (pc91 a pc94, hors seed) et leurs fusions,
    et un PAN actif. PAR et ZAR sont poses par chaque test."""
    DecisionTree.objects.all().delete()
    Department.objects.create(
        department="51", geometry=MultiPolygon(Polygon.from_bbox(BBOX_MARNE))
    )
    zv, _ = Map.objects.get_or_create(
        map_type=MAP_TYPES.zv_nitrates, defaults={"name": "ZV", "description": "t"}
    )
    Zone.objects.create(
        map=zv,
        geometry=MultiPolygon(Polygon.from_bbox(BBOX_MARNE)),
        attributes={"CdEuBassin": "FRB1"},
    )
    reg, _ = Regulation.objects.get_or_create(
        regulation="directive_nitrates",
        defaults={
            "evaluator": (
                "envergo.nitrates.regulations.directive_nitrates."
                "DirectiveNitratesEvaluator"
            )
        },
    )
    Criterion.objects.get_or_create(
        regulation=reg,
        evaluator="envergo.nitrates.regulations.arbre_decision.ArbreDecisionEvaluator",
        defaults={"backend_title": "a", "title": "b", "activation_map": zv},
    )
    _pc("pc91")
    _pc("pc92", plafond=True)
    _pc("pc93")
    _pc("pc94")
    _pc("pc91_pc92", ["pc91", "pc92"])
    _pc("pc91_pc93", ["pc91", "pc93"])
    _pc("pc91_pc92_pc94", ["pc91", "pc92", "pc94"])
    DecisionTree.objects.create(
        name="pan",
        status=DecisionTree.STATUS_ACTIVE,
        weight=1,
        contenu=_racine(
            [
                {"valeur": "seule", "regle": _regle("r_seule", ["pc91"])},
                {"valeur": "fusion", "regle": _regle("r_fusion", ["pc91", "pc92"])},
                {
                    "valeur": "trois",
                    "regle": _regle("r_trois", ["pc91", "pc92", "pc94"]),
                },
                {"valeur": "sans", "regle": _regle("r_sans", [])},
                {
                    "valeur": "periode",
                    "regle": _regle(
                        "r_periode",
                        ["pc92"],
                        periodes=[
                            {
                                "du": "01/07",
                                "au": "31/08",
                                "regime": "autorisation_sous_condition",
                                "code_prescription": ["pc91", "pc93"],
                            },
                            {"du": "01/09", "au": "31/01", "regime": "interdiction"},
                        ],
                    ),
                },
                # Renvoi interne au PAN qui retire deja pc92.
                _renvoi("pan_sans_pc92", "r_fusion", {RETIRER: ["pc92"]}),
            ],
            "pan",
        ),
    )


def _poser_par(branches_cas):
    return DecisionTree.objects.create(
        name="par",
        status=DecisionTree.STATUS_ACTIVE,
        scope=DecisionTree.SCOPE_REGION,
        region_code="44",
        weight=10,
        contenu=_racine(branches_cas, "par"),
    )


def _poser_zar(branches_cas):
    zar_map = Map.objects.create(
        name="zar_test", map_type=MAP_TYPES.zone_action_renforcee, description="t"
    )
    Zone.objects.create(
        map=zar_map, geometry=MultiPolygon(Polygon.from_bbox(BBOX_MARNE))
    )
    return DecisionTree.objects.create(
        name="zar",
        status=DecisionTree.STATUS_ACTIVE,
        scope=DecisionTree.SCOPE_ZAR,
        region_code="44",
        activation_map=zar_map,
        weight=20,
        contenu=_racine(branches_cas, "zar"),
    )


def _vers(scope, valeur, cible=None, patch=None):
    """Branche de renvoi vers l'arbre `scope` : `cible` = noeud ou regle
    d'atterrissage (None = re-parcours depuis la racine)."""
    branche = {"valeur": valeur, "renvoi_arbre": scope}
    if cible:
        branche["noeud_cible"] = cible
    if patch:
        branche["patch"] = patch
    return branche


def _evaluer(cas):
    donnees = {
        "lng": LNG_REIMS,
        "lat": LAT_REIMS,
        "occupation_sol": "prairie",
        "cas": cas,
    }
    m = MoulinetteNitrates(form_kwargs={"data": donnees})
    reg = list(m.regulations)[0]
    ev = list(reg.criteria.all())[0]._evaluator
    assert ev.regle is not None, getattr(ev, "_parcours_error", "pas de regle")
    return ev


def _resultat(cas):
    ev = _evaluer(cas)
    return ev.regle.regle_id, list(ev.regle.codes_prescription)


def test_pan_seul_temoins(cascade):
    """Sans renvoi ni patch : la fusion s'affiche quand tous ses composants
    sont sur la regle."""
    assert _resultat("seule") == ("r_seule", ["pc91"])
    assert _resultat("fusion") == ("r_fusion", ["pc91_pc92"])
    assert _resultat("trois") == ("r_trois", ["pc91_pc92_pc94"])
    assert _resultat("sans") == ("r_sans", [])


def test_pan_renvoi_interne_qui_retire_un_composant(cascade):
    ev = _evaluer("pan_sans_pc92")
    assert ev.regle.regle_id == "r_fusion"
    assert list(ev.regle.codes_prescription) == ["pc91"]
    # Ce que portait la feuille apres patch, avant fusion et declinaison.
    assert ev.pc_resolution["feuille"] == ["pc91"]


@pytest.mark.parametrize(
    "cible, patch, attendu",
    [
        # Regle a une seule PC.
        ("r_seule", {RETIRER: ["pc91"]}, []),
        ("r_seule", {RETIRER: ["pc92"]}, ["pc91"]),
        # Regle a deux PC qui fusionnent.
        ("r_fusion", None, ["pc91_pc92"]),
        ("r_fusion", {RETIRER: ["pc92"]}, ["pc91"]),
        ("r_fusion", {RETIRER: ["pc91"]}, ["pc92"]),
        ("r_fusion", {RETIRER: ["pc91", "pc92"]}, []),
        ("r_fusion", {RETIRER: ["pc94"]}, ["pc91_pc92"]),
        ("r_fusion", {RETIRER: ["pc92"], AJOUTER: ["pc93"]}, ["pc91_pc93"]),
        ("r_fusion", {REMPLACER: {"pc92": "pc93"}}, ["pc91_pc93"]),
        # Regle a trois PC, fusion a trois.
        ("r_trois", None, ["pc91_pc92_pc94"]),
        ("r_trois", {RETIRER: ["pc94"]}, ["pc91_pc92"]),
        ("r_trois", {RETIRER: ["pc92"]}, ["pc91", "pc94"]),
        ("r_trois", {RETIRER: ["pc92", "pc94"]}, ["pc91"]),
        # Regle sans PC.
        ("r_sans", {RETIRER: ["pc92"]}, []),
    ],
)
def test_par_renvoie_a_une_regle_du_pan(cascade, cible, patch, attendu):
    """Le cas de la carte : le PAR reprend une regle du PAN sans la recoder
    et lui retire des PC."""
    _poser_par([_vers("national", "x", cible, patch)])
    assert _resultat("x") == (cible, attendu)


def test_par_renvoie_a_un_noeud_du_pan_le_retrait_suit_la_feuille_atteinte(cascade):
    """Renvoi vers la question du PAN : un seul patch pour toutes les feuilles
    en dessous, chacune ne perd que ce qu'elle porte."""
    patch = {RETIRER: ["pc92"]}
    _poser_par(
        [
            _vers("national", valeur, "q_cas_pan", patch)
            for valeur in ("seule", "fusion", "trois", "sans", "pan_sans_pc92")
        ]
    )
    assert _resultat("seule") == ("r_seule", ["pc91"])
    assert _resultat("fusion") == ("r_fusion", ["pc91"])
    assert _resultat("trois") == ("r_trois", ["pc91", "pc94"])
    assert _resultat("sans") == ("r_sans", [])
    # Le PAN retire deja pc92 sur ce chemin : le second retrait est sans effet.
    assert _resultat("pan_sans_pc92") == ("r_fusion", ["pc91"])


def test_par_renvoie_a_la_racine_du_pan(cascade):
    """Sans noeud cible, le PAN est re-parcouru depuis sa racine avec les
    memes reponses : le patch s'applique a la feuille trouvee."""
    _poser_par([_vers("national", "fusion", None, {RETIRER: ["pc92"]})])
    assert _resultat("fusion") == ("r_fusion", ["pc91"])
    # Une situation que le PAR ne couvre pas retombe sur le PAN, sans patch.
    assert _resultat("trois") == ("r_trois", ["pc91_pc92_pc94"])


def test_patch_du_par_apres_celui_du_renvoi_interne_du_pan(cascade):
    """Le PAN retire pc92 par un renvoi interne ; le PAR, plus loin de la
    feuille, la remet : la fusion revient."""
    _poser_par([_vers("national", "pan_sans_pc92", "q_cas_pan", {AJOUTER: ["pc92"]})])
    assert _resultat("pan_sans_pc92") == ("r_fusion", ["pc91_pc92"])


def test_zar_puis_par_puis_pan_les_retraits_se_cumulent(cascade):
    """ZAR -> PAR -> regle du PAN : chaque etage retire une PC."""
    _poser_par([_vers("national", "x", "r_trois", {RETIRER: ["pc92"]})])
    _poser_zar([_vers("region", "x", None, {RETIRER: ["pc94"]})])
    ev = _evaluer("x")
    assert ev.regle.regle_id == "r_trois"
    assert list(ev.regle.codes_prescription) == ["pc91"]
    assert ev.arbre_matche.name == "pan"
    assert ev.pc_resolution["en_zar"] is True


def test_zar_puis_par_puis_pan_un_seul_retrait_laisse_la_fusion_a_deux(cascade):
    _poser_par([_vers("national", "x", "r_trois")])
    _poser_zar([_vers("region", "x", None, {RETIRER: ["pc94"]})])
    assert _resultat("x") == ("r_trois", ["pc91_pc92"])


def test_zar_remet_ce_que_le_par_retire(cascade):
    """Le patch du PAR est le plus proche de la feuille : il passe d'abord,
    celui du ZAR ensuite."""
    _poser_par([_vers("national", "x", "r_fusion", {RETIRER: ["pc92"]})])
    _poser_zar([_vers("region", "x", None, {AJOUTER: ["pc92"]})])
    assert _resultat("x") == ("r_fusion", ["pc91_pc92"])


def test_zar_renvoie_directement_au_pan(cascade):
    """Le ZAR saute le PAR : le patch du PAR ne s'applique pas."""
    _poser_par([_vers("national", "x", "r_fusion", {RETIRER: ["pc91"]})])
    _poser_zar([_vers("national", "x", "r_fusion", {RETIRER: ["pc92"]})])
    assert _resultat("x") == ("r_fusion", ["pc91"])


def test_declinaisons_regionales_apres_retrait(cascade):
    """Parcelle en Grand Est : la fusion a sa declinaison, pc91 aussi. Le
    retrait de pc92 fait passer de l'une a l'autre."""
    _declinaison("pc91_ge", "pc91")
    _declinaison("pc91_pc92_ge", "pc91_pc92")
    _poser_par(
        [
            _vers("national", "avec", "r_fusion"),
            _vers("national", "sans_92", "r_fusion", {RETIRER: ["pc92"]}),
            _vers("national", "sans_91", "r_fusion", {RETIRER: ["pc91"]}),
        ]
    )
    assert _resultat("avec") == ("r_fusion", ["pc91_pc92_ge"])
    assert _resultat("sans_92") == ("r_fusion", ["pc91_ge"])
    # pc92 n'a pas de declinaison regionale : la PC de base.
    assert _resultat("sans_91") == ("r_fusion", ["pc92"])


def test_declinaisons_zar_apres_retrait(cascade):
    _declinaison("pc91_ge", "pc91")
    _declinaison("pc92_zar_ge", "pc92", scope="zar")
    _declinaison("pc91_pc92_zar_ge", "pc91_pc92", scope="zar")
    _poser_zar(
        [
            _vers("national", "avec", "r_fusion"),
            _vers("national", "sans_92", "r_fusion", {RETIRER: ["pc92"]}),
            _vers("national", "sans_91", "r_fusion", {RETIRER: ["pc91"]}),
        ]
    )
    assert _resultat("avec") == ("r_fusion", ["pc91_pc92_zar_ge"])
    # pc91 n'a qu'une declinaison regionale : elle vaut aussi en ZAR.
    assert _resultat("sans_92") == ("r_fusion", ["pc91_ge"])
    assert _resultat("sans_91") == ("r_fusion", ["pc92_zar_ge"])


def test_retrait_sur_une_pc_de_periode_a_travers_la_cascade(cascade):
    """La regle du PAN porte pc92, et une periode porte pc91 + pc93 (fusion
    par periode)."""

    def periodes(cas):
        ev = _evaluer(cas)
        return list(ev.regle.codes_prescription), [
            codes_prescription_periode(p) for p in ev.regle.periodes
        ]

    assert periodes("periode") == (["pc92"], [["pc91_pc93"], []])
    _poser_par(
        [
            _vers("national", "sans_93", "r_periode", {RETIRER: ["pc93"]}),
            _vers("national", "sans_92", "r_periode", {RETIRER: ["pc92"]}),
            _vers("national", "sans_91_93", "r_periode", {RETIRER: ["pc91", "pc93"]}),
        ]
    )
    assert periodes("sans_93") == (["pc92"], [["pc91"], []])
    assert periodes("sans_92") == ([], [["pc91_pc93"], []])
    assert periodes("sans_91_93") == (["pc92"], [[], []])


def test_les_arbres_en_base_ne_sont_pas_modifies_par_les_patchs(cascade):
    """Deux evaluations de suite : la seconde, sans patch, retrouve la regle
    du PAN entiere (le patch travaille sur une copie)."""
    _poser_par([_vers("national", "x", "r_fusion", {RETIRER: ["pc92"]})])
    assert _resultat("x") == ("r_fusion", ["pc91"])
    assert _resultat("fusion") == ("r_fusion", ["pc91_pc92"])
    assert _resultat("x") == ("r_fusion", ["pc91"])

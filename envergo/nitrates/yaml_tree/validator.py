"""Validation d'un arbre de decision YAML.

2 niveaux :
  1. Structure (JSON Schema) : fait par jsonschema.Draft202012Validator
  2. Semantique : id unique, renvoi_vers existant, code_prescription / note
     existent dans referentiels, dates JJ/MM valides ou evenements phenologiques
     connus, ordre des niveaux formulaire (culture -> sous_culture ->
     type_fertilisant -> complement, sans retour, sans doublon des 3 premiers).

Tout est rassemble dans `validate_arbre(arbre, referentiels=None)` qui leve
ValidationError avec une liste d'erreurs.
"""

from __future__ import annotations

import re
from typing import Iterable

from jsonschema import Draft202012Validator

from envergo.nitrates.yaml_tree.condition import validate_condition
from envergo.nitrates.yaml_tree.expression import valider_expression
from envergo.nitrates.yaml_tree.parcours import (
    AFFICHAGES_PC_PERIODE,
    CLE_AFFICHAGE_PC_PERIODE,
    REGIMES_PC_PERIODE,
    affichage_pc_periode,
    codes_prescription_periode,
    normaliser_codes_prescription,
)
from envergo.nitrates.yaml_tree.post_traitements import valider_post_traitements
from envergo.nitrates.yaml_tree.rappels_dates import valider_rappels_dates
from envergo.nitrates.yaml_tree.schema import ARBRE_SCHEMA

DATE_FIXE_RE = re.compile(r"^\d{2}/\d{2}$")
NIVEAUX_FORMULAIRE_ORDRE = ["culture", "sous_culture", "type_fertilisant", "complement"]


class ValidationError(Exception):
    """Levee quand un arbre ne passe pas la validation. `errors` liste tous
    les problemes trouves (on ne s'arrete pas au premier)."""

    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__(f"{len(errors)} erreur(s) de validation : {errors[:3]}...")


def validate_arbre(
    arbre: dict,
    referentiels: dict | None = None,
    references_sig_supportees: set[str] | None = None,
    scope: str = "national",
) -> None:
    """Lance toute la chaine de validation. Leve ValidationError si KO.

    referentiels (optionnel) : ensemble d'ids attendu par les checks
    semantiques (codes_prescription, notes, evenements_phenologiques).
    Si non fourni, on les lit DIRECTEMENT depuis l'ORM (CodePrescription,
    NoteReglementaire, EvenementPhenologique) -- pas via le rewrap dict
    de `load_referentiels()`. Garantit que l'admin qui ajoute une nouvelle
    note via l'admin Django la voit immediatement reconnue par le validator
    (carte #61).

    references_sig_supportees (optionnel) : set des references SIG que le
    backend sait resoudre (cf. catalogue_refs.CATALOGUE_RESOLVERS).
    Si fourni, on signale les noeuds catalogue source=sig dont la
    reference n'est pas couverte par le backend (= dataset SIG manquant).
    Pas une erreur bloquante en MVP -- l'arbre brouillon evolue plus vite
    que les datasets -- mais on les liste pour traque.

    scope : type d'arbre ('national' = PAN, 'region'/'zar' = PAR). Le PAN doit
    etre COUVRANT (toutes les valeurs booleennes couvertes, cf. exhaustivite).
    Les PAR/ZAR sont des OVERRIDES PARTIELS : un cas non couvert retombe sur
    l'arbre de poids inferieur (no-match -> cascade). On ne leur applique donc
    PAS le check d'exhaustivite booleenne.
    """
    errors: list[str] = []

    errors.extend(_validate_structure(arbre))
    if errors:
        # Inutile de continuer si la structure est cassee, les checks
        # semantiques peuvent crasher sur des champs manquants.
        raise ValidationError(errors)

    if referentiels is None:
        referentiels = _referentiels_depuis_orm()

    ids_definis = _collect_ids(arbre)
    errors.extend(_check_ids_uniques(ids_definis))
    errors.extend(_check_renvois_vers(arbre, ids_definis))
    errors.extend(_check_remap_contexte(arbre))
    errors.extend(_check_dates(arbre, referentiels))
    errors.extend(_check_niveaux_formulaire(arbre))
    errors.extend(_check_champ_type_fertilisant(arbre))
    errors.extend(_check_regimes_coherents(arbre))
    errors.extend(_check_regime_mixte(arbre))
    errors.extend(_check_pc_periodes(arbre))
    errors.extend(_check_calculatrice(arbre))
    errors.extend(_check_catalogue_parametre(arbre))
    errors.extend(
        valider_rappels_dates(arbre, _sous_cultures_connues(referentiels or {}))
    )
    errors.extend(valider_post_traitements(arbre, referentiels))
    # Exhaustivite booleenne : seulement pour le PAN (couvrant). Les PAR/ZAR
    # sont des overrides partiels -> les trous sont legitimes (fallback cascade).
    if scope == "national":
        errors.extend(_check_branches_booleennes_exhaustives(arbre))
        # Feuille vide interdite pour le PAN (il doit produire une regle
        # partout, pas de reponse sans incidence). Autorisee pour PAR/ZAR.
        errors.extend(_check_pas_de_feuille_vide(arbre))

    if referentiels:
        errors.extend(_check_references_referentiels(arbre, referentiels))

    if references_sig_supportees is not None:
        errors.extend(
            _check_references_sig_supportees(arbre, references_sig_supportees)
        )

    if errors:
        raise ValidationError(errors)


def _referentiels_depuis_orm() -> dict:
    """Construit le dict minimal attendu par les checks semantiques
    en lisant directement les modeles ORM. Beaucoup plus leger que
    `load_referentiels()` qui materialise tout le YAML : ici on n'a
    besoin que des sets d'identifiants pour valider les references.

    Renvoie {} si l'ORM n'est pas dispo (cas import_decision_tree
    appele hors contexte Django, ou tests qui mockent). Le validator
    saute alors silencieusement les checks de reference, ce qui est le
    comportement historique avant la migration #61.
    """
    try:
        from envergo.nitrates.models import (
            CodePrescription,
            EvenementPhenologique,
            NoteReglementaire,
        )
    except ImportError:
        return {}

    try:
        # `variante_de` remonte pour que le check de reference refuse une
        # declinaison geographique dans une feuille (#147) : les arbres ne
        # referencent que des PC de base, la geo est resolue par le moteur.
        # `plafond` remonte pour refuser une PC plafond sur une periode (#729).
        codes = {
            ident: {
                **({"variante_de": base} if base else {}),
                **({"plafond": True} if plafond else {}),
            }
            for ident, base, plafond in CodePrescription.objects.values_list(
                "identifiant", "variante_de__identifiant", "plafond"
            )
        }
        notes = dict.fromkeys(
            NoteReglementaire.objects.values_list("identifiant", flat=True), {}
        )
        evenements = dict.fromkeys(
            EvenementPhenologique.objects.values_list("identifiant", flat=True), {}
        )
    except Exception:
        # DB indispo (tests sans django_db, ou ORM non initialise) :
        # on retombe sur les checks structurels seulement.
        return {}

    return {
        "codes_prescription": codes,
        "notes": notes,
        "evenements_phenologiques": evenements,
    }


def _sous_cultures_connues(referentiels: dict) -> set[str] | None:
    """Valeurs de `sous_culture` (branches d'arbre) connues du referentiel, ou
    None si le mapping n'est pas fourni (validation ORM minimale)."""
    mapping = referentiels.get("mapping_sous_culture_vers_branche")
    if not isinstance(mapping, dict):
        return None
    return {
        b["sous_culture"]
        for b in mapping.values()
        if isinstance(b, dict) and b.get("sous_culture")
    }


def collect_references_sig(arbre: dict) -> list[tuple[str, str]]:
    """Liste les references SIG (source=sig) utilisees par l'arbre,
    avec leur noeud_id pour pouvoir les localiser. Utile pour savoir
    quels datasets il faut importer."""
    refs: list[tuple[str, str]] = []
    for obj in _walk_objects(arbre):
        if not isinstance(obj, dict):
            continue
        if obj.get("type_noeud") != "catalogue":
            continue
        if obj.get("source") != "sig":
            continue
        ref = obj.get("reference")
        if ref:
            refs.append((obj.get("id", "?"), ref))
    return refs


# ─── Structure ──────────────────────────────────────────────────────────────


def _validate_structure(arbre: dict) -> list[str]:
    validator = Draft202012Validator(ARBRE_SCHEMA)
    errors = []
    for err in sorted(validator.iter_errors(arbre), key=lambda e: e.path):
        path = "/".join(str(p) for p in err.absolute_path) or "(racine)"
        errors.append(f"[structure] {path} : {err.message}")
    return errors


# ─── Ids ────────────────────────────────────────────────────────────────────


def _walk_objects(arbre: dict) -> Iterable[dict]:
    """Generator qui yield tous les noeuds, branches et regles d'un arbre.

    Inclut les regles definies au top-level dans les sections
    `plafonnements` et `regles_partagees` -- toutes deux sont des
    listes de `{regle: ...}` reutilisables (cibles de renvoi_vers).
    """
    racine = arbre.get("arbre", {}).get("noeud")
    if racine:
        yield from _walk_node(racine)
    for section in ("plafonnements", "regles_partagees"):
        for entry in arbre.get(section, []) or []:
            regle = entry.get("regle")
            if regle:
                yield regle


def _walk_node(noeud: dict) -> Iterable[dict]:
    yield noeud
    for branche in noeud.get("branches", []):
        yield branche
        if "noeud" in branche:
            yield from _walk_node(branche["noeud"])
        elif "regle" in branche:
            yield branche["regle"]


def _collect_ids(arbre: dict) -> dict[str, list[str]]:
    """Retourne {id: [chemin1, chemin2, ...]} ; un id duplique aura plusieurs
    chemins, ce qui sert a generer des messages d'erreur lisibles."""
    ids: dict[str, list[str]] = {}
    for obj in _walk_objects(arbre):
        oid = obj.get("id") if isinstance(obj, dict) else None
        if oid:
            ids.setdefault(oid, []).append(_short_repr(obj))
    return ids


def _check_ids_uniques(ids: dict[str, list[str]]) -> list[str]:
    return [
        f"[ids] id '{oid}' duplique : {len(paths)} occurrences"
        for oid, paths in ids.items()
        if len(paths) > 1
    ]


def _check_renvois_vers(arbre: dict, ids: dict[str, list[str]]) -> list[str]:
    errors = []
    for branche in _walk_branches(arbre):
        cible = branche.get("renvoi_vers")
        if cible and cible not in ids:
            errors.append(
                f"[renvoi_vers] '{cible}' (depuis branche valeur="
                f"{branche.get('valeur')!r}) ne pointe vers aucun id existant"
            )
    return errors


def _check_remap_contexte(arbre: dict) -> list[str]:
    """Un `remap_contexte` n'a de sens qu'accompagne d'un `renvoi_arbre` (cf.
    #227) : il transforme le contexte AVANT le re-parcours de l'arbre cible. Sur
    une branche sans renvoi_arbre il serait inerte (jamais applique) -> on le
    signale comme erreur de conception plutot que de le laisser passer
    silencieusement. Le schema garantit deja le type (dict scalaire non vide)."""
    errors: list[str] = []
    for branche in _walk_branches(arbre):
        if "remap_contexte" in branche and "renvoi_arbre" not in branche:
            errors.append(
                f"[remap_contexte] la branche valeur={branche.get('valeur')!r} "
                f"porte un remap_contexte sans renvoi_arbre : il ne serait jamais "
                f"applique. remap_contexte n'a de sens qu'avec renvoi_arbre."
            )
        # noeud_cible : idem, n'a de sens qu'avec renvoi_arbre. La cible etant
        # dans un AUTRE arbre (charge a la volee par l'evaluateur), on ne peut
        # pas verifier ici que l'id existe -- seulement qu'il accompagne bien un
        # renvoi_arbre.
        if "noeud_cible" in branche and "renvoi_arbre" not in branche:
            errors.append(
                f"[noeud_cible] la branche valeur={branche.get('valeur')!r} "
                f"porte un noeud_cible sans renvoi_arbre : il ne serait jamais "
                f"applique. noeud_cible n'a de sens qu'avec renvoi_arbre."
            )
    return errors


def _check_pas_de_feuille_vide(arbre: dict) -> list[str]:
    """Le PAN ne doit contenir aucune feuille_vide : il est couvrant et doit
    produire une regle sur chaque chemin. (Les PAR/ZAR, eux, les autorisent.)"""
    errors: list[str] = []
    for branche in _walk_branches(arbre):
        if branche.get("feuille_vide"):
            errors.append(
                "[feuille_vide] une feuille vide n'est pas autorisee dans le "
                "PAN national (l'arbre doit etre couvrant). Reservee aux PAR/ZAR."
            )
    return errors


def _walk_branches(arbre: dict) -> Iterable[dict]:
    racine = arbre.get("arbre", {}).get("noeud")
    if racine:
        yield from _walk_node_branches(racine)


def _walk_node_branches(noeud: dict) -> Iterable[dict]:
    for branche in noeud.get("branches", []):
        yield branche
        if "noeud" in branche:
            yield from _walk_node_branches(branche["noeud"])


# ─── Dates et evenements ────────────────────────────────────────────────────


def _check_dates(arbre: dict, referentiels: dict | None) -> list[str]:
    """Une date est soit "JJ/MM" valide, soit un evenement phenologique
    declare dans referentiels.yaml (si referentiels fourni).

    Cas particulier : les feuilles `type=calculatrice` ont leur propre
    grammaire de bornes (event nu, event+offset, cf. spec_grammaire_calculatrice),
    validee par `_check_calculatrice`. On les skip ici pour eviter les faux
    positifs (`date_semis_couvert+4semaines` n'est pas un evenement
    phenologique mais c'est une borne calculatrice legitime).
    """
    errors = []
    evenements = set()
    if referentiels:
        evenements = set(referentiels.get("evenements_phenologiques", {}).keys())

    for obj in _walk_objects(arbre):
        if obj.get("type") == "calculatrice":
            continue  # delegue a _check_calculatrice
        for periode in obj.get("periodes", []) or []:
            for borne in ("du", "au"):
                val = periode.get(borne)
                if val is None:
                    continue
                if DATE_FIXE_RE.match(val):
                    if not _is_valid_date(val):
                        errors.append(
                            f"[date] regle '{obj.get('id')}' : "
                            f"date {borne}={val!r} invalide (mois ou jour hors borne)"
                        )
                elif evenements and val not in evenements:
                    errors.append(
                        f"[evenement] regle '{obj.get('id')}' : "
                        f"{borne}={val!r} n'est ni une date JJ/MM ni un "
                        f"evenement phenologique connu"
                    )
    return errors


def _is_valid_date(s: str) -> bool:
    try:
        jour, mois = s.split("/")
        j, m = int(jour), int(mois)
        return 1 <= j <= 31 and 1 <= m <= 12
    except (ValueError, AttributeError):
        return False


# Jours par mois agricole (juil=index 0 ... juin=index 11). Doit rester
# synchro avec JOURS_PAR_MOIS_AGRICOLE cote JS (calculatrice-calendrier.js).
_JPM_AGRICOLE = [31, 31, 30, 31, 30, 31, 31, 28, 31, 30, 31, 30]


def _jjmm_to_jour_agricole(s: str) -> int:
    """Convertit 'JJ/MM' en index de jour de l'annee agricole (0 = 1er juillet).
    Sert a comparer des dates dans l'ordre juil->juin (ex bornage min/max)."""
    jour, mois = s.split("/")
    j, m = int(jour), int(mois)
    mois_agr = (m - 7 + 12) % 12
    return sum(_JPM_AGRICOLE[:mois_agr]) + (j - 1)


# ─── Coherence type / regime par periode ────────────────────────────────────


def _check_regimes_coherents(arbre: dict) -> list[str]:
    """Refuse les combinaisons type / regime intra-regle absurdes.

    Convention grammaire 2026-05-08 : `type` est le regime principal
    autorise par la regle. Les sous-periodes peuvent UNIQUEMENT raffiner
    vers PLUS RESTRICTIF. Une regle `type=interdiction` ne peut donc
    pas avoir de periode `regime=autorisation_sous_condition` (ce serait
    plus permissif que le type parent).

    Ordre de severite (plus restrictif en haut) :
        interdiction > plafonnement > autorisation_sous_condition > libre

    Permissions :
      type=libre               : aucun raffinement utile (regle libre = pas
                                 de periode contrainte normalement). Si on
                                 met un regime, ce serait incoherent. Refus.
      type=autorisation_sous_condition : peut raffiner vers `interdiction`,
                                 `plafonnement`, ou `autorisation_sous_condition`
                                 (idempotent). Refuse `libre` (plus permissif).
      type=plafonnement        : peut raffiner vers `interdiction`. Refuse
                                 `autorisation_sous_condition` et `libre`.
      type=interdiction        : ne peut PAS etre raffine vers plus permissif.
                                 Tolere `regime=interdiction` (idempotent).
                                 Refuse autorisation_sous_condition / plafonnement
                                 / libre.

    Le `non_applicable` / `calculatrice` / `a_completer` n'ont pas de
    periodes typiquement, on ne valide rien (laisse passer si pas de regime).
    """
    errors: list[str] = []
    # Plus le rang est BAS, plus le regime est RESTRICTIF.
    severite = {
        "interdiction": 0,
        "plafonnement": 1,
        "autorisation_sous_condition": 2,
        "libre": 3,
    }
    for obj in _walk_objects(arbre):
        rtype = obj.get("type")
        if rtype not in severite:
            continue
        rang_type = severite[rtype]
        for i, periode in enumerate(obj.get("periodes", []) or [], start=1):
            preg = periode.get("regime")
            if preg is None:
                continue
            if preg not in severite:
                errors.append(
                    f"[regime] regle '{obj.get('id')}' periode #{i} : "
                    f"regime={preg!r} inconnu (attendu : "
                    f"interdiction / plafonnement / autorisation_sous_condition / libre)"
                )
                continue
            if severite[preg] > rang_type:
                errors.append(
                    f"[regime] regle '{obj.get('id')}' periode #{i} : "
                    f"regime={preg!r} est plus permissif que le type "
                    f"parent {rtype!r}. Une periode ne peut raffiner que "
                    f"vers PLUS RESTRICTIF (convention grammaire 2026-05-08). "
                    f"Si l'intention est d'avoir un regime mixte, declarer "
                    f"type='mixte' au niveau regle."
                )
    return errors


# ─── Patch d'un renvoi (#756) ───────────────────────────────────────────────


def erreurs_patch(patch) -> list[str]:
    """Contradictions d'un patch de renvoi, sans referentiel : un code retire
    ne peut pas etre aussi remplace ou ajoute, le patch dirait deux choses
    contraires sur la meme PC. Sert a la validation profonde et a
    l'enregistrement d'une branche dans l'editeur."""
    if not isinstance(patch, dict):
        return []
    remap = patch.get("code_prescription") or {}
    if not isinstance(remap, dict):
        remap = {}
    ajouts = patch.get("ajouter_code_prescription") or []
    return [
        f"code_prescription '{pc}' est à la fois retiré et remplacé ou ajouté"
        for pc in patch.get("retirer_code_prescription") or []
        if pc in remap or pc in remap.values() or pc in ajouts
    ]


# ─── Prescription posee sur une periode (#729) ──────────────────────────────


def erreurs_pc_periodes(regle: dict) -> list[tuple[int, str]]:
    """Erreurs de forme des prescriptions posees sur les periodes d'une regle :
    liste de (index de la periode, message). Sans referentiel : l'existence
    des codes est verifiee par `_check_references_referentiels`.

    Une prescription posee sur une periode ne vaut que pour elle. Elle se
    pose sur une periode d'autorisation sous condition (#729) ou d'interdiction
    (#755), et ne doit pas repeter une prescription de la regle, qui vaut deja
    pour toutes ses periodes sous condition. Le mode d'affichage
    (`affichage_prescription`) n'a de sens que sur une periode qui porte une
    prescription."""
    if not isinstance(regle, dict):
        return []
    erreurs: list[tuple[int, str]] = []
    codes_regle = set(normaliser_codes_prescription(regle.get("code_prescription")))
    rtype = regle.get("type")
    # Une meme prescription posee sur plusieurs periodes s'affiche partout de
    # la meme facon : le calendrier dynamique raisonne par jour et ne garde
    # qu'un mode par prescription.
    modes_vus: dict[str, str] = {}
    for i, periode in enumerate(regle.get("periodes") or []):
        codes = codes_prescription_periode(periode)
        mode = (
            periode.get(CLE_AFFICHAGE_PC_PERIODE) if isinstance(periode, dict) else None
        )
        for code in codes:
            effectif = affichage_pc_periode(periode)
            if modes_vus.setdefault(code, effectif) != effectif:
                erreurs.append(
                    (
                        i,
                        f"code_prescription '{code}' est posé sur plusieurs "
                        f"périodes avec des affichages différents "
                        f"({modes_vus[code]} et {effectif})",
                    )
                )
        if mode is not None and mode not in AFFICHAGES_PC_PERIODE:
            erreurs.append(
                (
                    i,
                    f"affichage_prescription '{mode}' inconnu (attendu : "
                    f"{', '.join(AFFICHAGES_PC_PERIODE)})",
                )
            )
        if mode is not None and not codes:
            erreurs.append(
                (
                    i,
                    "affichage_prescription sans code_prescription : la période "
                    "ne porte aucune prescription à afficher",
                )
            )
        if not codes:
            continue
        regime = periode.get("regime") or rtype
        if regime not in REGIMES_PC_PERIODE:
            erreurs.append(
                (
                    i,
                    f"une prescription ne se pose que sur une période "
                    f"d'autorisation sous condition ou d'interdiction (régime "
                    f"de la période : {regime or 'non renseigné'})",
                )
            )
        vus: set[str] = set()
        for code in codes:
            if code in vus:
                erreurs.append((i, f"code_prescription '{code}' en doublon"))
            vus.add(code)
            if code in codes_regle:
                erreurs.append(
                    (
                        i,
                        f"code_prescription '{code}' est déjà posé sur la règle, "
                        f"il vaut pour toutes ses périodes sous condition",
                    )
                )
    return erreurs


def _check_pc_periodes(arbre: dict) -> list[str]:
    errors: list[str] = []
    for obj in _walk_objects(arbre):
        if not isinstance(obj, dict) or "periodes" not in obj:
            continue
        for i, message in erreurs_pc_periodes(obj):
            errors.append(
                f"[prescription] regle '{obj.get('id')}' periode #{i + 1} : {message}"
            )
    return errors


# ─── Type "mixte" : exige >=2 regimes distincts dans les periodes ──────────


def _check_regime_mixte(arbre: dict) -> list[str]:
    """Pour `type=mixte`, chaque periode doit declarer son `regime` et il
    faut au moins 2 regimes distincts (sinon `mixte` n'a pas de sens : la
    regle devrait declarer le type unique de ses periodes).

    Convention 2026-05-11 : `mixte` exprime explicitement la coexistence
    de plusieurs regimes dans une meme regle (ex. autorisation_sous_condition
    sur une fenetre + interdiction sur une autre). Plus carre que de declarer
    `type=autorisation_sous_condition` + periode `regime=interdiction` (qui
    laissait penser que toute la regle etait permissive).
    """
    errors: list[str] = []
    regimes_valides = {
        "interdiction",
        "plafonnement",
        "autorisation_sous_condition",
        "libre",
    }
    for obj in _walk_objects(arbre):
        if obj.get("type") != "mixte":
            continue
        rid = obj.get("id")
        periodes = obj.get("periodes") or []
        if len(periodes) < 2:
            errors.append(
                f"[mixte] regle '{rid}' : type='mixte' exige au moins 2 periodes "
                f"(avec regimes distincts). Trouve : {len(periodes)}."
            )
            continue
        regimes_vus: set[str] = set()
        for i, periode in enumerate(periodes, start=1):
            preg = periode.get("regime")
            if not preg:
                errors.append(
                    f"[mixte] regle '{rid}' periode #{i} : `regime` obligatoire "
                    f"sur chaque periode quand type='mixte' (pas d'heritage)."
                )
                continue
            if preg not in regimes_valides:
                errors.append(
                    f"[mixte] regle '{rid}' periode #{i} : regime={preg!r} "
                    f"invalide (attendu : {sorted(regimes_valides)})."
                )
                continue
            regimes_vus.add(preg)
        if len(regimes_vus) < 2:
            errors.append(
                f"[mixte] regle '{rid}' : type='mixte' exige >=2 regimes "
                f"distincts dans les periodes. Trouve : {sorted(regimes_vus)}."
            )
    return errors


# ─── Type "calculatrice" : inputs_requis + bornes event +/- offset ─────────


# Borne calculatrice :
#   date_fixe       : "JJ/MM"
#   event nu        : "<event_id>"
#   event + offset  : "<event_id>(+|-)<n>(jours|semaines|mois)"
_CALCULATRICE_REGIMES = {
    "interdiction",
    "autorisation_sous_condition",
    "plafonnement",
    "libre",
    "non_applicable",
}
_CALCULATRICE_COMPOSANTS = {
    "calendrier_dynamique_couvert",
    # Composants legacy de l'arbre PAN actuel (a migrer plus tard vers
    # le nouveau composant calendrier_dynamique_couvert).
    "luzerne_post_coupe",
    "fenetre_epandage",
}

# Composants legacy : on saute la nouvelle validation grammaire calculatrice
# pour eux (ils suivent l'ancienne shape : inputs_requis = [str], pas de
# periodes). A migrer vers calendrier_dynamique_couvert plus tard.
_CALCULATRICE_COMPOSANTS_LEGACY = {"luzerne_post_coupe", "fenetre_epandage"}
_CALCULATRICE_OFFSET_UNITES = {"jours", "semaines", "mois"}
_CALCULATRICE_INPUT_TYPES = {"date"}
_SLUG_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_BORNE_EVENT_OFFSET_RE = re.compile(
    r"^(?P<event>[a-z][a-z0-9_]*)"
    r"(?:(?P<sign>[+-])(?P<n>\d+)(?P<unit>jours|semaines|mois))?$"
)


def _parse_borne_calculatrice(val: str, input_ids: set[str]) -> tuple[bool, str | None]:
    """Parse une borne calculatrice. Retourne (is_event_based, error).

    - "JJ/MM" valide -> (False, None) -> borne date fixe
    - "<event>" ou "<event>±N<unit>" avec event dans input_ids -> (True, None)
    - sinon -> (False, "message d'erreur")
    """
    if not isinstance(val, str) or not val:
        return False, "valeur vide"
    if DATE_FIXE_RE.match(val):
        return (False, None) if _is_valid_date(val) else (False, "date invalide")
    m = _BORNE_EVENT_OFFSET_RE.match(val)
    if not m:
        return (
            False,
            f"borne {val!r} : ni date JJ/MM, ni event nu, ni event±N(jours|semaines|mois)",
        )
    event_id = m.group("event")
    if event_id not in input_ids:
        return (
            True,
            f"borne {val!r} : event {event_id!r} absent de inputs_requis",
        )
    if m.group("sign"):
        try:
            n = int(m.group("n"))
        except ValueError:
            return True, f"borne {val!r} : offset numerique invalide"
        if n < 1:
            return True, f"borne {val!r} : offset doit etre >= 1"
    return True, None


def _check_calculatrice(arbre: dict) -> list[str]:
    """Validation specifique au type=calculatrice (cf. spec grammaire
    calculatrice 2026-05-26). Vit en parallele des autres types : aucun
    impact sur interdiction / autorisation_sous_condition / plafonnement /
    libre / non_applicable / mixte.

    Regles (1-9 de la spec) :
      1. `inputs_requis` obligatoire et non vide.
      2. Chaque input : id (slug), label (str), type ('date'), placeholder (JJ/MM).
      3. Unicite des `id` dans inputs_requis.
      4. `periodes` obligatoire et non vide.
      5. Chaque borne (du, au) : date fixe OU event nu OU event+/-N(unit),
         avec event dans inputs_requis et N >= 1.
      6. Au moins une borne reference un event.
      7. `regime` dans l'enum standard.
      8. `composant` obligatoire, valeur dans la liste fermee.
      9. Tout id de inputs_requis doit etre reference par au moins une borne
         (warning sinon -- input mort).
    """
    errors: list[str] = []
    for obj in _walk_objects(arbre):
        if not isinstance(obj, dict) or obj.get("type") != "calculatrice":
            continue
        # La nouvelle grammaire calculatrice ne s'applique qu'au composant
        # `calendrier_dynamique_couvert`. Les composants legacy
        # (luzerne_post_coupe, fenetre_epandage) suivent l'ancienne shape
        # (inputs_requis = [str], pas de periodes) et sont laisses passer
        # en attendant leur migration. Une calculatrice SANS composant
        # explicit reste validee par la nouvelle grammaire (regle 8 : composant
        # obligatoire).
        if obj.get("composant") in _CALCULATRICE_COMPOSANTS_LEGACY:
            continue
        rid = obj.get("id", "?")

        # Regle 1 : inputs_requis obligatoire et non vide
        inputs = obj.get("inputs_requis") or []
        if not inputs:
            errors.append(
                f"[calculatrice] regle '{rid}' : `inputs_requis` obligatoire et non vide."
            )

        # Regle 2-3 : chaque input bien forme + unicite des ids
        input_ids: list[str] = []
        for i, inp in enumerate(inputs, start=1):
            if not isinstance(inp, dict):
                errors.append(
                    f"[calculatrice] regle '{rid}' input #{i} : doit etre un "
                    f"objet {{id, label, type, placeholder}}, pas {type(inp).__name__}."
                )
                continue
            iid = inp.get("id")
            if not isinstance(iid, str) or not iid or not _SLUG_RE.match(iid):
                errors.append(
                    f"[calculatrice] regle '{rid}' input #{i} : `id` "
                    f"obligatoire au format slug snake_case (recu {iid!r})."
                )
            else:
                input_ids.append(iid)
            label = inp.get("label")
            if not isinstance(label, str) or not label.strip():
                errors.append(
                    f"[calculatrice] regle '{rid}' input #{i} : `label` "
                    f"obligatoire (chaine non vide)."
                )
            itype = inp.get("type")
            if itype not in _CALCULATRICE_INPUT_TYPES:
                errors.append(
                    f"[calculatrice] regle '{rid}' input #{i} : `type` doit "
                    f"etre dans {sorted(_CALCULATRICE_INPUT_TYPES)} "
                    f"(recu {itype!r})."
                )
            ph = inp.get("placeholder")
            if ph is not None:
                if (
                    not isinstance(ph, str)
                    or not DATE_FIXE_RE.match(ph)
                    or not _is_valid_date(ph)
                ):
                    errors.append(
                        f"[calculatrice] regle '{rid}' input #{i} : "
                        f"`placeholder` doit etre une date JJ/MM valide "
                        f"(recu {ph!r})."
                    )
            # label_court optionnel (cf. spec_rendu_simulateur_calculatrice.md).
            # Si present, doit etre une chaine non vide.
            label_court = inp.get("label_court")
            if label_court is not None and (
                not isinstance(label_court, str) or not label_court.strip()
            ):
                errors.append(
                    f"[calculatrice] regle '{rid}' input #{i} : "
                    f"`label_court` doit etre une chaine non vide "
                    f"si present (recu {label_court!r})."
                )
            # Bornage optionnel min/max (cf. #126). Dates JJ/MM valides ; si les
            # deux sont presents, min doit preceder max dans l'ordre annee
            # agricole (juil->juin), sinon la fenetre de saisie serait vide.
            for borne_nom in ("min", "max"):
                bval = inp.get(borne_nom)
                if bval is not None and (
                    not isinstance(bval, str)
                    or not DATE_FIXE_RE.match(bval)
                    or not _is_valid_date(bval)
                ):
                    errors.append(
                        f"[calculatrice] regle '{rid}' input #{i} : "
                        f"`{borne_nom}` doit etre une date JJ/MM valide "
                        f"(recu {bval!r})."
                    )
            bmin, bmax = inp.get("min"), inp.get("max")
            if (
                isinstance(bmin, str)
                and isinstance(bmax, str)
                and _is_valid_date(bmin)
                and _is_valid_date(bmax)
                and _jjmm_to_jour_agricole(bmin) > _jjmm_to_jour_agricole(bmax)
            ):
                errors.append(
                    f"[calculatrice] regle '{rid}' input #{i} : `min` ({bmin}) "
                    f"doit preceder `max` ({bmax}) dans l'annee agricole "
                    f"(juil->juin) -- sinon la fenetre de saisie est vide."
                )
        # Regle 3 : unicite des ids
        if len(input_ids) != len(set(input_ids)):
            from collections import Counter

            dup = [k for k, n in Counter(input_ids).items() if n > 1]
            errors.append(
                f"[calculatrice] regle '{rid}' : ids d'inputs dupliques : {dup}."
            )

        input_ids_set = set(input_ids)

        # Regle 4 : periodes obligatoire et non vide
        periodes = obj.get("periodes") or []
        if not periodes:
            errors.append(
                f"[calculatrice] regle '{rid}' : `periodes` obligatoire et non vide."
            )

        # Regles 5 + 6 + 7 : bornes valides, au moins une event, regime ok
        # + condition (extension grammaire spec_extension_grammaire_condition).
        events_utilises: set[str] = set()
        au_moins_une_event = False
        # inputs_requis sous forme dict pour la validation de condition.
        inputs_for_condition = [i for i in inputs if isinstance(i, dict)]
        for i, p in enumerate(periodes, start=1):
            for borne_name in ("du", "au"):
                val = p.get(borne_name)
                if val is None:
                    continue
                is_event, err = _parse_borne_calculatrice(val, input_ids_set)
                if err:
                    errors.append(
                        f"[calculatrice] regle '{rid}' periode #{i} {borne_name} : {err}"
                    )
                if is_event:
                    au_moins_une_event = True
                    m = _BORNE_EVENT_OFFSET_RE.match(val)
                    if m and m.group("event") in input_ids_set:
                        events_utilises.add(m.group("event"))
            preg = p.get("regime")
            if preg is not None and preg not in _CALCULATRICE_REGIMES:
                errors.append(
                    f"[calculatrice] regle '{rid}' periode #{i} : regime "
                    f"{preg!r} inconnu (attendu : {sorted(_CALCULATRICE_REGIMES)})."
                )
            raw_cond = p.get("condition")
            if raw_cond is not None:
                if not isinstance(raw_cond, str) or not raw_cond.strip():
                    errors.append(
                        f"[calculatrice] regle '{rid}' periode #{i} : "
                        f"`condition` doit etre une chaine non vide si presente."
                    )
                else:
                    _, cond_err = validate_condition(raw_cond, inputs_for_condition)
                    if cond_err:
                        errors.append(
                            f"[calculatrice] regle '{rid}' periode #{i} : {cond_err}"
                        )
        # Warning "duplicate condition" : laisse hors validator (spec
        # spec_extension_grammaire_condition : non-bloquant, suggestion
        # stylistique). A reintegrer si on cree un canal warnings dedie.
        if periodes and not au_moins_une_event:
            errors.append(
                f"[calculatrice] regle '{rid}' : aucune borne ne reference un "
                f"event (auquel cas un `type: mixte` suffit, calculatrice "
                f"n'a pas de sens)."
            )

        # Regle 8 : composant obligatoire et dans la liste fermee
        composant = obj.get("composant")
        if not composant:
            errors.append(f"[calculatrice] regle '{rid}' : `composant` obligatoire.")
        elif composant not in _CALCULATRICE_COMPOSANTS:
            errors.append(
                f"[calculatrice] regle '{rid}' : `composant` {composant!r} "
                f"inconnu (attendu : {sorted(_CALCULATRICE_COMPOSANTS)})."
            )

        # Regle 9 : tout input declare doit etre utilise par au moins une borne
        orphans = sorted(input_ids_set - events_utilises)
        if orphans:
            errors.append(
                f"[calculatrice] regle '{rid}' : inputs declares mais non "
                f"reference par aucune borne (inputs morts) : {orphans}."
            )

    return errors


# ─── Noeuds catalogue_parametre (eval sandboxe, cf. #128) ──────────────────


def _check_catalogue_parametre(arbre: dict) -> list[str]:
    """Validation des noeuds `type_noeud == 'catalogue_parametre'` (issue #128).

    Regles :
      1. Au moins une branche.
      2. Chaque branche porte une `expression` (str non vide) -- pas de
         `valeur`/`valeurs` seules (le routage se fait par expression). Une
         `valeur` complementaire de tracabilite reste toleree (gere par le
         schema), mais l'`expression` est obligatoire.
      3. Chaque `expression` respecte la grammaire fermee de
         expression.valider_expression (constructions autorisees, motifs
         regex constants et compilables). On ne l'execute jamais ici.
      4. Cible de branche valide (noeud / regle / renvoi_vers) -- deja garanti
         par le schema branche, on ne re-verifie pas.

    Pas de notion de branche `defaut` : si aucune expression n'est vraie a
    runtime, le parcours leve ParcoursError (cf. parcours._resoudre_catalogue_parametre).
    """
    errors: list[str] = []
    racine = arbre.get("arbre", {}).get("noeud")
    if not isinstance(racine, dict):
        return errors

    for noeud in _walk_node(racine):
        if not isinstance(noeud, dict):
            continue
        if noeud.get("type_noeud") != "catalogue_parametre":
            continue
        nid = noeud.get("id", "?")
        branches = noeud.get("branches") or []
        if not branches:
            errors.append(
                f"[catalogue_parametre] noeud '{nid}' : au moins une branche "
                f"avec `expression` attendue."
            )
            continue
        for i, branche in enumerate(branches, start=1):
            if not isinstance(branche, dict):
                continue
            expr = branche.get("expression")
            if expr is None:
                errors.append(
                    f"[catalogue_parametre] noeud '{nid}' branche #{i} : "
                    f"`expression` obligatoire (le routage d'un noeud "
                    f"catalogue_parametre se fait par expression, pas par valeur)."
                )
                continue
            if not isinstance(expr, str) or not expr.strip():
                errors.append(
                    f"[catalogue_parametre] noeud '{nid}' branche #{i} : "
                    f"`expression` doit etre une chaine non vide."
                )
                continue
            err = valider_expression(expr)
            if err:
                errors.append(
                    f"[catalogue_parametre] noeud '{nid}' branche #{i} : {err}"
                )
    return errors


# ─── Ordre des niveaux formulaire ───────────────────────────────────────────


def _check_niveaux_formulaire(arbre: dict) -> list[str]:
    """Sur tout chemin racine -> feuille, les noeuds formulaire respectent
    l'ordre culture -> sous_culture -> type_fertilisant -> complement.

    Sauts autorises (on peut passer directement de culture a complement),
    retour interdit (on ne peut pas voir un sous_culture apres un complement).

    Doublon de niveau interdit (sauf `complement` qui peut chainer) : un
    meme niveau ne peut apparaitre deux fois sur un chemin. La tolerance
    historique "doublon tolere si champ different" (qui servait au niveau
    parasite sous_culture/sous_culture_couvert des couverts) a ete retiree
    apres l'aplatissement des couverts -- cf. spec_refactor_couverts.
    """
    errors = []
    racine = arbre.get("arbre", {}).get("noeud")
    if racine:
        _walk_paths(racine, [], errors)
    return errors


# Valeurs de branche caracteristiques d'un choix de TYPE de fertilisant.
_VALEURS_TYPE_FERTILISANT = {
    "type_0",
    "type_Ia",
    "type_Ib",
    "type_I",
    "type_II",
    "type_III",
}


def _check_champ_type_fertilisant(arbre: dict) -> list[str]:
    """Un noeud formulaire dont les BRANCHES portent des valeurs de type de
    fertilisant (type_0 / type_Ia / type_Ib / type_II / type_III) DOIT avoir
    `champ: type_fertilisant`. Sinon la reponse du formulaire (qui remplit
    `type_fertilisant`) ne correspond pas au champ attendu par le noeud ->
    le parcours re-pose la question comme QC parasite (bug PAR HdF legumes :
    un noeud `champ: avant_le_1er_juin` avec des branches type_Ia/Ib/II/III).

    On ne se base PAS sur "champ == niveau" (occupation_sol a legitimement
    niveau=culture / champ=occupation_sol) : le marqueur fiable est la presence
    de valeurs de branche type_*.
    """
    errors = []
    for obj in _walk_objects(arbre):
        if not isinstance(obj, dict):
            continue
        if obj.get("type_noeud") != "formulaire":
            continue
        champ = obj.get("champ")
        if champ == "type_fertilisant":
            continue
        valeurs = {
            b.get("valeur")
            for b in obj.get("branches", []) or []
            if isinstance(b, dict)
        }
        if valeurs & _VALEURS_TYPE_FERTILISANT:
            errors.append(
                f"[champ] noeud '{obj.get('id')}' : ses branches portent des "
                f"valeurs de type de fertilisant (type_*), il doit donc avoir "
                f"`champ: type_fertilisant` (trouve : {champ!r}). Sinon la "
                f"reponse du formulaire n'est pas reconnue et la question est "
                f"reposee en question complementaire."
            )
    return errors


def _walk_paths(noeud: dict, chemin: list[tuple[str, str]], errors: list[str]) -> None:
    """`chemin` : liste de (niveau, champ) des noeuds formulaire deja
    rencontres dans la branche."""
    nouveau_chemin = list(chemin)
    if noeud.get("type_noeud") == "formulaire":
        niveau = noeud.get("niveau")
        champ = noeud.get("champ", "")
        if niveau:
            err = _check_niveau_ajout(nouveau_chemin, niveau, champ, noeud.get("id"))
            if err:
                errors.append(err)
            nouveau_chemin.append((niveau, champ))

    for branche in noeud.get("branches", []):
        if "noeud" in branche:
            _walk_paths(branche["noeud"], nouveau_chemin, errors)


def _check_niveau_ajout(
    chemin: list[tuple[str, str]], niveau: str, champ: str, noeud_id: str
) -> str | None:
    if niveau not in NIVEAUX_FORMULAIRE_ORDRE:
        return None  # le schema l'aurait deja attrape
    idx_nouveau = NIVEAUX_FORMULAIRE_ORDRE.index(niveau)
    # Convention 2026-05-12, assouplie #223 : apres une QC `complement`, on
    # autorise UNIQUEMENT de redescendre vers `type_fertilisant` (QC de
    # raffinement intermediaire, ex "legumes implantes avant/apres le 1er juin ?"
    # entre la culture et le fertilisant, cf. PAR HdF). Tout autre retour
    # (culture / sous_culture apres complement) reste interdit : ce sont de vrais
    # non-sens de cascade. Le moteur de parcours gere deja ce pattern (la QC est
    # posee puis la cascade type_fertilisant descend) -- seul ce validateur le
    # bloquait.
    if any(n == "complement" for n, _ in chemin) and niveau not in (
        "complement",
        "type_fertilisant",
    ):
        return (
            f"[niveau] noeud '{noeud_id}' : niveau {niveau!r} apres "
            f"'complement' dans le chemin (retour en arriere interdit)"
        )
    for prec_niveau, prec_champ in chemin:
        idx_prec = NIVEAUX_FORMULAIRE_ORDRE.index(prec_niveau)
        # Exception #223 : type_fertilisant apres un complement est autorise
        # (QC intermediaire). On ne le traite donc pas comme un retour arriere.
        if idx_nouveau < idx_prec and not (
            niveau == "type_fertilisant" and prec_niveau == "complement"
        ):
            return (
                f"[niveau] noeud '{noeud_id}' : niveau {niveau!r} apres "
                f"{prec_niveau!r} dans le chemin (retour en arriere interdit)"
            )
        if idx_nouveau == idx_prec and niveau != "complement":
            return (
                f"[niveau] noeud '{noeud_id}' : niveau {niveau!r} en doublon "
                f"sur le chemin (deja vu)"
            )
    return None


# ─── References referentiels ────────────────────────────────────────────────


def _pc_declinaison_de(referentiels: dict, code: str) -> str | None:
    """Identifiant de la PC de base si `code` est une declinaison
    geographique (#147), None sinon. Tolere des entrees non-dict (tests)."""
    entry = referentiels.get("codes_prescription", {}).get(code)
    if isinstance(entry, dict):
        return entry.get("variante_de")
    return None


def _check_references_referentiels(arbre: dict, referentiels: dict) -> list[str]:
    errors = []
    codes_pc = set(referentiels.get("codes_prescription", {}).keys())
    notes = set(referentiels.get("notes", {}).keys())

    for obj in _walk_objects(arbre):
        if not isinstance(obj, dict):
            continue
        # code_prescription : scalaire OU liste -> on normalise pour valider
        # chaque code et detecter les doublons.
        cps = normaliser_codes_prescription(obj.get("code_prescription"))
        vus: set[str] = set()
        for cp in cps:
            if cp not in codes_pc:
                errors.append(
                    f"[reference] regle '{obj.get('id')}' : code_prescription "
                    f"'{cp}' inconnu dans le référentiel (DB)"
                )
            elif _pc_declinaison_de(referentiels, cp):
                # #147 : une feuille reference la PC de BASE ; la declinaison
                # geographique est selectionnee par le moteur selon la geo de
                # la parcelle. En autoriser une en dur court-circuiterait la
                # selection (et s'afficherait hors de sa zone).
                errors.append(
                    f"[reference] regle '{obj.get('id')}' : code_prescription "
                    f"'{cp}' est une déclinaison géographique de "
                    f"'{_pc_declinaison_de(referentiels, cp)}' — référencer la "
                    f"PC de base, la déclinaison est choisie selon la géo (#147)"
                )
            if cp in vus:
                errors.append(
                    f"[reference] regle '{obj.get('id')}' : code_prescription "
                    f"'{cp}' en doublon (une prescription ne peut etre listee "
                    f"qu'une fois)"
                )
            vus.add(cp)
        # Prescriptions posees sur une periode (#729) : memes controles de
        # reference, plus le refus d'une PC plafond (elle vaut pour toute la
        # feuille et s'affiche hors du tiroir des conditions).
        for i, periode in enumerate(obj.get("periodes") or [], start=1):
            for cp in codes_prescription_periode(periode):
                lieu = f"[reference] regle '{obj.get('id')}' periode #{i}"
                entree = referentiels.get("codes_prescription", {}).get(cp)
                if cp not in codes_pc:
                    errors.append(
                        f"{lieu} : code_prescription '{cp}' inconnu dans le "
                        f"référentiel (DB)"
                    )
                elif _pc_declinaison_de(referentiels, cp):
                    errors.append(
                        f"{lieu} : code_prescription '{cp}' est une déclinaison "
                        f"géographique de '{_pc_declinaison_de(referentiels, cp)}' "
                        f"— référencer la PC de base, la déclinaison est choisie "
                        f"selon la géo (#147)"
                    )
                elif isinstance(entree, dict) and entree.get("plafond"):
                    errors.append(
                        f"{lieu} : code_prescription '{cp}' est un plafond, il "
                        f"se pose sur la règle et non sur une période"
                    )
        note = obj.get("note")
        if note and note not in notes:
            errors.append(
                f"[reference] regle '{obj.get('id')}' : note '{note}' "
                f"inconnue dans le référentiel (DB)"
            )

    # Patch de prescription sur les branches renvoi_vers : les valeurs source
    # ET cible du remap code_prescription doivent etre des PC connus.
    for branche in _walk_branches(arbre):
        patch = branche.get("patch") if isinstance(branche, dict) else None
        remap = (patch or {}).get("code_prescription") or {}
        if isinstance(branche, dict) and branche.get("renvoi_arbre"):
            cible = f"renvoi_arbre '{branche.get('renvoi_arbre')}'"
        else:
            cible = f"renvoi_vers '{(branche or {}).get('renvoi_vers')}'"
        ajouts = (patch or {}).get("ajouter_code_prescription") or []
        retraits = (patch or {}).get("retirer_code_prescription") or []
        for message in erreurs_patch(patch):
            errors.append(f"[reference] patch {cible} : {message}")
        # Une PC fusion (pc1_pc12) n'est jamais portee par une regle : la
        # regle porte ses composants, la fusion est choisie a l'affichage. La
        # retirer serait sans effet, en silence.
        for pc in retraits:
            entree = referentiels.get("codes_prescription", {}).get(pc)
            composants = (
                entree.get("composants_fusion") if isinstance(entree, dict) else None
            )
            if composants:
                errors.append(
                    f"[reference] patch {cible} : '{pc}' est une PC fusion "
                    f"({' + '.join(composants)}) — retirer le ou les composants "
                    f"voulus, la fusion disparaît d'elle-même"
                )
        paires = (
            list(remap.items())
            + [(pc, pc) for pc in ajouts]
            + [(pc, pc) for pc in retraits]
        )
        for src, dst in paires:
            for pc in (src, dst):
                if pc not in codes_pc:
                    errors.append(
                        f"[reference] patch {cible}"
                        f" : code_prescription '{pc}' inconnu dans le référentiel (DB)"
                    )
                elif _pc_declinaison_de(referentiels, pc):
                    errors.append(
                        f"[reference] patch {cible}"
                        f" : code_prescription '{pc}' est une déclinaison "
                        f"géographique — remapper entre PC de base, la "
                        f"déclinaison est choisie selon la géo (#147)"
                    )
    return errors


# ─── References SIG resolvables par le backend ──────────────────────────────


def _check_references_sig_supportees(
    arbre: dict, references_supportees: set[str]
) -> list[str]:
    """Signale les noeuds catalogue source=sig dont la reference n'est pas
    dans le set passe en parametre (= dataset/mapping non implementes
    cote backend). Permet de detecter au plus tot les trous d'integration
    plutot que de tomber sur une erreur runtime au milieu d'un parcours."""
    errors = []
    for obj in _walk_objects(arbre):
        if not isinstance(obj, dict):
            continue
        if obj.get("type_noeud") != "catalogue":
            continue
        if obj.get("source") != "sig":
            continue
        ref = obj.get("reference")
        if ref and ref not in references_supportees:
            errors.append(
                f"[sig] noeud '{obj.get('id')}' (champ='{obj.get('champ')}') : "
                f"reference SIG '{ref}' non supportee par le backend (dataset "
                f"manquant ou resolveur a ajouter dans catalogue_refs.CATALOGUE_RESOLVERS)"
            )
    return errors


# ─── Exhaustivite des branches booleennes ──────────────────────────────────


def _check_branches_booleennes_exhaustives(arbre: dict) -> list[str]:
    """Pour un noeud dont au moins une branche a `valeur: true` ou `valeur: false`,
    on attend que les deux valeurs booleennes soient couvertes.

    Cas typique : noeud catalogue source=sig avec champ booleen
    (`en_zone_vulnerable`, `parcelle_communique`, etc.) ou noeud formulaire
    niveau=complement (question oui/non). Supprimer la feuille `true` ou
    `false` laisse un sous-arbre incomplet -- l'utilisateur dont le champ
    prend l'autre valeur n'a pas de chemin.

    On ne contraint pas les noeuds dont les branches sont des slugs
    (type_0, colza, ...) : leur domaine n'est pas connu a coup sur depuis
    l'arbre seul.
    """
    errors = []
    racine = arbre.get("arbre", {}).get("noeud")
    if not isinstance(racine, dict):
        return errors
    for noeud in _walk_node(racine):
        if not isinstance(noeud, dict):
            continue
        if "branches" not in noeud:
            continue
        # Les noeuds catalogue_parametre routent par expression, pas par
        # valeur booleenne : leurs `valeur` (true/false/inconnu) ne sont que
        # de la tracabilite. L'exhaustivite y est assuree par les expressions
        # (ou leur absence => ParcoursError), pas par une paire true/false.
        if noeud.get("type_noeud") == "catalogue_parametre":
            continue
        branches = noeud.get("branches") or []
        valeurs = {b.get("valeur") for b in branches if isinstance(b, dict)}
        has_bool = True in valeurs or False in valeurs
        if not has_bool:
            continue
        manquantes = {True, False} - valeurs
        if manquantes:
            mqt = ", ".join(repr(v) for v in sorted(manquantes, key=str))
            errors.append(
                f"[exhaustivite] noeud '{noeud.get('id')}' "
                f"(champ='{noeud.get('champ')}') : branche(s) booleenne(s) "
                f"manquante(s) : {mqt}. Toutes les valeurs booleennes du "
                f"champ doivent etre couvertes."
            )
    return errors


# ─── Utilitaires ────────────────────────────────────────────────────────────


def _short_repr(obj: dict) -> str:
    return obj.get("id") or obj.get("valeur") or "(?)"


# ─── Avertissements non bloquants : QC redondantes (#620) ───────────────────


def _resume_texte(texte: str, n: int = 90) -> str:
    return texte if len(texte) <= n else texte[: n - 1].rstrip() + "…"


def _resume_valeurs(valeurs) -> str:
    return ", ".join(sorted(valeurs))


def avertissements_qc(
    arbre: dict, autres_arbres: list[tuple[str, dict]] | None = None
) -> list[str]:
    """Avertissements NON bloquants sur les questions complementaires (#620).

    La reponse a une QC est rangee sous son `champ` : c'est lui qui evite de
    reposer une question deja repondue, dans l'arbre et d'un arbre a l'autre
    de la cascade. On signale donc :
      - [qc_redondante] la meme question (texte affiche + reponses) posee
        sous plusieurs champs, dans l'arbre ou par rapport aux `autres_arbres`
        (liste de (nom, contenu), typiquement les autres arbres actifs) : elle
        sera reposee ;
      - [qc_valeurs] un meme champ dont les reponses possibles different selon
        les noeuds : une reponse donnee a un endroit peut ne correspondre a
        aucune branche ailleurs.
    Ne leve jamais : la validation bloquante reste `validate_arbre`.
    """
    from collections import defaultdict

    from envergo.nitrates.yaml_tree.qc_champs import collecter_qc

    avertissements: list[str] = []
    locales = collecter_qc(arbre)

    par_cle = defaultdict(list)
    for o in locales:
        par_cle[o.cle].append(o)
    for occs in par_cle.values():
        champs = sorted({o.champ for o in occs})
        if len(champs) < 2:
            continue
        detail = ", ".join(
            f"{c} ('{next(o.noeud_id for o in occs if o.champ == c)}')" for c in champs
        )
        avertissements.append(
            f"[qc_redondante] noeud '{occs[0].noeud_id}' : la question "
            f"« {_resume_texte(occs[0].texte)} » est posée sous {len(champs)} "
            f"champs différents ({detail}). La réponse sera redemandée : "
            f"utilisez un seul champ."
        )

    par_champ = defaultdict(lambda: defaultdict(list))
    for o in locales:
        par_champ[o.champ][o.valeurs].append(o)
    for champ, jeux in sorted(par_champ.items()):
        if len(jeux) < 2:
            continue
        detail = " / ".join(
            f"{_resume_valeurs(v)} ('{occs[0].noeud_id}')" for v, occs in jeux.items()
        )
        avertissements.append(
            f"[qc_valeurs] noeud '{next(iter(jeux.values()))[0].noeud_id}' : le "
            f"champ {champ} n'a pas les mêmes réponses selon les nœuds ({detail})."
        )

    # Entre arbres : un message par couple de champs (et non par arbre ni par
    # noeud), sinon une meme question dupliquee dans 4 arbres noie l'ecran.
    redondances: dict[tuple, tuple] = {}
    divergences: dict[str, tuple] = {}
    valeurs_locales: dict[str, set] = defaultdict(set)
    premiere: dict[str, object] = {}
    for o in locales:
        valeurs_locales[o.champ] |= o.valeurs
        premiere.setdefault(o.champ, o)
    for nom, contenu in autres_arbres or []:
        autres = collecter_qc(contenu, arbre=nom)
        champs_par_cle = defaultdict(set)
        valeurs_par_champ = defaultdict(set)
        for o in autres:
            champs_par_cle[o.cle].add(o.champ)
            valeurs_par_champ[o.champ].add(o.valeurs)
        for o in locales:
            for autre_champ in champs_par_cle.get(o.cle, set()) - {o.champ}:
                occ, arbres = redondances.setdefault((o.champ, autre_champ), (o, []))
                if nom not in arbres:
                    arbres.append(nom)
        # Reponses d'un champ qui n'existent que d'un cote : une reponse
        # donnee ici ne trouverait pas de branche la-bas (ou l'inverse).
        for champ, ici in valeurs_locales.items():
            la_bas: set = set()
            for v in valeurs_par_champ.get(champ, set()):
                la_bas |= v
            if la_bas and la_bas != ici:
                occ, details = divergences.setdefault(champ, (premiere[champ], {}))
                details[nom] = (ici - la_bas, la_bas - ici)
    par_champ_local: dict[str, tuple] = {}
    for (champ, autre_champ), (o, arbres) in sorted(redondances.items()):
        occ, autres = par_champ_local.setdefault(champ, (o, []))
        autres.append(f"{autre_champ} ({', '.join(f'« {n} »' for n in arbres)})")
    for champ, (o, autres) in par_champ_local.items():
        avertissements.append(
            f"[qc_redondante] noeud '{o.noeud_id}' : la question "
            f"« {_resume_texte(o.texte)} » (champ {champ}) existe déjà dans "
            f"d'autres arbres sous un autre champ : {' ; '.join(autres)}. La "
            f"réponse ne passera pas d'un arbre à l'autre : reprenez un de ces "
            f"champs (le plus utilisé de préférence)."
        )
    for champ, (o, details) in sorted(divergences.items()):
        parties = []
        for nom, (seulement_ici, seulement_la_bas) in details.items():
            bouts = []
            if seulement_ici:
                bouts.append(f"{_resume_valeurs(seulement_ici)} absent là-bas")
            if seulement_la_bas:
                bouts.append(f"{_resume_valeurs(seulement_la_bas)} absent ici")
            parties.append(f"« {nom} » : {', '.join(bouts)}")
        avertissements.append(
            f"[qc_valeurs] noeud '{o.noeud_id}' : le champ {champ} n'a pas les "
            f"mêmes réponses que dans d'autres arbres ({' ; '.join(parties)}). "
            f"Une réponse donnée d'un côté peut ne correspondre à aucune branche "
            f"de l'autre."
        )
    return avertissements

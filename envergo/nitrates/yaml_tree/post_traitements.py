"""Post-traitements de l'arbre de décision (carte #703).

Un arbre régional (PAR / ZAR) surcharge le PAN branche par branche. Certaines
règles ne tiennent pas dans ce modèle : elles valent « quelle que soit la
branche culturale » (ex. une prescription régionale attachée à un fertilisant,
toutes cultures confondues). Les recopier dans chaque branche obligerait à
dupliquer les feuilles du PAN et leurs questions.

Par défaut une surcharge régionale s'écrit dans l'arbre, feuille par feuille.
Ce bloc est réservé aux dispositions vraiment transverses.

Un bloc racine `post_traitements` porte ces règles transverses. Elles sont
appliquées APRÈS la cascade, sur la feuille finale, quel que soit l'arbre qui
l'a produite :

    post_traitements:
      - id: pt_exemple_fertilisant
        libelle: Prescription régionale pour un fertilisant, toutes cultures
        si: "sous_fertilisant == 'fraction_liquide_digestat_methanisation'"
        poids: 10                       # optionnel, 10 par défaut
        source_juridique: "Arrêté préfectoral régional, article à citer"
        ajouter_pc: [pc_exemple_region]
      - id: pt_exemple_periodes
        si: "occupation_sol == 'culture_principale' and sous_fertilisant == '…'"
        remplacer_pc: {pc12: pc_12_cine_aura}
        periodes:
          - {du: "01/02", au: "28/02", regime: interdiction}

Portée : celle de l'arbre qui déclare la règle. Les règles de TOUS les arbres
actifs pour la parcelle s'appliquent (PAN, puis PAR, puis ZAR), même si
l'arbre n'a aucune branche pour le cas simulé et que la feuille vient d'un
arbre moins spécifique.

Ordre : arbre le moins spécifique d'abord, puis `poids` croissant, puis ordre
de déclaration. La dernière règle appliquée a le dernier mot.

Condition `si` : expression Python évaluée dans le même bac à sable que les
nœuds `catalogue_parametre` (cf. expression.py), sur le contexte final du
parcours (réponses du formulaire, zonages résolus sur le chemin) enrichi de
`en_zar`, `region_code`, `regle_id` et `regle_type`. Un nom absent vaut None ;
un nom qui correspond à une référence de catalogue SIG est résolu à la demande.
Une réponse Oui / Non vaut True / False (`fertirrigation == True`).

Actions :
  - `remplacer_pc` : {code présent: code de remplacement} (mode patch) ;
  - `ajouter_pc`   : codes ajoutés à la feuille (sans doublon) ;
  - `periodes`     : périodes posées sur le calendrier de la feuille (`du`,
    `au`, `regime`, et pour une borne sur une date saisie : `inputs_requis`,
    bornes sur événement, `condition`).

Superposition des périodes : un post-traitement SURCHARGE, sans arbitrage de
sévérité. Sur les jours qu'elle couvre, la période posée remplace ce que le
calendrier disait ; le reste du calendrier est conservé (la période existante
est coupée aux dates de la période posée). Entre deux post-traitements, le
dernier appliqué a le dernier mot.
  - feuille à dates fixes + périodes à dates fixes : le calendrier est
    recalculé jour par jour et réécrit en périodes disjointes ;
  - feuille calculatrice, ou période posée sur une date saisie (la feuille
    devient alors une calculatrice `calendrier_dynamique_couvert`) : les
    périodes posées portent la clé `surcharge` (id de la règle) ; le calendrier
    dynamique les peint en dernier, par-dessus ses périodes principales et ses
    masques ;
  - feuille à bornes phénologiques : périodes à dates fixes ajoutées en fin de
    liste (peintes par-dessus, sauf le régime `libre`), périodes sur date
    saisie ignorées.

Origine : `res.origines` garde, pour chaque période et chaque PC de la feuille
finale, d'où elle vient (feuille de quel arbre, ou quel post-traitement). Le
panneau de debug du simulateur l'affiche.

Les PC ajoutées ou remplacées sont des PC de base : la fusion et la
déclinaison géographique (#147) passent après.
"""

from __future__ import annotations

import ast
import re

from envergo.nitrates.yaml_tree.expression import evaluer_expression, valider_expression
from envergo.nitrates.yaml_tree.parcours import (
    CLE_AFFICHAGE_PC_PERIODE,
    CLE_PC_PERIODE,
    Resultat,
    avec_codes_periode,
    codes_prescription_periode,
)

CLE_RACINE = "post_traitements"
POIDS_DEFAUT = 10
COMPOSANT_DYNAMIQUE = "calendrier_dynamique_couvert"
COMPOSANTS_LEGACY = {"luzerne_post_coupe", "fenetre_epandage"}

CLES_ACTIONS = ("remplacer_pc", "ajouter_pc", "periodes")
CLES_REGLE = {
    "id",
    "libelle",
    "si",
    "poids",
    "source_juridique",
    "inputs_requis",
    *CLES_ACTIONS,
}
CLES_PERIODE = {"du", "au", "regime", "condition"}
# Clé posée par le moteur (jamais saisie) sur une période de post-traitement
# d'un calendrier dynamique : le calendrier la peint en dernier.
CLE_SURCHARGE = "surcharge"
REGIMES_PERIODE = (
    "interdiction",
    "plafonnement",
    "autorisation_sous_condition",
    "libre",
)
# Types de feuille sur lesquels aucun post-traitement ne s'applique : hors
# zone vulnérable, la réglementation ne s'applique pas.
TYPES_EXCLUS = {"non_applicable"}

STATUT_APPLIQUEE = "appliquee"
STATUT_NON_DECLENCHEE = "non_declenchee"
STATUT_SANS_EFFET = "sans_effet"

_ID_RE = re.compile(r"^pt_[a-z0-9_]+$")
_DATE_RE = re.compile(r"^(\d{2})/(\d{2})$")
_JOURS_MOIS = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
_TOTAL_JOURS = 365
# Année agricole : jour 0 = 1er juillet (comme le calendrier du simulateur).
_DECALAGE_AGRICOLE = sum(_JOURS_MOIS[:6])
_PLEINE_ANNEE = ("01/07", "30/06")


# ─── Dates ───────────────────────────────────────────────────────────────


def _est_date_fixe(val) -> bool:
    return isinstance(val, str) and bool(_DATE_RE.match(val))


def _date_valide(val) -> bool:
    m = _DATE_RE.match(val) if isinstance(val, str) else None
    if not m:
        return False
    jour, mois = int(m.group(1)), int(m.group(2))
    if not 1 <= mois <= 12:
        return False
    # 29/02 toléré, comme partout dans la grammaire (ramené au 28/02).
    return 1 <= jour <= (29 if mois == 2 else _JOURS_MOIS[mois - 1])


def _jour_agricole(jjmm: str) -> int:
    m = _DATE_RE.match(jjmm)
    jour, mois = int(m.group(1)), int(m.group(2))
    jour = min(jour, _JOURS_MOIS[mois - 1])
    civil = sum(_JOURS_MOIS[: mois - 1]) + jour - 1
    return (civil - _DECALAGE_AGRICOLE) % _TOTAL_JOURS


def _jjmm(jour_agricole: int) -> str:
    civil = (jour_agricole + _DECALAGE_AGRICOLE) % _TOTAL_JOURS
    for mois, nb in enumerate(_JOURS_MOIS, start=1):
        if civil < nb:
            return f"{civil + 1:02d}/{mois:02d}"
        civil -= nb
    raise ValueError(jour_agricole)  # pragma: no cover (inatteignable)


def _jours_de(periode: dict) -> list[int]:
    """Jours agricoles couverts par une période à dates fixes (bornes
    incluses, passage du 30 juin au 1er juillet géré)."""
    debut, fin = _jour_agricole(periode["du"]), _jour_agricole(periode["au"])
    if debut <= fin:
        return list(range(debut, fin + 1))
    return list(range(debut, _TOTAL_JOURS)) + list(range(0, fin + 1))


# ─── Lecture du bloc ─────────────────────────────────────────────────────


def _liste_codes(valeur) -> list[str]:
    if isinstance(valeur, str):
        return [valeur] if valeur else []
    if isinstance(valeur, (list, tuple)):
        return [c for c in valeur if isinstance(c, str) and c]
    return []


def _poids(regle: dict) -> int:
    poids = regle.get("poids")
    if isinstance(poids, int) and not isinstance(poids, bool):
        return poids
    return POIDS_DEFAUT


def regles_post_traitement(arbre: dict) -> list[dict]:
    """Règles du bloc racine, dans l'ordre d'application au sein de l'arbre
    (poids croissant, puis ordre de déclaration). Tolérant : une règle mal
    formée est ignorée, le validateur la signale à l'enregistrement."""
    bloc = (arbre or {}).get(CLE_RACINE)
    if not isinstance(bloc, list):
        return []
    regles = [
        r
        for r in bloc
        if isinstance(r, dict)
        and isinstance(r.get("id"), str)
        and isinstance(r.get("si"), str)
    ]
    return sorted(regles, key=_poids)


def est_dynamique(regle: dict) -> bool:
    """La règle a besoin du calendrier dynamique : inputs déclarés, borne sur
    événement ou condition de période."""
    if regle.get("inputs_requis"):
        return True
    for p in regle.get("periodes") or []:
        if not isinstance(p, dict):
            continue
        if p.get("condition") is not None:
            return True
        if not (_est_date_fixe(p.get("du")) and _est_date_fixe(p.get("au"))):
            return True
    return False


# ─── Validation ──────────────────────────────────────────────────────────


def valider_post_traitements(arbre: dict, referentiels: dict | None = None) -> list:
    """Erreurs du bloc racine `post_traitements` (liste vide si absent ou OK).

    `referentiels` (optionnel) : s'il porte `codes_prescription`, les codes
    cités doivent exister et être des PC de base (pas une déclinaison
    géographique, cf. #147)."""
    bloc = (arbre or {}).get(CLE_RACINE)
    if bloc is None:
        return []
    pfx = f"[{CLE_RACINE}]"
    if not isinstance(bloc, list):
        return [f"{pfx} doit être une liste de règles {{id, si, actions}}."]
    codes_connus = None
    if referentiels and isinstance(referentiels.get("codes_prescription"), dict):
        codes_connus = referentiels["codes_prescription"]

    errors: list[str] = []
    ids_vus: set[str] = set()
    for n, regle in enumerate(bloc, start=1):
        if not isinstance(regle, dict):
            errors.append(f"{pfx} règle #{n} : doit être un objet.")
            continue
        rid = regle.get("id")
        if not isinstance(rid, str) or not _ID_RE.match(rid):
            errors.append(
                f"{pfx} règle #{n} : `id` obligatoire au format pt_<snake_case> "
                f"(reçu {rid!r})."
            )
            nom = f"règle #{n}"
        else:
            nom = f"règle '{rid}'"
            if rid in ids_vus:
                errors.append(f"{pfx} {nom} : id en doublon.")
            ids_vus.add(rid)

        inconnues = sorted(
            k for k in regle if k not in CLES_REGLE and not str(k).startswith("_")
        )
        if inconnues:
            errors.append(
                f"{pfx} {nom} : clés inconnues {inconnues} "
                f"(attendu : {sorted(CLES_REGLE)})."
            )

        condition = regle.get("si")
        if not isinstance(condition, str):
            errors.append(
                f"{pfx} {nom} : `si` obligatoire (expression Python entre "
                f'guillemets, "True" pour une règle sans condition).'
            )
        else:
            err = valider_expression(condition)
            if err:
                errors.append(f"{pfx} {nom} : `si` : {err}")

        poids = regle.get("poids")
        if poids is not None and (
            not isinstance(poids, int) or isinstance(poids, bool) or poids < 0
        ):
            errors.append(
                f"{pfx} {nom} : `poids` doit être un entier positif (reçu {poids!r})."
            )

        for cle in ("libelle", "source_juridique"):
            val = regle.get(cle)
            if val is not None and not isinstance(val, str):
                errors.append(f"{pfx} {nom} : `{cle}` doit être un texte.")

        if not any(regle.get(c) for c in CLES_ACTIONS):
            errors.append(
                f"{pfx} {nom} : au moins une action attendue parmi "
                f"{list(CLES_ACTIONS)}."
            )

        errors.extend(_erreurs_pc(regle, nom, pfx, codes_connus))
        errors.extend(_erreurs_periodes(regle, nom, pfx))
    return errors


def _erreur_reference_pc(code: str, codes_connus: dict | None) -> str | None:
    if codes_connus is None:
        return None
    if code not in codes_connus:
        return f"code_prescription '{code}' inconnu dans le référentiel (DB)"
    entree = codes_connus.get(code)
    base = entree.get("variante_de") if isinstance(entree, dict) else None
    if base:
        return (
            f"code_prescription '{code}' est une déclinaison géographique de "
            f"'{base}' : citer la PC de base, la déclinaison est choisie selon "
            f"la géo (#147)"
        )
    return None


def _erreurs_pc(regle: dict, nom: str, pfx: str, codes_connus) -> list[str]:
    errors: list[str] = []
    ajout = regle.get("ajouter_pc")
    if ajout is not None:
        codes = _liste_codes(ajout)
        brut = [ajout] if isinstance(ajout, str) else ajout
        if not codes or not isinstance(brut, list) or len(codes) != len(brut):
            errors.append(
                f"{pfx} {nom} : `ajouter_pc` doit être un code ou une liste non "
                f"vide de codes (reçu {ajout!r})."
            )
        if len(set(codes)) != len(codes):
            errors.append(f"{pfx} {nom} : `ajouter_pc` contient un doublon.")
        for code in dict.fromkeys(codes):
            err = _erreur_reference_pc(code, codes_connus)
            if err:
                errors.append(f"{pfx} {nom} : `ajouter_pc` : {err}")

    remap = regle.get("remplacer_pc")
    if remap is not None:
        if (
            not isinstance(remap, dict)
            or not remap
            or not all(
                isinstance(k, str) and k and isinstance(v, str) and v
                for k, v in remap.items()
            )
        ):
            errors.append(
                f"{pfx} {nom} : `remplacer_pc` doit être un dictionnaire non "
                f"vide {{code présent: code de remplacement}} (reçu {remap!r})."
            )
        else:
            for source, cible in remap.items():
                if source == cible:
                    errors.append(
                        f"{pfx} {nom} : `remplacer_pc` remplace '{source}' par "
                        f"lui-même."
                    )
                for code in (source, cible):
                    err = _erreur_reference_pc(code, codes_connus)
                    if err:
                        errors.append(f"{pfx} {nom} : `remplacer_pc` : {err}")
    return errors


def _erreurs_periodes(regle: dict, nom: str, pfx: str) -> list[str]:
    errors: list[str] = []
    periodes = regle.get("periodes")
    inputs = regle.get("inputs_requis")
    if periodes is None:
        if inputs is not None:
            errors.append(
                f"{pfx} {nom} : `inputs_requis` n'a de sens qu'avec `periodes`."
            )
        return errors
    if not isinstance(periodes, list) or not periodes:
        return [f"{pfx} {nom} : `periodes` doit être une liste non vide."]

    structure_ok = True
    for i, p in enumerate(periodes, start=1):
        if not isinstance(p, dict):
            errors.append(f"{pfx} {nom} période #{i} : doit être un objet.")
            structure_ok = False
            continue
        inconnues = sorted(
            k for k in p if k not in CLES_PERIODE and not str(k).startswith("_")
        )
        if "masque" in inconnues:
            errors.append(
                f"{pfx} {nom} période #{i} : `masque` n'existe pas dans un "
                f"post-traitement, la période posée remplace toujours ce "
                f"qu'elle recouvre."
            )
            inconnues.remove("masque")
        if inconnues:
            errors.append(f"{pfx} {nom} période #{i} : clés inconnues {inconnues}.")
        for borne in ("du", "au"):
            if not isinstance(p.get(borne), str) or not p.get(borne):
                errors.append(f"{pfx} {nom} période #{i} : `{borne}` obligatoire.")
                structure_ok = False
        regime = p.get("regime")
        if regime not in REGIMES_PERIODE:
            # Obligatoire ici (facultatif dans une feuille, où il hérite du
            # type) : une règle transverse ne connaît pas le type de la
            # feuille sur laquelle elle tombera.
            errors.append(
                f"{pfx} {nom} période #{i} : `regime` obligatoire, parmi "
                f"{list(REGIMES_PERIODE)} (reçu {regime!r})."
            )
    if inputs is not None and not isinstance(inputs, list):
        errors.append(f"{pfx} {nom} : `inputs_requis` doit être une liste.")
        structure_ok = False
    if not structure_ok:
        return errors

    if est_dynamique(regle):
        # Périodes sur événement : exactement la grammaire des feuilles
        # calculatrice, validée par le même contrôle (import tardif : le
        # validateur importe ce module).
        from envergo.nitrates.yaml_tree.validator import _check_calculatrice

        feuille = {
            "id": regle.get("id") or "?",
            "type": "calculatrice",
            "composant": COMPOSANT_DYNAMIQUE,
            "inputs_requis": inputs,
            "periodes": periodes,
        }
        for err in _check_calculatrice({"plafonnements": [{"regle": feuille}]}):
            detail = re.sub(r"^\[calculatrice\] regle '[^']*' ?:? ?", "", err)
            errors.append(f"{pfx} {nom} (périodes sur événement) : {detail}")
    else:
        for i, p in enumerate(periodes, start=1):
            for borne in ("du", "au"):
                if not _date_valide(p[borne]):
                    errors.append(
                        f"{pfx} {nom} période #{i} : `{borne}` {p[borne]!r} n'est "
                        f"pas une date JJ/MM valide."
                    )
    return errors


# ─── Application ─────────────────────────────────────────────────────────


def _noms_expression(expression: str) -> set[str]:
    try:
        arbre = ast.parse(expression, mode="eval")
    except SyntaxError:
        return set()
    return {n.id for n in ast.walk(arbre) if isinstance(n, ast.Name)}


def _reponse(valeur):
    """Une réponse Oui / Non arrive en texte depuis l'URL du simulateur
    ('True' / 'False') et en booléen depuis la matrice : dans une condition,
    elle vaut toujours True / False."""
    if isinstance(valeur, str) and valeur.strip().lower() in ("true", "false"):
        return valeur.strip().lower() == "true"
    return valeur


def _origine_periode(p: dict, origine: dict) -> dict:
    entree = {"du": p.get("du"), "au": p.get("au"), "regime": p.get("regime")}
    if p.get("condition"):
        entree["condition"] = p["condition"]
    # Prescriptions propres à la période (#729) : elles la suivent.
    codes = codes_prescription_periode(p)
    if codes:
        entree[CLE_PC_PERIODE] = codes
        # ... avec leur mode d'affichage (#755)
        if p.get(CLE_AFFICHAGE_PC_PERIODE):
            entree[CLE_AFFICHAGE_PC_PERIODE] = p[CLE_AFFICHAGE_PC_PERIODE]
    return {**entree, **origine}


def appliquer_post_traitements(
    res: Resultat,
    arbres,
    contexte: dict,
    variables: dict | None = None,
    resoudre_nom=None,
    arbre_feuille: str | None = None,
) -> list[dict]:
    """Applique à la feuille `res` (modifiée en place) les post-traitements
    de tous les `arbres` actifs pour la parcelle. Retourne la trace des règles
    examinées (panneau de debug, tests).

    `arbres` : candidats de la cascade (`ArbreCandidat` : contenu, name, scope,
    weight), dans n'importe quel ordre.
    `contexte` : contexte final du parcours.
    `variables` : variables du moteur (`en_zar`, `region_code`) ; elles
    priment sur le contexte, qui reprend la query string.
    `resoudre_nom` (optionnel) : callback nom -> valeur pour les noms de
    l'expression absents du contexte (références de catalogue SIG) ; None si
    le nom n'est pas résolvable.
    `arbre_feuille` (optionnel) : nom de l'arbre qui a produit la feuille,
    pour l'origine des périodes et des PC.

    `res.origines` est renseigné dans tous les cas : d'où vient chaque période
    et chaque PC de la feuille finale. Les périodes et inputs de la feuille
    sont recopiés avant toute modification : `res` partage ses listes avec le
    contenu de l'arbre.
    """
    if res is None:
        return []
    feuille = {"source": "feuille", "id": res.regle_id, "arbre": arbre_feuille or ""}
    res.origines = {
        "periodes": [_origine_periode(p, feuille) for p in _periodes_explicites(res)],
        "codes_prescription": [{"code": c, **feuille} for c in res.codes_prescription],
    }
    if res.a_completer or res.type in TYPES_EXCLUS:
        return []
    candidats = sorted(arbres or [], key=lambda a: getattr(a, "weight", 0) or 0)
    plan = [
        (arbre, regle)
        for arbre in candidats
        for regle in regles_post_traitement(getattr(arbre, "contenu", None))
    ]
    if not plan:
        return []

    scope = {cle: _reponse(valeur) for cle, valeur in (contexte or {}).items()}
    scope.update(variables or {})
    scope["regle_id"] = res.regle_id
    scope["regle_type"] = res.type
    non_resolus: set[str] = set()

    trace: list[dict] = []
    for arbre, regle in plan:
        entree = {
            "id": regle["id"],
            "libelle": regle.get("libelle") or "",
            "arbre": getattr(arbre, "name", ""),
            "arbre_pk": getattr(arbre, "pk", None),
            "scope": getattr(arbre, "scope", ""),
            "poids": _poids(regle),
            "si": regle["si"],
            "effets": [],
        }
        trace.append(entree)
        if resoudre_nom is not None:
            for nom in _noms_expression(regle["si"]) - set(scope) - non_resolus:
                valeur = resoudre_nom(nom)
                if valeur is None:
                    non_resolus.add(nom)
                else:
                    scope[nom] = valeur
        if not evaluer_expression(regle["si"], scope):
            entree["statut"] = STATUT_NON_DECLENCHEE
            continue
        effets = entree["effets"]
        origine = {
            "source": "post_traitement",
            "id": regle["id"],
            "arbre": entree["arbre"],
        }
        _remplacer_pc(res, regle.get("remplacer_pc"), effets, origine)
        _ajouter_pc(res, regle.get("ajouter_pc"), effets, origine)
        if regle.get("periodes"):
            _superposer(res, regle, effets, origine)
        entree["statut"] = STATUT_APPLIQUEE if effets else STATUT_SANS_EFFET
    return trace


def _remplacer_pc_periodes(res: Resultat, remap: dict, effets: list[str]) -> None:
    """Même remplacement sur les prescriptions posées sur une période (#729)."""
    if not res.codes_prescription_periodes:
        return

    def remplacer(p):
        codes = codes_prescription_periode(p)
        if not isinstance(p, dict) or not codes:
            return p
        nouveaux: list[str] = []
        for code in codes:
            cible = remap.get(code, code)
            if cible not in nouveaux:
                nouveaux.append(cible)
        return avec_codes_periode(p, nouveaux)

    for code in res.codes_prescription_periodes:
        if remap.get(code, code) != code:
            effets.append(f"PC remplacée sur une période : {code} → {remap[code]}")
    res.periodes = [remplacer(p) for p in res.periodes or []]
    res.origines["periodes"] = [remplacer(o) for o in res.origines["periodes"]]


def _remplacer_pc(res: Resultat, remap, effets: list[str], origine: dict) -> None:
    if not isinstance(remap, dict):
        return
    _remplacer_pc_periodes(res, remap, effets)
    if not res.codes_prescription:
        return
    provenance = {o["code"]: o for o in res.origines["codes_prescription"]}
    nouveaux: list[str] = []
    for code in res.codes_prescription:
        cible = remap.get(code, code)
        if cible != code:
            effets.append(f"PC remplacée : {code} → {cible}")
            provenance.setdefault(cible, {"code": cible, "remplace": code, **origine})
        if cible not in nouveaux:
            nouveaux.append(cible)
    res.codes_prescription = nouveaux
    res.origines["codes_prescription"] = [provenance[c] for c in nouveaux]


def _ajouter_pc(res: Resultat, ajout, effets: list[str], origine: dict) -> None:
    codes = list(res.codes_prescription)
    for code in _liste_codes(ajout):
        if code not in codes:
            codes.append(code)
            effets.append(f"PC ajoutée : {code}")
            res.origines["codes_prescription"].append({"code": code, **origine})
    res.codes_prescription = codes


def _periodes_explicites(res: Resultat) -> list[dict]:
    """Périodes de la feuille, recopiées, chacune avec son régime explicite.
    Une feuille sans période vaut pour toute l'année dans le régime de son
    type (même synthèse que le calendrier statique)."""
    periodes = [dict(p) for p in (res.periodes or []) if isinstance(p, dict)]
    if not periodes and res.type in (
        "interdiction",
        "autorisation_sous_condition",
        "plafonnement",
    ):
        return [{"du": _PLEINE_ANNEE[0], "au": _PLEINE_ANNEE[1], "regime": res.type}]
    for p in periodes:
        if not p.get("regime") and res.type in REGIMES_PERIODE:
            p["regime"] = res.type
    return periodes


def _segments(jours: list, garder) -> list[tuple[int, int, object]]:
    """Regroupe les jours contigus de même valeur en (début, fin, valeur). Un
    segment à cheval sur le 30 juin / 1er juillet reste d'un seul tenant."""
    segments: list[list] = []
    for j, valeur in enumerate(jours):
        if not garder(valeur):
            continue
        if segments and segments[-1][1] == j - 1 and segments[-1][2] == valeur:
            segments[-1][1] = j
        else:
            segments.append([j, j, valeur])
    if (
        len(segments) > 1
        and segments[0][0] == 0
        and segments[-1][1] == _TOTAL_JOURS - 1
        and segments[0][2] == segments[-1][2]
    ):
        segments[-1][1] = segments[0][1]
        segments.pop(0)
    return [(debut, fin, valeur) for debut, fin, valeur in segments]


def _aplatir(periodes: list[dict]) -> tuple[list[dict], list[dict]]:
    """Périodes à dates fixes, chacune avec son origine (`source`, `id`,
    `arbre`), peintes dans l'ordre de la liste : la dernière remplace ce
    qu'elle recouvre, la précédente est coupée aux dates de la suivante.

    Retourne (calendrier, origines) :
      - calendrier : périodes disjointes par régime. Le régime `libre` n'est
        pas réémis, un jour sans période est un jour autorisé ;
      - origines : le même calendrier découpé par (régime, origine). Une
        période `libre` n'y figure que si un post-traitement l'a posée."""
    jours: list = [None] * _TOTAL_JOURS
    sources: list[dict] = []
    for p in periodes:
        origine = {k: p.get(k, "") for k in ("source", "id", "arbre")}
        if origine not in sources:
            sources.append(origine)
        # Les prescriptions propres à une période (#729) la suivent : deux
        # morceaux de même régime mais de prescriptions différentes restent
        # deux périodes.
        # Le mode d'affichage (#755) voyage avec les codes : (codes, mode).
        codes = (
            tuple(codes_prescription_periode(p)),
            p.get(CLE_AFFICHAGE_PC_PERIODE) or "",
        )
        if not codes[0]:
            codes = ((), "")
        marque = (p.get("regime"), sources.index(origine), codes)
        for j in _jours_de(p):
            jours[j] = marque

    def regime(marque):
        return (marque[0], marque[2]) if marque else None

    def avec_codes(periode: dict, codes: tuple) -> dict:
        liste, mode = codes
        if not liste:
            return periode
        periode = {**periode, CLE_PC_PERIODE: list(liste)}
        if mode:
            periode[CLE_AFFICHAGE_PC_PERIODE] = mode
        return periode

    calendrier = [
        avec_codes(
            {"du": _jjmm(debut), "au": _jjmm(fin), "regime": valeur[0]}, valeur[1]
        )
        for debut, fin, valeur in _segments(
            [regime(m) for m in jours],
            lambda r: r is not None and r[0] not in (None, "libre"),
        )
    ]

    def trace(marque) -> bool:
        if not marque or marque[0] is None:
            return False
        return marque[0] != "libre" or sources[marque[1]]["source"] == "post_traitement"

    origines = [
        avec_codes(
            {
                "du": _jjmm(debut),
                "au": _jjmm(fin),
                "regime": marque[0],
                **sources[marque[1]],
            },
            marque[2],
        )
        for debut, fin, marque in _segments(jours, trace)
    ]
    return calendrier, origines


def _retyper(res: Resultat) -> None:
    """Type d'une feuille à calendrier statique d'après ses périodes : le
    régime unique, sinon `mixte`."""
    regimes = {p.get("regime") for p in res.periodes or [] if p.get("regime")}
    if not regimes:
        res.type = "libre"
    elif len(regimes) == 1:
        res.type = next(iter(regimes))
    else:
        res.type = "mixte"


def _fusionner_inputs(existants, ajoutes) -> list:
    inputs = [dict(i) if isinstance(i, dict) else i for i in (existants or [])]
    connus = {i.get("id") for i in inputs if isinstance(i, dict)}
    for inp in ajoutes or []:
        if isinstance(inp, dict) and inp.get("id") not in connus:
            inputs.append(dict(inp))
            connus.add(inp.get("id"))
    return inputs


def _superposer(res: Resultat, regle: dict, effets: list[str], origine: dict) -> None:
    posees = [dict(p) for p in regle["periodes"] if isinstance(p, dict)]
    dynamique = est_dynamique(regle)
    traces = [_origine_periode(p, origine) for p in posees]
    # Sur un calendrier dynamique, la période posée est peinte en dernier.
    surcharges = [{**p, CLE_SURCHARGE: regle["id"]} for p in posees]

    def noter(suffixe: str = "") -> None:
        for p in posees:
            effets.append(f"période posée : {_periode_lisible(p)}{suffixe}")

    if res.type == "calculatrice":
        if res.composant in COMPOSANTS_LEGACY:
            effets.append(
                f"périodes ignorées : composant « {res.composant} » sans "
                f"grammaire de périodes"
            )
            return
        res.periodes = [dict(p) for p in (res.periodes or [])] + surcharges
        res.inputs_requis = _fusionner_inputs(
            res.inputs_requis, regle.get("inputs_requis")
        )
        res.origines["periodes"] += traces
        noter(" (par-dessus le calendrier dynamique)")
        return

    base = _periodes_explicites(res)
    base_fixe = all(
        _est_date_fixe(p.get("du")) and _est_date_fixe(p.get("au")) for p in base
    )

    if dynamique:
        if not base_fixe:
            effets.append(
                "périodes ignorées : la feuille a des bornes phénologiques, elle "
                "ne peut pas devenir un calendrier dynamique"
            )
            return
        res.periodes = base + surcharges
        res.inputs_requis = _fusionner_inputs(None, regle.get("inputs_requis"))
        res.composant = COMPOSANT_DYNAMIQUE
        res.type = "calculatrice"
        res.origines["periodes"] += traces
        effets.append("feuille convertie en calendrier dynamique")
        noter()
        return

    if base_fixe:
        # `res.origines["periodes"]` décrit le calendrier courant période par
        # période : c'est lui qu'on repeint, pour garder l'origine de chaque
        # morceau.
        res.periodes, res.origines["periodes"] = _aplatir(
            res.origines["periodes"] + traces
        )
        noter()
    else:
        visibles = [p for p in posees if p.get("regime") != "libre"]
        res.periodes = base + visibles
        res.origines["periodes"] += [_origine_periode(p, origine) for p in visibles]
        for p in posees:
            if p.get("regime") == "libre":
                effets.append(
                    f"période ignorée : {_periode_lisible(p)} (une période libre "
                    f"ne s'applique pas à une feuille à bornes phénologiques)"
                )
            else:
                effets.append(
                    f"période posée : {_periode_lisible(p)} (par-dessus, feuille "
                    f"à bornes phénologiques)"
                )
    _retyper(res)


# ─── Lecture d'une période ───────────────────────────────────────────────


def _periode_lisible(p: dict) -> str:
    texte = f"{p.get('regime')} du {p.get('du')} au {p.get('au')}"
    if p.get("condition"):
        texte += f" si {p['condition']}"
    return texte

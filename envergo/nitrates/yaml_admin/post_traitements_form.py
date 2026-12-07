"""Éditeur des post-traitements (#703).

Trois services pour le formulaire d'une règle :
  - `regle_depuis_post` : la règle telle que saisie dans le formulaire ;
  - `catalogue_variables` : les paramètres utilisables dans une condition
    `si`, avec leurs valeurs possibles (aide à la rédaction) ;
  - `analyser_condition` : syntaxe, paramètres et valeurs inconnus, lecture en
    français de la condition saisie.
"""

from __future__ import annotations

import ast
import difflib
import re
import unicodedata

from envergo.nitrates.yaml_admin.catalogue_refs import CATALOGUE_RESOLVERS
from envergo.nitrates.yaml_tree.expression import valider_expression
from envergo.nitrates.yaml_tree.post_traitements import (
    CLE_RACINE,
    POIDS_DEFAUT,
    REGIMES_PERIODE,
    regles_post_traitement,
)
from envergo.nitrates.yaml_tree.qc_champs import iter_noeuds

REGIMES_LIBELLES = {
    "interdiction": "Interdiction",
    "autorisation_sous_condition": "Autorisation sous condition",
    "plafonnement": "Plafonnement",
    "libre": "Épandage libre",
}
REGIMES = [(r, REGIMES_LIBELLES[r]) for r in REGIMES_PERIODE]

TYPES_FEUILLE = [
    ("interdiction", "Interdiction"),
    ("autorisation_sous_condition", "Autorisation sous condition"),
    ("plafonnement", "Plafonnement"),
    ("libre", "Épandage libre"),
    ("mixte", "Calendrier mixte"),
    ("calculatrice", "Calendrier dynamique"),
]

_VRAI_FAUX = {"true": True, "false": False}
_CHAMPS_INPUT = ("id", "label", "label_court", "placeholder", "min", "max")


# ─── Lecture du formulaire ───────────────────────────────────────────────


def id_depuis_libelle(libelle: str, ids_pris=()) -> str:
    """Identifiant `pt_…` dérivé du libellé, unique parmi `ids_pris`."""
    ascii_ = (
        unicodedata.normalize("NFKD", libelle or "")
        .encode("ascii", "ignore")
        .decode("ascii")
    )
    base = re.sub(r"[^a-z0-9]+", "_", ascii_.lower()).strip("_")[:48].strip("_")
    base = f"pt_{base or 'regle'}"
    candidat, n = base, 2
    while candidat in ids_pris:
        candidat = f"{base}_{n}"
        n += 1
    return candidat


def _indices(post, prefixe: str) -> list[int]:
    indices = set()
    for cle in post.keys():
        m = re.match(rf"^{prefixe}-(\d+)-", cle)
        if m:
            indices.add(int(m.group(1)))
    return sorted(indices)


def _texte(post, cle: str) -> str:
    return (post.get(cle) or "").strip()


def regle_depuis_post(post, ids_pris=()) -> tuple[dict, list[str]]:
    """Règle saisie dans le formulaire + erreurs de saisie (le reste est
    contrôlé par le validateur de la grammaire).

    Champs : id, libelle, si, poids, source_juridique, ajouter_pc (répété),
    remplacer-N-de / -par, periodes-N-du / -au / -regime / -condition,
    inputs-N-id / -label / -label_court / -placeholder / -min / -max.
    Une ligne entièrement vide est ignorée."""
    erreurs: list[str] = []
    regle: dict = {}

    libelle = _texte(post, "libelle")
    rid = _texte(post, "id") or id_depuis_libelle(libelle, ids_pris)
    regle["id"] = rid
    if libelle:
        regle["libelle"] = libelle
    regle["si"] = _texte(post, "si")
    if not regle["si"]:
        erreurs.append(
            "La condition est obligatoire. Pour une règle qui s'applique à toutes "
            "les situations, cliquez sur « toujours »."
        )

    poids = _texte(post, "poids")
    if poids:
        try:
            valeur = int(poids)
        except ValueError:
            erreurs.append(f"Le poids doit être un nombre entier (reçu « {poids} »).")
        else:
            if valeur != POIDS_DEFAUT:
                regle["poids"] = valeur

    source = _texte(post, "source_juridique")
    if source:
        regle["source_juridique"] = source

    remplacements: dict = {}
    for i in _indices(post, "remplacer"):
        de, par = _texte(post, f"remplacer-{i}-de"), _texte(post, f"remplacer-{i}-par")
        if not de and not par:
            continue
        if not de or not par:
            erreurs.append(
                "Remplacement de PC incomplet : choisir la PC à remplacer et "
                "celle qui la remplace."
            )
            continue
        remplacements[de] = par
    if remplacements:
        regle["remplacer_pc"] = remplacements

    getlist = getattr(post, "getlist", None)
    ajouts = getlist("ajouter_pc") if getlist else [post.get("ajouter_pc", "")]
    ajouts = list(dict.fromkeys(c.strip() for c in ajouts if c and c.strip()))
    if ajouts:
        regle["ajouter_pc"] = ajouts

    inputs = []
    for i in _indices(post, "inputs"):
        entree = {c: _texte(post, f"inputs-{i}-{c}") for c in _CHAMPS_INPUT}
        entree = {c: v for c, v in entree.items() if v}
        if not entree:
            continue
        entree["type"] = "date"
        inputs.append(entree)
    if inputs:
        regle["inputs_requis"] = inputs

    periodes = []
    for i in _indices(post, "periodes"):
        periode = {
            c: _texte(post, f"periodes-{i}-{c}")
            for c in ("du", "au", "regime", "condition")
        }
        periode = {c: v for c, v in periode.items() if v}
        if set(periode) <= {"regime"}:
            # Ligne laissée vide (le régime a toujours une valeur par défaut).
            continue
        periodes.append(periode)
    if periodes:
        regle["periodes"] = periodes
    return regle, erreurs


def regle_pour_formulaire(regle: dict | None) -> dict:
    """Règle normalisée pour le gabarit du formulaire (listes toujours
    présentes, `ajouter_pc` en liste, remplacements en paires)."""
    regle = regle or {}
    ajout = regle.get("ajouter_pc")
    if isinstance(ajout, str):
        ajout = [ajout]
    remap = regle.get("remplacer_pc")
    return {
        "id": regle.get("id") or "",
        "libelle": regle.get("libelle") or "",
        "si": regle.get("si") or "",
        "poids": regle.get("poids", POIDS_DEFAUT),
        "source_juridique": regle.get("source_juridique") or "",
        "ajouter_pc": [c for c in (ajout or []) if isinstance(c, str)],
        "remplacer": (
            [{"de": de, "par": par} for de, par in remap.items()]
            if isinstance(remap, dict)
            else []
        ),
        "periodes": [p for p in regle.get("periodes") or [] if isinstance(p, dict)],
        "inputs": [i for i in regle.get("inputs_requis") or [] if isinstance(i, dict)],
    }


def remplacer_regle(bloc: list, regle: dict, id_origine: str | None) -> list:
    """Bloc `post_traitements` avec `regle` à la place de celle d'id
    `id_origine` (même position), ou ajoutée en fin de liste."""
    bloc = [r for r in bloc or []]
    for i, existante in enumerate(bloc):
        if isinstance(existante, dict) and existante.get("id") == id_origine:
            bloc[i] = regle
            return bloc
    return bloc + [regle]


def erreurs_de_la_regle(erreurs: list[str], rid: str) -> list[str]:
    """Erreurs du validateur qui concernent la règle `rid`, sans leur préfixe
    technique."""
    prefixe = f"[{CLE_RACINE}] "
    retenues = []
    for err in erreurs:
        if not err.startswith(prefixe):
            continue
        texte = err.removeprefix(prefixe)
        if texte.startswith(f"règle '{rid}'"):
            texte = texte.removeprefix(f"règle '{rid}'").lstrip(" :")
        elif re.match(r"^règle '[^']*'", texte):
            # Erreur d'une autre règle du bloc, déjà enregistrée.
            continue
        retenues.append(_en_clair(texte))
    return retenues


# Messages du validateur de grammaire, reformulés pour qui remplit le
# formulaire sans connaître les clés YAML.
_EN_CLAIR = (
    (
        r"^au moins une action attendue.*",
        "Choisissez au moins une action : ajouter ou remplacer une prescription, "
        "ou poser une période sur le calendrier.",
    ),
    (
        r"^`si` obligatoire.*",
        "La condition est obligatoire. Pour une règle qui s'applique à toutes les "
        "situations, cliquez sur « toujours ».",
    ),
    (r"^`si` : (.*)", r"Condition illisible : \1"),
    (
        r"^règle #\d+ : `id` obligatoire au format pt_<snake_case> \(reçu (.*)\)\.$",
        r"L'identifiant doit commencer par pt_ et ne contenir que des minuscules, "
        r"des chiffres et des tirets bas (reçu \1).",
    ),
    (r"^id en doublon\.$", "Cet identifiant est déjà pris par une autre règle."),
)


def _en_clair(texte: str) -> str:
    for motif, remplacement in _EN_CLAIR:
        if re.match(motif, texte, flags=re.S):
            return re.sub(motif, remplacement, texte, flags=re.S)
    return texte[:1].upper() + texte[1:]


# ─── Paramètres utilisables dans une condition ───────────────────────────


def _valeurs_branche(branche: dict) -> list:
    if isinstance(branche.get("valeurs"), list):
        return list(branche["valeurs"])
    return [branche["valeur"]] if "valeur" in branche else []


def _booleen(valeur):
    if isinstance(valeur, bool):
        return valeur
    if isinstance(valeur, str):
        return _VRAI_FAUX.get(valeur.strip().lower())
    return None


def _extrait(nom: str, valeur) -> str:
    return f"{nom} == {valeur!r}"


def _variable(nom, libelle, valeurs, aide="") -> dict:
    """`valeurs` : [(valeur, libellé)] dans l'ordre d'affichage."""
    booleens = [_booleen(v) for v, _ in valeurs]
    nature = "booleen" if valeurs and None not in booleens else "choix"
    sortie = []
    for (valeur, lib), b in zip(valeurs, booleens):
        valeur = b if nature == "booleen" else valeur
        sortie.append(
            {
                "valeur": valeur,
                "libelle": lib or str(valeur),
                "extrait": _extrait(nom, valeur),
            }
        )
    return {
        "nom": nom,
        "libelle": libelle,
        "aide": aide,
        "nature": nature if valeurs else "texte",
        "valeurs": sortie,
    }


def _questions_des_arbres(arbres) -> dict:
    """{champ: {niveau, texte, valeurs: {valeur: libellé}, arbres}} pour tous
    les nœuds formulaire des arbres (ordre de première rencontre)."""
    champs: dict = {}
    for nom_arbre, contenu in arbres:
        for noeud in iter_noeuds(contenu):
            if noeud.get("type_noeud") != "formulaire" or not noeud.get("champ"):
                continue
            entree = champs.setdefault(
                noeud["champ"],
                {
                    "niveau": noeud.get("niveau"),
                    "texte": " ".join(str(noeud.get("texte") or "").split()),
                    "valeurs": {},
                    "arbres": [],
                },
            )
            if nom_arbre not in entree["arbres"]:
                entree["arbres"].append(nom_arbre)
            for branche in noeud.get("branches") or []:
                if not isinstance(branche, dict):
                    continue
                for valeur in _valeurs_branche(branche):
                    if isinstance(valeur, (str, bool, int)):
                        b = _booleen(valeur)
                        cle = b if b is not None else valeur
                        if not entree["valeurs"].get(cle):
                            entree["valeurs"][cle] = branche.get("libelle") or ""
    return champs


def _du_referentiel(table: dict | None, cle_libelle="libelle_public") -> list[tuple]:
    sortie = []
    for slug, data in (table or {}).items():
        libelle = data.get(cle_libelle) if isinstance(data, dict) else data
        sortie.append((slug, libelle or slug))
    return sortie


def catalogue_variables(arbres, referentiels: dict | None = None) -> list[dict]:
    """Paramètres utilisables dans une condition `si`, groupés par thème.

    `arbres` : [(nom, contenu)] des arbres de la cascade (celui qu'on édite
    et les autres arbres actifs) : leurs questions donnent les paramètres et
    leurs valeurs. `referentiels` : `load_referentiels()`, pour les listes du
    formulaire principal (cultures, fertilisants)."""
    ref = referentiels or {}
    questions = _questions_des_arbres(arbres)

    def depuis_arbres(champ, libelle, aide="", referentiel=None):
        valeurs = dict((questions.get(champ) or {}).get("valeurs") or {})
        libelles = dict(_du_referentiel(referentiel)) if referentiel else {}
        return _variable(
            champ,
            libelle,
            [(v, lib or libelles.get(v) or "") for v, lib in valeurs.items()],
            aide,
        )

    culture = [
        depuis_arbres(
            "occupation_sol",
            "Occupation du sol",
            "Premier choix du formulaire.",
            ref.get("occupations_sol"),
        ),
        depuis_arbres(
            "sous_culture",
            "Famille de culture (branche de l'arbre)",
            "La branche culturale suivie dans l'arbre.",
        ),
        _variable(
            "sous_culture_form",
            "Culture précise choisie dans le formulaire",
            _du_referentiel(ref.get("sous_cultures")),
            "Plus fin que la famille : utile quand une règle ne vise qu'une "
            "culture de la famille.",
        ),
    ]
    fertilisant = [
        depuis_arbres(
            "type_fertilisant",
            "Type de fertilisant",
            referentiel=ref.get("types_fertilisants"),
        ),
        _variable(
            "categorie_fertilisant",
            "Catégorie de fertilisant",
            _du_referentiel(ref.get("categories_fertilisants")),
        ),
        _variable(
            "sous_fertilisant",
            "Fertilisant précis choisi dans le formulaire",
            _du_referentiel(ref.get("sous_fertilisants")),
        ),
    ]
    complementaires = [
        _variable(
            champ,
            q["texte"] or champ,
            list(q["valeurs"].items()),
            "Posée dans : " + ", ".join(q["arbres"]) + ".",
        )
        for champ, q in questions.items()
        if q["niveau"] == "complement"
    ]
    regions = [
        (code[1:] if code.startswith("R") else code, lib)
        for code, lib in _du_referentiel(ref.get("regions"))
    ]
    zonage = [
        _variable("en_zar", "Parcelle en zone d'actions renforcées (ZAR)", _OUI_NON),
        _variable("region_code", "Région de la parcelle (code INSEE)", regions),
    ] + [
        _variable(
            r.champ or r.reference,
            r.label,
            [(v, "") for v in r.valeurs_branches],
            r.description,
        )
        for r in CATALOGUE_RESOLVERS
    ]
    feuille = [
        _variable(
            "regle_type",
            "Type de la feuille atteinte",
            TYPES_FEUILLE,
            "Avant application de la règle.",
        ),
        _variable(
            "regle_id",
            "Identifiant de la feuille atteinte",
            [],
            "Exemple : regle_id == 'r_colza_type_II_autres', ou "
            "regle_id.startswith('r_colza').",
        ),
    ]
    groupes = [
        ("Culture", culture),
        ("Fertilisant", fertilisant),
        ("Questions complémentaires", complementaires),
        ("Zonage de la parcelle", zonage),
        ("Feuille atteinte par la cascade", feuille),
    ]
    return [
        {"titre": titre, "variables": variables}
        for titre, variables in groupes
        if variables
    ]


_OUI_NON = [(True, "Oui"), (False, "Non")]


def dates_connues(arbres) -> list[dict]:
    """Dates déjà demandées à l'utilisateur par une feuille des arbres de la
    cascade (id, label…), pour les reprendre telles quelles dans une règle :
    une date de même id n'est demandée qu'une fois."""
    vues: dict = {}

    def visiter(objet, nom_arbre):
        if isinstance(objet, dict):
            for inp in objet.get("inputs_requis") or []:
                if isinstance(inp, dict) and inp.get("id") and inp["id"] not in vues:
                    vues[inp["id"]] = {**inp, "arbre": nom_arbre}
            for valeur in objet.values():
                visiter(valeur, nom_arbre)
        elif isinstance(objet, list):
            for element in objet:
                visiter(element, nom_arbre)

    for nom_arbre, contenu in arbres:
        visiter(contenu, nom_arbre)
    return list(vues.values())


# ─── Analyse de la condition saisie ──────────────────────────────────────

_NOMS_LIBRES = {"re", "True", "False", "None"}


def _index_variables(catalogue) -> dict:
    return {v["nom"]: v for g in catalogue or [] for v in g["variables"]}


def _constantes(noeud) -> list | None:
    """Valeurs littérales d'un comparateur : une constante, ou une liste /
    un tuple / un ensemble de constantes. None si ce n'est pas littéral."""
    if isinstance(noeud, ast.Constant):
        return [noeud.value]
    if isinstance(noeud, (ast.List, ast.Tuple, ast.Set)) and all(
        isinstance(e, ast.Constant) for e in noeud.elts
    ):
        return [e.value for e in noeud.elts]
    return None


def _proche(mot: str, candidats) -> str:
    proches = difflib.get_close_matches(
        str(mot), [str(c) for c in candidats], n=1, cutoff=0.6
    )
    return f" Vouliez-vous dire `{proches[0]}` ?" if proches else ""


def _avertissements(arbre: ast.AST, variables: dict) -> list[str]:
    avertissements: list[str] = []
    for nom in sorted(
        {n.id for n in ast.walk(arbre) if isinstance(n, ast.Name)}
        - set(variables)
        - _NOMS_LIBRES
    ):
        avertissements.append(
            f"`{nom}` n'est pas un paramètre connu : la condition le lira comme "
            f"« non renseigné »." + _proche(nom, variables)
        )
    for noeud in ast.walk(arbre):
        if not isinstance(noeud, ast.Compare) or len(noeud.ops) != 1:
            continue
        gauche, droite = noeud.left, noeud.comparators[0]
        if not isinstance(gauche, ast.Name):
            gauche, droite = droite, gauche
        if not isinstance(gauche, ast.Name) or gauche.id not in variables:
            continue
        variable = variables[gauche.id]
        constantes = _constantes(droite)
        if constantes is None or not variable["valeurs"]:
            continue
        connues = [v["valeur"] for v in variable["valeurs"]]
        for valeur in constantes:
            # Comparaison typée : en Python `True == 1`, or 1 n'est pas une
            # réponse Oui / Non.
            if valeur is None or any(
                v == valeur and type(v) is type(valeur) for v in connues
            ):
                continue
            if variable["nature"] == "booleen" and isinstance(valeur, str):
                avertissements.append(
                    f"`{gauche.id}` est une réponse Oui / Non : écrire "
                    f"`{gauche.id} == True` ou `{gauche.id} == False`, sans "
                    f"guillemets."
                )
                continue
            avertissements.append(
                f"`{valeur!r}` n'est pas une valeur connue de `{gauche.id}`."
                + _proche(valeur, connues)
            )
    return avertissements


def _libelle_valeur(variable: dict | None, valeur) -> str:
    for v in (variable or {}).get("valeurs") or []:
        if v["valeur"] == valeur and type(v["valeur"]) is type(valeur):
            return f"« {v['libelle']} »"
    if valeur is True:
        return "oui"
    if valeur is False:
        return "non"
    return f"« {valeur} »"


def _lire(noeud: ast.AST, variables: dict, source: str) -> str:
    """Lecture en français d'une expression simple ; à défaut, le code."""
    if isinstance(noeud, ast.BoolOp):
        mot = " ET " if isinstance(noeud.op, ast.And) else " OU "
        morceaux = []
        for valeur in noeud.values:
            texte = _lire(valeur, variables, source)
            if isinstance(valeur, ast.BoolOp):
                texte = f"({texte})"
            morceaux.append(texte)
        return mot.join(morceaux)
    if isinstance(noeud, ast.UnaryOp) and isinstance(noeud.op, ast.Not):
        return f"PAS ({_lire(noeud.operand, variables, source)})"
    if isinstance(noeud, ast.Constant) and noeud.value is True:
        return "toujours"
    if isinstance(noeud, ast.Name):
        variable = variables.get(noeud.id)
        return f"{variable['libelle'] if variable else noeud.id} : oui"
    if isinstance(noeud, ast.Compare) and len(noeud.ops) == 1:
        gauche, droite, op = noeud.left, noeud.comparators[0], noeud.ops[0]
        constantes = _constantes(droite)
        if isinstance(gauche, ast.Name) and constantes is not None:
            variable = variables.get(gauche.id)
            sujet = variable["libelle"] if variable else gauche.id
            valeurs = [_libelle_valeur(variable, v) for v in constantes]
            if isinstance(op, ast.Eq) and len(valeurs) == 1:
                return f"{sujet} = {valeurs[0]}"
            if isinstance(op, ast.NotEq) and len(valeurs) == 1:
                return f"{sujet} ≠ {valeurs[0]}"
            if isinstance(op, ast.In):
                return f"{sujet} parmi {', '.join(valeurs)}"
            if isinstance(op, ast.NotIn):
                return f"{sujet} hors de {', '.join(valeurs)}"
    return ast.get_source_segment(source, noeud) or ""


def analyser_condition(expression: str, catalogue=None) -> dict:
    """Diagnostic d'une condition `si` :
    {vide, erreur, avertissements, lecture}.

    `erreur` bloque l'enregistrement (syntaxe) ; les avertissements signalent
    un paramètre ou une valeur que les arbres ne connaissent pas (faute de
    frappe probable) sans bloquer."""
    expression = (expression or "").strip()
    if not expression:
        return {"vide": True, "erreur": None, "avertissements": [], "lecture": ""}
    erreur = valider_expression(expression)
    if erreur:
        # Le message du bac à sable recopie l'expression : inutile ici, elle
        # est sous les yeux de qui la saisit.
        erreur = re.sub(r'^expression ".*" : ', "", erreur, flags=re.S)
        return {
            "vide": False,
            "erreur": erreur,
            "avertissements": [],
            "lecture": "",
        }
    variables = _index_variables(catalogue)
    arbre = ast.parse(expression, mode="eval")
    return {
        "vide": False,
        "erreur": None,
        "avertissements": _avertissements(arbre, variables),
        "lecture": _lire(arbre.body, variables, expression),
    }


# ─── Tableau des règles ──────────────────────────────────────────────────


def regles_pour_tableau(arbre: dict, catalogue=None, libelles_pc=None) -> list[dict]:
    """Règles du bloc dans leur ordre d'application, prêtes à afficher :
    condition lue en français, effets en clair."""
    libelles_pc = libelles_pc or {}

    def pc(code):
        libelle = libelles_pc.get(code)
        return {"code": code, "libelle": libelle if libelle != code else ""}

    lignes = []
    for regle in regles_post_traitement(arbre):
        ajout = regle.get("ajouter_pc")
        ajout = [ajout] if isinstance(ajout, str) else (ajout or [])
        remap = regle.get("remplacer_pc")
        analyse = analyser_condition(regle["si"], catalogue)
        lignes.append(
            {
                "id": regle["id"],
                "libelle": regle.get("libelle") or "",
                "si": regle["si"],
                "lecture": analyse["lecture"],
                "avertissements": analyse["avertissements"],
                "poids": regle.get("poids", POIDS_DEFAUT),
                "source_juridique": regle.get("source_juridique") or "",
                "pc_ajoutees": [pc(c) for c in ajout if isinstance(c, str)],
                "pc_remplacees": (
                    [{"de": pc(de), "par": pc(par)} for de, par in remap.items()]
                    if isinstance(remap, dict)
                    else []
                ),
                "periodes": [
                    {
                        **p,
                        "regime_libelle": REGIMES_LIBELLES.get(
                            p.get("regime"), p.get("regime")
                        ),
                    }
                    for p in regle.get("periodes") or []
                    if isinstance(p, dict)
                ],
                "dates": [
                    i for i in regle.get("inputs_requis") or [] if isinstance(i, dict)
                ],
            }
        )
    return lignes

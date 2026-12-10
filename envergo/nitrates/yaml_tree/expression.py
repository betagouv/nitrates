"""Evaluation des expressions des noeuds `catalogue_parametre` (issues #128, #705).

Un noeud `catalogue_parametre` choisit sa branche en evaluant, dans l'ordre,
une `expression` par branche : la premiere vraie l'emporte. L'expression
porte sur les variables du contexte de parcours (parametres formulaire +
catalogues deja resolus a ce point de l'arbre).

    expression: "sous_fertilisant == 'effluents_peu_charges_elevage'"
    expression: "sous_fertilisant in ('a', 'b')"
    expression: "re.match(r'.*_elevage$', sous_fertilisant or '') is not None"
    expression: "(date_semis_couvert or '').endswith(('/07', '/08'))"

Le YAML est editable depuis l'admin. Il n'y a ni `eval` ni `compile` :
l'expression est lue avec `ast.parse(mode="eval")`, controlee contre une
grammaire fermee, puis interpretee noeud par noeud. Tout ce qui n'est pas
explicitement autorise ci-dessous est refuse, a la validation comme a
l'execution (une seule fonction d'analyse sert aux deux).

Grammaire autorisee :
  - constantes : chaine, entier, True, False, None ;
  - noms : valeur lue dans le contexte filtre (str / bool / int / None),
    None si absente (c'est ainsi qu'on teste « non renseigne ») ; `re` seul
    vaut None, aucun module n'est jamais une valeur ;
  - tuples, listes et ensembles d'elements autorises ;
  - `and` / `or` (court-circuit, renvoie l'operande comme Python), `not` ;
  - comparaisons ==, !=, <, <=, >, >=, in, not in, chainees ou non ;
    `is` / `is not` seulement avec None, True ou False d'un cote du maillon ;
  - `re.match(motif, valeur)`, `re.search(...)`, `re.fullmatch(...)` :
    exactement deux arguments positionnels, motif chaine constante.
    L'interpreteur choisit lui-meme la fonction ; le moteur est RE2 (temps
    lineaire) quand il est installe. L'appel vaut True s'il y a
    correspondance, None sinon : l'objet du moteur n'est jamais une valeur ;
  - `<expr>.startswith(arg)` et `<expr>.endswith(arg)` : un argument
    positionnel, receveur chaine, argument chaine ou tuple de chaines.

Limites : 2000 caracteres et 300 noeuds d'AST au plus.

La semantique de ce qui reste autorise est celle de Python. Toute erreur a
l'evaluation (type incompatible, construction refusee...) rend l'expression
FAUSSE, avec un log debug : une expression cassee fait juste rater sa branche.
"""

from __future__ import annotations

import ast
import functools
import logging

try:
    import re2 as _moteur_regex
except ImportError:  # image de dev ancienne : moteur standard
    import re as _moteur_regex

logger = logging.getLogger(__name__)

# Types de valeurs de contexte autorisees a entrer dans le scope.
# bool est volontairement liste meme s'il derive de int : on le garde
# explicite pour la lisibilite. Tout le reste (objets, listes, dict,
# callables, Point geos, querysets...) est ecarte.
_TYPES_SURS = (str, bool, int, type(None))

# Types exacts des constantes litterales acceptees (pas de float, bytes,
# complexe ni Ellipsis).
_TYPES_CONSTANTES = (str, bool, int, type(None))

_MAX_CARACTERES = 2000
_MAX_NOEUDS_AST = 300

_OPERATEURS_COMPARAISON = {
    ast.Eq: lambda a, b: a == b,
    ast.NotEq: lambda a, b: a != b,
    ast.Lt: lambda a, b: a < b,
    ast.LtE: lambda a, b: a <= b,
    ast.Gt: lambda a, b: a > b,
    ast.GtE: lambda a, b: a >= b,
    ast.In: lambda a, b: a in b,
    ast.NotIn: lambda a, b: a not in b,
    ast.Is: lambda a, b: a is b,
    ast.IsNot: lambda a, b: a is not b,
}

_METHODES_CHAINE = {
    "startswith": str.startswith,
    "endswith": str.endswith,
}

_GRAMMAIRE = (
    "autorisé : noms, chaînes, entiers, True/False/None, tuples, listes, "
    "ensembles, comparaisons, and/or/not, re.match/search/fullmatch avec un "
    "motif constant, startswith/endswith"
)

_LIBELLES_CONSTRUCTIONS = {
    "Attribute": "accès à un attribut",
    "Subscript": "indexation",
    "Slice": "tranche",
    "Call": "appel de fonction",
    "Lambda": "lambda",
    "ListComp": "compréhension",
    "SetComp": "compréhension",
    "DictComp": "compréhension",
    "GeneratorExp": "générateur",
    "NamedExpr": "affectation « := »",
    "IfExp": "expression conditionnelle",
    "BinOp": "opération arithmétique",
    "JoinedStr": "f-string",
    "FormattedValue": "f-string",
    "Starred": "dépaquetage « * »",
    "Dict": "dictionnaire",
    "Await": "await",
    "Yield": "yield",
    "YieldFrom": "yield",
}


class _ExpressionInterdite(ValueError):
    """Expression hors de la grammaire autorisee."""


def _interdit(noeud: ast.AST) -> _ExpressionInterdite:
    nom = type(noeud).__name__
    libelle = _LIBELLES_CONSTRUCTIONS.get(nom, nom)
    return _ExpressionInterdite(f"construction interdite : {libelle} ({_GRAMMAIRE})")


# Moteur regex

if hasattr(_moteur_regex, "Options"):
    # RE2 journalise sinon chaque motif invalide sur la sortie d'erreur.
    _OPTIONS_REGEX = _moteur_regex.Options()
    _OPTIONS_REGEX.log_errors = False

    @functools.lru_cache(maxsize=256)
    def _compiler_motif(motif: str):
        return _moteur_regex.compile(motif, _OPTIONS_REGEX)

else:

    @functools.lru_cache(maxsize=256)
    def _compiler_motif(motif: str):
        return _moteur_regex.compile(motif)


def _resultat_regex(correspondance) -> bool | None:
    """True s'il y a correspondance, None sinon : l'objet renvoye par le
    moteur ne doit pas entrer dans l'espace des valeurs (son comportement
    differe entre RE2 et re)."""
    return True if correspondance is not None else None


def _regex_match(motif: str, valeur: str) -> bool | None:
    return _resultat_regex(_compiler_motif(motif).match(valeur))


def _regex_search(motif: str, valeur: str) -> bool | None:
    return _resultat_regex(_compiler_motif(motif).search(valeur))


def _regex_fullmatch(motif: str, valeur: str) -> bool | None:
    return _resultat_regex(_compiler_motif(motif).fullmatch(valeur))


# Les fonctions restent privees : l'expression ne peut ecrire que la forme
# syntaxique `re.<fonction>(...)`, que l'interpreteur resout ici.
_FONCTIONS_REGEX = {
    "match": _regex_match,
    "search": _regex_search,
    "fullmatch": _regex_fullmatch,
}


# Analyse (partagee par la validation et l'execution)


def _nom_fonction_regex(func: ast.AST) -> str | None:
    """`re.<nom>` si `func` a exactement cette forme, sinon None."""
    if (
        isinstance(func, ast.Attribute)
        and isinstance(func.value, ast.Name)
        and func.value.id == "re"
    ):
        return func.attr
    return None


def _valider_appel(noeud: ast.Call) -> None:
    func = noeud.func
    if not isinstance(func, ast.Attribute):
        raise _interdit(noeud)

    nom_regex = _nom_fonction_regex(func)
    if nom_regex in _FONCTIONS_REGEX:
        if len(noeud.args) != 2 or noeud.keywords:
            raise _ExpressionInterdite(
                f"appel interdit : re.{nom_regex} attend exactement deux "
                f"arguments positionnels (motif, valeur), sans mot-clé"
            )
        motif, valeur = noeud.args
        if not (isinstance(motif, ast.Constant) and type(motif.value) is str):
            raise _ExpressionInterdite(
                f"appel interdit : le motif de re.{nom_regex} doit être une "
                f"chaîne constante"
            )
        _valider_noeud(valeur)
        return

    if func.attr in _METHODES_CHAINE:
        if len(noeud.args) != 1 or noeud.keywords:
            raise _ExpressionInterdite(
                f"appel interdit : {func.attr} attend exactement un argument "
                f"positionnel, sans mot-clé"
            )
        _valider_noeud(func.value)
        _valider_noeud(noeud.args[0])
        return

    if nom_regex is not None:
        raise _ExpressionInterdite(
            f"appel interdit : re.{nom_regex} (seules re.match, re.search "
            f"et re.fullmatch sont permises)"
        )
    raise _ExpressionInterdite(
        f"appel interdit : méthode {func.attr!r} (seules startswith et "
        f"endswith sont permises)"
    )


def _est_singleton(noeud: ast.AST) -> bool:
    """Constante None, True ou False."""
    return isinstance(noeud, ast.Constant) and (
        noeud.value is None or noeud.value is True or noeud.value is False
    )


def _valider_noeud(noeud: ast.AST) -> None:
    """Leve _ExpressionInterdite si `noeud` sort de la grammaire."""
    if isinstance(noeud, ast.Constant):
        if type(noeud.value) not in _TYPES_CONSTANTES:
            raise _ExpressionInterdite(
                "constante interdite : seuls les chaînes, les entiers, True, "
                "False et None sont permis"
            )
        return
    if isinstance(noeud, ast.Name):
        return
    if isinstance(noeud, (ast.Tuple, ast.List, ast.Set)):
        for element in noeud.elts:
            _valider_noeud(element)
        return
    if isinstance(noeud, ast.BoolOp):
        if not isinstance(noeud.op, (ast.And, ast.Or)):
            raise _interdit(noeud)
        for valeur in noeud.values:
            _valider_noeud(valeur)
        return
    if isinstance(noeud, ast.UnaryOp):
        if not isinstance(noeud.op, ast.Not):
            raise _ExpressionInterdite(
                "opérateur unaire interdit (seul « not » est permis)"
            )
        _valider_noeud(noeud.operand)
        return
    if isinstance(noeud, ast.Compare):
        operandes = [noeud.left, *noeud.comparators]
        for i, operateur in enumerate(noeud.ops):
            if type(operateur) not in _OPERATEURS_COMPARAISON:
                raise _interdit(operateur)
            if isinstance(operateur, (ast.Is, ast.IsNot)) and not (
                _est_singleton(operandes[i]) or _est_singleton(operandes[i + 1])
            ):
                raise _ExpressionInterdite(
                    "comparaison interdite : « is » et « is not » ne "
                    "s'emploient qu'avec None, True ou False ; utiliser == ou !="
                )
        _valider_noeud(noeud.left)
        for comparateur in noeud.comparators:
            _valider_noeud(comparateur)
        return
    if isinstance(noeud, ast.Call):
        _valider_appel(noeud)
        return
    raise _interdit(noeud)


@functools.lru_cache(maxsize=512)
def _analyser(expression: str) -> ast.expr:
    """Parse et valide `expression`, renvoie le corps de l'AST.

    Leve SyntaxError ou _ExpressionInterdite. N'execute rien. Le resultat est
    mis en cache : l'AST n'est jamais modifie par l'interpretation.
    """
    if len(expression) > _MAX_CARACTERES:
        raise _ExpressionInterdite(
            f"expression trop longue ({len(expression)} caractères, "
            f"{_MAX_CARACTERES} au plus)"
        )
    try:
        arbre = ast.parse(expression, mode="eval")
    except (ValueError, RecursionError, MemoryError) as exc:
        raise SyntaxError(str(exc)) from exc
    if sum(1 for _ in ast.walk(arbre)) > _MAX_NOEUDS_AST:
        raise _ExpressionInterdite(
            f"expression trop complexe (plus de {_MAX_NOEUDS_AST} éléments)"
        )
    _valider_noeud(arbre.body)
    return arbre.body


# Interpretation


def _evaluer_appel(noeud: ast.Call, contexte: dict):
    nom_regex = _nom_fonction_regex(noeud.func)
    if nom_regex in _FONCTIONS_REGEX:
        motif = noeud.args[0].value
        valeur = _evaluer_noeud(noeud.args[1], contexte)
        if type(valeur) is not str:
            raise TypeError(f"re.{nom_regex} attend une chaîne")
        return _FONCTIONS_REGEX[nom_regex](motif, valeur)

    methode = _METHODES_CHAINE[noeud.func.attr]
    receveur = _evaluer_noeud(noeud.func.value, contexte)
    if type(receveur) is not str:
        raise TypeError(f"{noeud.func.attr} attend une chaîne comme receveur")
    argument = _evaluer_noeud(noeud.args[0], contexte)
    if not (
        type(argument) is str
        or (
            type(argument) is tuple
            and all(type(element) is str for element in argument)
        )
    ):
        raise TypeError(f"{noeud.func.attr} attend une chaîne ou un tuple de chaînes")
    return methode(receveur, argument)


def _evaluer_noeud(noeud: ast.AST, contexte: dict):
    """Interprete un noeud deja valide par _valider_noeud."""
    if isinstance(noeud, ast.Constant):
        return noeud.value
    if isinstance(noeud, ast.Name):
        if noeud.id == "re":
            return None
        return contexte.get(noeud.id)
    if isinstance(noeud, ast.Tuple):
        return tuple(_evaluer_noeud(element, contexte) for element in noeud.elts)
    if isinstance(noeud, ast.List):
        return [_evaluer_noeud(element, contexte) for element in noeud.elts]
    if isinstance(noeud, ast.Set):
        return {_evaluer_noeud(element, contexte) for element in noeud.elts}
    if isinstance(noeud, ast.BoolOp):
        et = isinstance(noeud.op, ast.And)
        resultat = None
        for valeur in noeud.values:
            resultat = _evaluer_noeud(valeur, contexte)
            if et and not resultat:
                return resultat
            if not et and resultat:
                return resultat
        return resultat
    if isinstance(noeud, ast.UnaryOp):
        return not _evaluer_noeud(noeud.operand, contexte)
    if isinstance(noeud, ast.Compare):
        gauche = _evaluer_noeud(noeud.left, contexte)
        resultat = True
        for operateur, comparateur in zip(noeud.ops, noeud.comparators, strict=True):
            droite = _evaluer_noeud(comparateur, contexte)
            resultat = _OPERATEURS_COMPARAISON[type(operateur)](gauche, droite)
            if not resultat:
                return resultat
            gauche = droite
        return resultat
    if isinstance(noeud, ast.Call):
        return _evaluer_appel(noeud, contexte)
    # Inatteignable apres _valider_noeud, garde-fou si l'appelant l'oublie.
    raise _interdit(noeud)


def _vars_sures(contexte: dict) -> dict:
    """Copie du contexte filtree aux seules cles dont la valeur est d'un
    type primitif sur. Empeche tout objet (callable, methode, instance ORM)
    d'entrer dans le scope. Une sous-classe de str est ramenee a str."""
    vars_scope = {}
    for cle, val in contexte.items():
        if not (
            isinstance(val, _TYPES_SURS) and isinstance(cle, str) and cle.isidentifier()
        ):
            continue
        if isinstance(val, str) and type(val) is not str:
            val = str.__str__(val)
        vars_scope[cle] = val
    return vars_scope


# API publique


def evaluer_expression(expression: str, contexte: dict) -> bool:
    """Evalue `expression` sur `contexte`.

    Retourne le booleen de l'evaluation. Toute erreur (syntaxe, construction
    interdite, type incompatible...) => False (la branche est consideree non
    prise) + log debug. Ne leve jamais.

    Les variables referencees par l'expression mais absentes du contexte
    valent None (modelise « non renseigne »).
    """
    if not isinstance(expression, str) or not expression.strip():
        logger.debug("expression vide ou non-string: %r", expression)
        return False

    try:
        corps = _analyser(expression)
    except (SyntaxError, _ExpressionInterdite) as exc:
        logger.debug("expression %r rejetee : %s", expression, exc)
        return False
    except Exception as exc:  # noqa: BLE001 - on ne propage jamais
        logger.debug("expression %r illisible : %s", expression, exc)
        return False

    try:
        return bool(_evaluer_noeud(corps, _vars_sures(contexte)))
    except Exception as exc:  # noqa: BLE001 - on neutralise toute erreur
        logger.debug(
            "expression %r : erreur a l'evaluation (%s: %s)",
            expression,
            type(exc).__name__,
            exc,
        )
        return False


def _motifs_constants(corps: ast.expr):
    """Motifs des appels regex d'un AST deja valide."""
    for noeud in ast.walk(corps):
        if not isinstance(noeud, ast.Call):
            continue
        if _nom_fonction_regex(noeud.func) in _FONCTIONS_REGEX:
            yield noeud.args[0].value


def valider_expression(expression: str) -> str | None:
    """Verifie qu'une expression respecte la grammaire, SANS l'executer.

    Retourne None si OK, sinon un message d'erreur (pour le validator de
    grammaire et l'editeur). Les motifs regex sont compiles pour signaler une
    erreur de syntaxe ou un motif non supporte, sans lancer de recherche.
    """
    if not isinstance(expression, str) or not expression.strip():
        return "expression vide (chaîne non vide attendue)"
    try:
        corps = _analyser(expression)
    except SyntaxError as exc:
        return f"expression {expression!r} : erreur de syntaxe ({exc.msg})"
    except _ExpressionInterdite as exc:
        return f"expression {expression!r} : {exc}"
    except Exception as exc:  # noqa: BLE001 - on ne propage jamais
        return f"expression {expression!r} : erreur de syntaxe ({exc})"

    for motif in _motifs_constants(corps):
        try:
            _compiler_motif(motif)
        except Exception as exc:  # noqa: BLE001 - re.error ou re2.error
            detail = exc.args[0] if exc.args else exc
            if isinstance(detail, bytes):
                detail = detail.decode("utf-8", "replace")
            return (
                f"expression {expression!r} : motif d'expression régulière "
                f"{motif!r} invalide ou non supporté ({detail})"
            )
    return None

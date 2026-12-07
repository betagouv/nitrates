"""Tests de l'evaluation des expressions catalogue_parametre (#128, #705).

Couvre :
  - evaluation nominale (egalite, in, regex, startswith/endswith, variable
    absente = None, bool, comparaisons chainees)
  - erreur a l'evaluation => False (jamais de propagation)
  - grammaire fermee : tentatives d'evasion refusees a la validation ET
    fausses a l'evaluation, sans effet de bord
  - limites de taille
  - valider_expression : sans rien executer, ni recherche regex
  - non-regression : le corpus des expressions reelles des arbres donne le
    meme resultat que l'ancien evaluateur Python

Pas besoin de DB : expression.py est pur Python.
"""

import ast
import itertools
import json
import re
from pathlib import Path

import pytest

from envergo.nitrates.yaml_tree import expression as expression_module
from envergo.nitrates.yaml_tree.expression import evaluer_expression, valider_expression

CTX = {
    "sous_fertilisant": "effluents_peu_charges_elevage",
    "type_fertilisant": "type_II",
    "zone_note_5": True,
    "plan_epandage": "icpe_a",
    "date_semis_couvert": "15/07",
    "nombre": 3,
}

CORPUS = Path(__file__).parent / "data" / "corpus_expressions_arbres.json"


# ─── Evaluation nominale ────────────────────────────────────────────────────


def test_egalite_vraie():
    assert evaluer_expression(
        "sous_fertilisant == 'effluents_peu_charges_elevage'", CTX
    )


def test_egalite_fausse():
    assert not evaluer_expression("sous_fertilisant == 'autre_chose'", CTX)


def test_in_tuple():
    assert evaluer_expression(
        "sous_fertilisant in ('x', 'effluents_peu_charges_elevage')", CTX
    )


@pytest.mark.parametrize(
    "conteneur",
    [
        "('x', 'effluents_peu_charges_elevage')",
        "['x', 'effluents_peu_charges_elevage']",
        "{'x', 'effluents_peu_charges_elevage'}",
    ],
)
def test_in_et_not_in_sur_tuple_liste_ensemble(conteneur):
    assert evaluer_expression(f"sous_fertilisant in {conteneur}", CTX) is True
    assert evaluer_expression(f"sous_fertilisant not in {conteneur}", CTX) is False
    assert evaluer_expression(f"plan_epandage in {conteneur}", CTX) is False
    assert evaluer_expression(f"plan_epandage not in {conteneur}", CTX) is True


def test_in_sur_chaine_est_un_test_de_sous_chaine():
    # ('a') est une chaine, pas un tuple : comportement Python conserve.
    assert evaluer_expression("'elevage' in ('effluents_elevage')", CTX) is True
    assert evaluer_expression("sous_fertilisant in ('elevage')", CTX) is False
    # None in 'abc' leve TypeError en Python : faux.
    assert evaluer_expression("champ_absent in ('abc')", CTX) is False


def test_comparaisons():
    assert evaluer_expression("nombre > 2", CTX) is True
    assert evaluer_expression("nombre >= 3", CTX) is True
    assert evaluer_expression("nombre < 3", CTX) is False
    assert evaluer_expression("nombre <= 3", CTX) is True
    assert evaluer_expression("nombre != 3", CTX) is False


def test_comparaison_chainee():
    assert evaluer_expression("1 < nombre < 5", CTX) is True
    assert evaluer_expression("1 < nombre < 2", CTX) is False
    # Court-circuit : la 2e comparaison (str < int, TypeError) n'est pas
    # evaluee si la 1re est fausse.
    assert evaluer_expression("5 < nombre < 'x'", CTX) is False
    assert evaluer_expression("1 < nombre < 'x'", CTX) is False


def test_regex_match():
    assert evaluer_expression(
        "re.match(r'.*_elevage$', sous_fertilisant or '') is not None", CTX
    )


def test_regex_search():
    assert evaluer_expression("re.search('II', type_fertilisant) is not None", CTX)


def test_regex_fullmatch():
    assert evaluer_expression("re.fullmatch('type_II', type_fertilisant)", CTX)
    assert not evaluer_expression("re.fullmatch('type_I', type_fertilisant)", CTX)


def test_regex_sur_valeur_non_chaine_est_faux():
    assert evaluer_expression("re.match('a', champ_absent)", CTX) is False
    assert evaluer_expression("re.match('a', nombre)", CTX) is False


def test_startswith_endswith():
    assert evaluer_expression("type_fertilisant.startswith('type_')", CTX) is True
    assert evaluer_expression("type_fertilisant.endswith('_II')", CTX) is True
    assert evaluer_expression("type_fertilisant.endswith('_I')", CTX) is False
    assert evaluer_expression(
        "(date_semis_couvert or '').endswith(('/07', '/08'))", CTX
    )
    assert (
        evaluer_expression(
            "not (date_semis_couvert or '').endswith(('/07', '/08'))", CTX
        )
        is False
    )


def test_startswith_receveur_ou_argument_non_chaine_est_faux():
    assert evaluer_expression("champ_absent.startswith('a')", CTX) is False
    assert evaluer_expression("nombre.endswith('3')", CTX) is False
    assert evaluer_expression("zone_note_5.startswith('T')", CTX) is False
    assert evaluer_expression("type_fertilisant.startswith(None)", CTX) is False
    assert evaluer_expression("type_fertilisant.startswith(['t'])", CTX) is False
    assert evaluer_expression("type_fertilisant.startswith(('t', 1))", CTX) is False


def test_variable_absente_vaut_none():
    # `fertirrigation` n'est pas dans le contexte -> None -> l'expression
    # `is None` est vraie (modelise "non renseigne").
    assert evaluer_expression("fertirrigation is None", CTX)
    assert evaluer_expression("sous_fertilisant is not None", CTX)


def test_variable_absente_or_fallback():
    assert evaluer_expression("'elevage' in (champ_absent or 'x_elevage')", CTX)


def test_or_renvoie_l_operande():
    assert evaluer_expression("(champ_absent or '') == ''", CTX) is True
    assert evaluer_expression("(type_fertilisant or '') == 'type_II'", CTX) is True
    assert evaluer_expression("(type_fertilisant and nombre) == 3", CTX) is True
    assert evaluer_expression("(champ_absent and nombre) is None", CTX) is True


def test_combinaison_bool():
    assert evaluer_expression(
        "zone_note_5 is True and type_fertilisant == 'type_II'", CTX
    )
    assert evaluer_expression("not zone_note_5 or nombre == 3", CTX)
    assert not evaluer_expression("not zone_note_5", CTX)


def test_re_seul_vaut_none():
    assert evaluer_expression("re is None", CTX) is True
    assert evaluer_expression("re", {**CTX, "re": "valeur"}) is False


def test_expression_vide_est_fausse():
    assert not evaluer_expression("", CTX)
    assert not evaluer_expression("   ", CTX)
    assert not evaluer_expression(None, CTX)


def test_resultat_non_booleen_est_caste():
    # Une expression qui retourne une string non vide -> bool() -> True.
    assert evaluer_expression("sous_fertilisant", CTX) is True
    # String vide -> False.
    assert evaluer_expression("champ_absent or ''", CTX) is False


def test_constantes_autorisees():
    assert evaluer_expression("True", CTX) is True
    assert evaluer_expression("False", CTX) is False
    assert evaluer_expression("None", CTX) is False
    assert evaluer_expression("1", CTX) is True
    assert evaluer_expression("'x'", CTX) is True


# ─── Erreur a l'evaluation => False ─────────────────────────────────────────


def test_erreur_de_type_est_fausse():
    # str < int leve TypeError a l'evaluation -> False (pas de propagation).
    assert valider_expression("type_fertilisant < 1") is None
    assert evaluer_expression("type_fertilisant < 1", CTX) is False


def test_syntaxe_invalide_est_fausse():
    assert evaluer_expression("sous_fertilisant ==", CTX) is False
    assert evaluer_expression("1 +", CTX) is False


def test_await_est_faux():
    assert evaluer_expression("await sous_fertilisant", CTX) is False
    assert valider_expression("await sous_fertilisant") is not None


def test_appel_fonction_inexistante_est_faux():
    assert evaluer_expression("foo('x')", CTX) is False


# ─── Resultat des appels regex et emploi de is ─────────────────────────────


@pytest.fixture(params=["moteur_par_defaut", "re_standard"])
def moteur_regex(request, monkeypatch):
    """Rejoue le test avec le moteur installe puis avec `re` standard."""
    if request.param == "re_standard":
        monkeypatch.setattr(expression_module, "_compiler_motif", re.compile)
    return request.param


def test_formes_documentees_de_regex(moteur_regex):
    ctx = {"a": "x_elevage"}
    assert evaluer_expression("re.match(r'x', a) is not None", ctx) is True
    assert evaluer_expression("re.match(r'y', a) is None", ctx) is True
    assert evaluer_expression("not re.match(r'y', a)", ctx) is True
    assert evaluer_expression("not re.match(r'x', a)", ctx) is False
    assert evaluer_expression("re.search('elevage', a) and a == 'x_elevage'", ctx)
    assert evaluer_expression("re.search('autre', a) or a == 'x_elevage'", ctx)
    assert not evaluer_expression("re.search('autre', a) and True", ctx)


def test_aucun_objet_du_moteur_regex_n_est_visible(moteur_regex):
    assert evaluer_expression("'x' in re.match(r'x', 'x')", {}) is False
    assert evaluer_expression("'x' not in re.match(r'x|y', (a or ''))", {}) is False
    assert evaluer_expression("re.match(r'x', 'x') == True", {}) is True
    assert evaluer_expression("re.match(r'y', 'x') == None", {}) is True
    assert evaluer_expression("re.fullmatch(r'x', 'x') is True", {}) is True


def test_resultat_regex_vaut_true_ou_none():
    assert expression_module._regex_match("x", "xy") is True
    assert expression_module._regex_search("y", "xy") is True
    assert expression_module._regex_fullmatch("x", "xy") is None


@pytest.mark.parametrize(
    "expr",
    [
        "x is None",
        "x is not None",
        "None is x",
        "x is True",
        "False is not x",
        "re.match('a', x or '') is not None",
        "x == 'a' is not None",
    ],
)
def test_is_accepte_avec_none_true_false(expr):
    assert valider_expression(expr) is None


@pytest.mark.parametrize(
    "expr",
    ["a is 'xy'", "a is b", "a is not 3", "'xy' is a", "a == 'xy' is b"],
)
def test_is_refuse_hors_none_true_false(expr):
    msg = valider_expression(expr)
    assert msg is not None
    assert "interdit" in msg.lower()
    assert "==" in msg
    assert evaluer_expression(expr, {"a": "xy", "b": "xy"}) is False


# ─── Grammaire fermee : tentatives d'evasion ───────────────────────────────

EVASIONS = [
    "__import__('os').system('echo pwned')",
    "open('/etc/passwd').read()",
    "exec('import os')",
    "eval('1+1')",
    "getattr(re, 'compile')",
    "globals()",
    "locals()",
    "vars()",
    "len('a')",
    "().__class__",
    "().__class__.__bases__[0].__subclasses__()",
    "[].__class__",
    "''.__class__.__mro__[1].__subclasses__()",
    "x.__globals__",
    "re.__builtins__",
    "re.__class__.__init__.__globals__",
    "re.functools",
    "re.enum.sys.modules['os']",
    "re.enum.sys.modules['os'].system('echo pwned') == 0",
    "'{0.__class__}'.format(x)",
    "sous_fertilisant[0] == 'e'",
    "sous_fertilisant[0:2] == 'ef'",
    "(lambda: True)()",
    "(lambda: __import__('os'))()",
    "[x for x in ('a',)]",
    "[x for x in ().__class__.__mro__]",
    "{x for x in 'ab'}",
    "any(x for x in 'ab')",
    "(x := True)",
    "f'{sous_fertilisant}' == 'x'",
    "1 + 1 == 2",
    "nombre * 2 == 6",
    "-nombre < 0",
    "'a' if True else 'b'",
    "{'a': 1}",
    "(*sous_fertilisant,)",
    "re.compile('a')",
    "re.match('a', sous_fertilisant, 0)",
    "re.match('a', string=sous_fertilisant)",
    "re.match(pattern='a', string=sous_fertilisant)",
    "re.match(*('a', 'b'))",
    "re.match(sous_fertilisant, 'a')",
    "re.match('a' 'b', x) and re.match(x or 'a', 'a')",
    "re.sub('a', 'b', x)",
    "sous_fertilisant.upper() == 'X'",
    "sous_fertilisant.startswith('e', 0)",
    "sous_fertilisant.startswith(prefix='e')",
    "1.5 > 1",
    "b'abc'",
    "...",
    "1j",
]


@pytest.mark.parametrize("expr", EVASIONS)
def test_evasion_refusee_a_la_validation_et_fausse(expr):
    msg = valider_expression(expr)
    assert msg is not None, f"construction non refusee : {expr}"
    assert "interdit" in msg.lower()
    assert evaluer_expression(expr, CTX) is False


def test_evasion_par_chaine_d_attributs_publics_sans_effet(tmp_path):
    cible = tmp_path / "chaine_publique.txt"
    expr = (
        "re.enum.sys.modules['builtins'].getattr("
        "re.enum.sys.modules['builtins'], '__import__')('os').system("
        f"'touch {cible}') == 0"
    )
    assert valider_expression(expr) is not None
    assert evaluer_expression(expr, CTX) is False
    assert not cible.exists()


def test_evasion_os_system_sans_effet(tmp_path):
    cible = tmp_path / "os_system.txt"
    expr = f"re.enum.sys.modules['os'].system('touch {cible}') == 0"
    assert valider_expression(expr) is not None
    assert evaluer_expression(expr, CTX) is False
    assert not cible.exists()


def test_evasion_open_sans_effet(tmp_path):
    cible = tmp_path / "open.txt"
    expr = f"open({str(cible)!r}, 'w').write('x')"
    assert valider_expression(expr) is not None
    assert evaluer_expression(expr, CTX) is False
    assert not cible.exists()


def test_objet_non_sur_exclu_du_scope():
    # Une valeur de contexte non primitive (objet, liste...) ne doit pas
    # entrer dans le scope : la variable vaut None a l'evaluation.
    ctx = {**CTX, "obj": object(), "liste": [1, 2], "fn": len, "re_mod": re}
    assert evaluer_expression("obj is None", ctx) is True
    assert evaluer_expression("liste is None", ctx) is True
    assert evaluer_expression("fn is None", ctx) is True
    assert evaluer_expression("re_mod is None", ctx) is True


def test_sous_classe_de_str_ramenee_a_str():
    class Chaine(str):
        def startswith(self, *args):  # pragma: no cover - jamais appele
            raise AssertionError("methode surchargee appelee")

    ctx = {"valeur": Chaine("abc")}
    assert evaluer_expression("valeur.startswith('a')", ctx) is True
    assert evaluer_expression("valeur == 'abc'", ctx) is True


# ─── Limites de taille ──────────────────────────────────────────────────────


def test_expression_trop_longue_refusee():
    expr = "x == '" + "a" * 2000 + "'"
    msg = valider_expression(expr)
    assert msg is not None and "trop longue" in msg
    assert evaluer_expression(expr, {"x": "a" * 2000}) is False


def test_expression_trop_complexe_refusee():
    expr = " or ".join(f"x == '{i}'" for i in range(80))
    assert len(expr) < 2000
    msg = valider_expression(expr)
    assert msg is not None and "trop complexe" in msg
    assert evaluer_expression(expr, {"x": "1"}) is False


def test_expression_juste_sous_les_limites_acceptee():
    expr = " or ".join(f"x == '{i}'" for i in range(50))
    assert valider_expression(expr) is None
    assert evaluer_expression(expr, {"x": "49"}) is True


def test_imbrication_profonde_ne_leve_pas():
    expr = "not " * 400 + "x"
    assert valider_expression(expr) is not None
    assert evaluer_expression(expr, {"x": True}) is False
    expr = "(" * 300 + "x" + ")" * 300
    assert valider_expression(expr) is not None
    assert evaluer_expression(expr, {"x": True}) is False


# ─── valider_expression ─────────────────────────────────────────────────────


def test_valider_ok():
    assert valider_expression("sous_fertilisant == 'x'") is None
    assert valider_expression("re.match('a', sous_fertilisant or '') is None") is None
    assert valider_expression("(x or '').endswith(('/07', '/08'))") is None
    assert valider_expression("x in ['a', 'b'] or x in {'c'}") is None


def test_valider_rejette_vide():
    assert valider_expression("") is not None
    assert valider_expression("   ") is not None
    assert valider_expression(None) is not None


def test_valider_rejette_syntaxe():
    msg = valider_expression("1 +")
    assert msg is not None
    assert "syntaxe" in msg.lower()


def test_valider_rejette_motif_regex_invalide():
    msg = valider_expression("re.match('[', x) is None")
    assert msg is not None
    assert "motif" in msg


def test_valider_n_execute_aucune_recherche_regex(monkeypatch):
    def _ne_doit_pas_etre_appele(*_args):
        raise AssertionError("la validation ne doit pas lancer de recherche")

    for nom in ("match", "search", "fullmatch"):
        monkeypatch.setitem(
            expression_module._FONCTIONS_REGEX, nom, _ne_doit_pas_etre_appele
        )
    assert valider_expression("re.fullmatch('a', 'a') is not None") is None
    assert valider_expression("re.match('a', 'a') and re.search('a', x)") is None


def test_valider_n_execute_pas_l_expression():
    # Valide pour la grammaire mais leverait TypeError a l'evaluation :
    # la validation ne l'evalue pas.
    assert valider_expression("'a' < 1") is None


# ─── Non-regression sur le corpus des arbres reels ─────────────────────────

DATES = ["15/07", "01/08", "31/12"]


def _contextes(expr: str):
    arbre = ast.parse(expr, mode="eval")
    noms = sorted(
        {n.id for n in ast.walk(arbre) if isinstance(n, ast.Name) and n.id != "re"}
    )
    constantes = sorted(
        {
            n.value
            for n in ast.walk(arbre)
            if isinstance(n, ast.Constant) and isinstance(n.value, str)
        }
    )
    valeurs = [None, "", *constantes, "valeur_inconnue", *DATES]
    for combinaison in itertools.product(valeurs, repeat=len(noms)):
        yield dict(zip(noms, combinaison))


def _reference(expr: str, scope: dict) -> bool:
    globales = {"__builtins__": {}, "re": re}
    try:
        # eval de reference, limite au corpus versionne de confiance ci-dessous.
        return bool(eval(expr, globales, dict(scope)))  # noqa: S307
    except Exception:  # noqa: BLE001
        return False


def test_corpus_present():
    corpus = json.loads(CORPUS.read_text())
    assert len(corpus) == 29


@pytest.mark.parametrize("expr", sorted(json.loads(CORPUS.read_text())))
def test_corpus_meme_resultat_que_l_ancien_evaluateur(expr):
    assert valider_expression(expr) is None
    nb = 0
    for ctx in _contextes(expr):
        nb += 1
        assert evaluer_expression(expr, ctx) == _reference(expr, ctx), (expr, ctx)
    assert nb > 0

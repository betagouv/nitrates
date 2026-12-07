"""Commande auditer_expressions_arbres (refs #705)."""

import io

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from envergo.nitrates.models import DecisionTree

pytestmark = pytest.mark.django_db


def _arbre(*expressions):
    branches = [
        {
            "expression": expr,
            "valeur": f"v{i}",
            "regle": {"id": f"r{i}", "type": "libre"},
        }
        for i, expr in enumerate(expressions)
    ]
    return {
        "metadata": {"version": "test"},
        "arbre": {
            "noeud": {
                "type_noeud": "catalogue_parametre",
                "id": "q_param",
                "champ": "resultat",
                "branches": branches,
            }
        },
    }


def _creer(nom, statut, contenu):
    return DecisionTree.objects.create(
        name=nom, status=statut, contenu=contenu, contenu_yaml_brut=""
    )


def _run(*args):
    out = io.StringIO()
    call_command("auditer_expressions_arbres", *args, stdout=out, stderr=io.StringIO())
    return out.getvalue()


def test_arbres_sains_sortie_nulle():
    DecisionTree.objects.all().delete()
    _creer(
        "PAN",
        DecisionTree.STATUS_ACTIVE,
        _arbre("sous_fertilisant == 'a'", "(x or '').endswith(('/07', '/08'))"),
    )
    out = _run()
    assert "Total : 1 arbre(s), 2 expression(s), 0 refusée(s)" in out


def test_expression_refusee_dans_arbre_actif_echoue():
    DecisionTree.objects.all().delete()
    arbre = _creer("PAN", DecisionTree.STATUS_ACTIVE, _arbre("x == 'a'", "len(x) > 0"))
    with pytest.raises(CommandError, match="arbre actif"):
        _run()
    # La sortie detaillee est ecrite avant l'erreur.
    out = io.StringIO()
    with pytest.raises(CommandError):
        call_command("auditer_expressions_arbres", stdout=out)
    texte = out.getvalue()
    assert f"pk={arbre.pk}" in texte
    assert "« PAN »" in texte
    assert "noeud q_param" in texte
    assert "len(x) > 0" in texte


def test_expression_refusee_hors_actif_ne_fait_pas_echouer_sans_strict():
    DecisionTree.objects.all().delete()
    _creer("brouillon", DecisionTree.STATUS_DRAFT, _arbre("x[0] == 'a'"))
    out = _run()
    assert "1 refusée(s) dont 0 dans un arbre actif" in out
    with pytest.raises(CommandError, match="strict"):
        _run("--strict")


def test_filtre_par_statut():
    DecisionTree.objects.all().delete()
    _creer("actif", DecisionTree.STATUS_ACTIVE, _arbre("len(x)"))
    _creer("archive", DecisionTree.STATUS_ARCHIVE, _arbre("x == 'a'"))
    _creer("brouillon", DecisionTree.STATUS_DRAFT, _arbre("x == 'b'"))
    out = _run("--statut", "archive")
    assert "Total : 1 arbre(s)" in out
    out = _run("--statut", "archive", "draft")
    assert "Total : 2 arbre(s)" in out
    out = _run("--statut", "archive", "--statut", "draft")
    assert "Total : 2 arbre(s)" in out
    with pytest.raises(CommandError):
        _run("--statut", "active")


def test_avertissement_sous_chaine_sans_effet_sur_le_code_de_sortie():
    DecisionTree.objects.all().delete()
    _creer(
        "PAN",
        DecisionTree.STATUS_ACTIVE,
        _arbre("x in ('a')", "x not in ('a', 'b')", "x in ('c',)"),
    )
    out = _run("--strict")
    assert "virgule oubliée" in out
    assert "x in ('a')" in out
    assert "1 avertissement(s)" in out


def test_expressions_imbriquees_et_vides():
    DecisionTree.objects.all().delete()
    contenu = _arbre("x == 'a'")
    contenu["arbre"]["noeud"]["branches"][0]["noeud"] = {
        "type_noeud": "catalogue_parametre",
        "id": "q_fille",
        "branches": [{"expression": "x.upper()"}, {"expression": "  "}],
    }
    _creer("brouillon", DecisionTree.STATUS_DRAFT, contenu)
    out = _run()
    assert "2 expression(s), 1 refusée(s)" in out
    assert "noeud q_fille" in out
    assert "1 expression(s) vide(s) ignorée(s)" in out


def test_lecture_seule():
    DecisionTree.objects.all().delete()
    arbre = _creer("brouillon", DecisionTree.STATUS_DRAFT, _arbre("len(x)"))
    avant = DecisionTree.objects.values().get(pk=arbre.pk)
    _run()
    assert DecisionTree.objects.values().get(pk=arbre.pk) == avant
    assert DecisionTree.objects.count() == 1

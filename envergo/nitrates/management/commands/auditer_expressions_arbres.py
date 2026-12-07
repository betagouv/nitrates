"""Audit des expressions `catalogue_parametre` des arbres en base (refs #705).

Les expressions sont desormais interpretees selon une grammaire fermee
(cf. yaml_tree/expression.py). Cette commande liste, arbre par arbre, celles
que `valider_expression` refuse, pour les corriger avant ou apres un
deploiement. Elle signale aussi, sans effet sur le code de sortie, les tests
`in` / `not in` sur une chaine constante (test de sous-chaine, souvent une
virgule oubliee dans un tuple a un element).

Lecture seule : aucune ecriture en base.

Usage :
    python manage.py auditer_expressions_arbres                  # tous les arbres
    python manage.py auditer_expressions_arbres --statut active
    python manage.py auditer_expressions_arbres --statut draft archive --strict

Code de sortie non nul si un arbre ACTIF contient une expression refusee,
ou n'importe quel arbre avec --strict.
"""

import ast

from django.core.management.base import BaseCommand, CommandError

from envergo.nitrates.models import DecisionTree
from envergo.nitrates.yaml_tree.expression import valider_expression

STATUTS = [
    DecisionTree.STATUS_ACTIVE,
    DecisionTree.STATUS_DRAFT,
    DecisionTree.STATUS_ARCHIVE,
]


def iter_expressions(noeud, id_courant=None):
    """Produit (id du noeud englobant, expression) pour chaque valeur de cle
    `expression` de type chaine, a toute profondeur."""
    if isinstance(noeud, dict):
        if isinstance(noeud.get("id"), str):
            id_courant = noeud["id"]
        for cle, valeur in noeud.items():
            if cle == "expression" and isinstance(valeur, str):
                yield id_courant, valeur
            else:
                yield from iter_expressions(valeur, id_courant)
    elif isinstance(noeud, list):
        for element in noeud:
            yield from iter_expressions(element, id_courant)


def est_test_sous_chaine(expression: str) -> bool:
    """Vrai si l'expression contient un `in` / `not in` dont l'operande de
    droite est une chaine constante."""
    try:
        arbre = ast.parse(expression, mode="eval")
    except (SyntaxError, ValueError):
        return False
    for noeud in ast.walk(arbre):
        if not isinstance(noeud, ast.Compare):
            continue
        for operateur, droite in zip(noeud.ops, noeud.comparators):
            if (
                isinstance(operateur, (ast.In, ast.NotIn))
                and isinstance(droite, ast.Constant)
                and isinstance(droite.value, str)
            ):
                return True
    return False


class Command(BaseCommand):
    help = "Liste les expressions catalogue_parametre refusées par la grammaire."

    def add_arguments(self, parser):
        parser.add_argument(
            "--statut",
            action="extend",
            nargs="+",
            choices=STATUTS,
            help="Statut(s) d'arbre à auditer (répétable). Défaut : tous.",
        )
        parser.add_argument(
            "--strict",
            action="store_true",
            help="Échouer aussi pour une expression refusée hors arbre actif.",
        )

    def handle(self, *args, **options):
        statuts = options["statut"] or STATUTS
        qs = DecisionTree.objects.filter(status__in=statuts).order_by(
            "status", "scope", "name", "pk"
        )

        nb_arbres = nb_expressions = nb_refusees = nb_refusees_actives = 0
        nb_avertissements = nb_vides = 0

        for tree in qs.iterator():
            nb_arbres += 1
            refusees = []
            avertissements = []
            for id_noeud, expression in iter_expressions(tree.contenu):
                if not expression.strip():
                    nb_vides += 1
                    continue
                nb_expressions += 1
                erreur = valider_expression(expression)
                if erreur:
                    refusees.append((id_noeud, erreur))
                elif est_test_sous_chaine(expression):
                    avertissements.append((id_noeud, expression))

            if not refusees and not avertissements:
                continue

            entete = (
                f"Arbre pk={tree.pk} « {tree.name} » "
                f"(statut {tree.status}, périmètre {tree.scope})"
            )
            if refusees:
                self.stdout.write(
                    self.style.ERROR(f"{entete} : {len(refusees)} refusée(s)")
                )
            else:
                self.stdout.write(entete)
            for id_noeud, erreur in refusees:
                self.stdout.write(f"    - noeud {id_noeud or '?'} : {erreur}")
            for id_noeud, expression in avertissements:
                self.stdout.write(
                    self.style.WARNING(
                        f"    ! noeud {id_noeud or '?'} : {expression!r} : test "
                        f"de sous-chaîne, virgule oubliée ?"
                    )
                )

            nb_refusees += len(refusees)
            nb_avertissements += len(avertissements)
            if tree.status == DecisionTree.STATUS_ACTIVE:
                nb_refusees_actives += len(refusees)

        resume = (
            f"\nTotal : {nb_arbres} arbre(s), {nb_expressions} expression(s), "
            f"{nb_refusees} refusée(s) dont {nb_refusees_actives} dans un arbre "
            f"actif, {nb_avertissements} avertissement(s)"
        )
        if nb_vides:
            resume += f", {nb_vides} expression(s) vide(s) ignorée(s)"
        self.stdout.write(resume + ".")

        if nb_refusees_actives:
            raise CommandError(
                f"{nb_refusees_actives} expression(s) refusée(s) dans un arbre actif."
            )
        if options["strict"] and nb_refusees:
            raise CommandError(f"{nb_refusees} expression(s) refusée(s) (--strict).")

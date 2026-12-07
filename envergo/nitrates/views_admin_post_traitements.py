"""Éditeur des post-traitements d'un arbre (#703) : fragments htmx.

Les règles du bloc racine `post_traitements` s'éditent une par une dans un
formulaire (condition, PC, périodes), sans écrire de YAML. Chaque
enregistrement repose le bloc entier dans le draft, comme l'édition YAML du
bloc (`EditPostTraitementsView`), qui reste disponible en mode avancé.

Mêmes garde-fous que les autres endpoints d'édition : staff, arbre en draft,
verrou détenu par l'utilisateur.
"""

from __future__ import annotations

import copy

from django.http import HttpResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, render
from django.utils.decorators import method_decorator
from django.views import View

from envergo.nitrates.connexion import staff_member_required
from envergo.nitrates.models import DecisionTree
from envergo.nitrates.views_admin_yaml_edit import (
    _autres_arbres_actifs,
    _check_editable,
    _enregistrer_bloc_racine,
    _refresh_response,
    _regle_referentiel_choices,
)
from envergo.nitrates.yaml_admin.post_traitements_form import (
    REGIMES,
    analyser_condition,
    catalogue_variables,
    dates_connues,
    erreurs_de_la_regle,
    regle_depuis_post,
    regle_pour_formulaire,
    regles_pour_tableau,
    remplacer_regle,
)
from envergo.nitrates.yaml_tree.loader import load_referentiels
from envergo.nitrates.yaml_tree.post_traitements import (
    CLE_RACINE,
    POIDS_DEFAUT,
    valider_post_traitements,
)
from envergo.nitrates.yaml_tree.validator import _referentiels_depuis_orm

GABARIT_LISTE = "nitrates_admin/yaml_tree/_post_traitements_liste.html"
GABARIT_FORMULAIRE = "nitrates_admin/yaml_tree/forms/_post_traitement_form.html"
GABARIT_CONDITION = "nitrates_admin/yaml_tree/forms/_post_traitement_condition.html"


def _arbres_cascade(tree: DecisionTree) -> list[tuple[str, dict]]:
    """L'arbre édité puis les autres arbres actifs : leurs questions donnent
    les paramètres utilisables dans une condition."""
    return [(tree.name, tree.contenu)] + _autres_arbres_actifs(tree)


def _catalogue(tree: DecisionTree) -> list[dict]:
    return catalogue_variables(_arbres_cascade(tree), load_referentiels() or {})


def _choix_pc() -> list[dict]:
    """PC de base uniquement : une déclinaison géographique est choisie par
    le moteur selon la parcelle (#147), elle ne se cite pas dans un arbre."""
    declinaisons = {
        code
        for code, entree in (
            _referentiels_depuis_orm().get("codes_prescription") or {}
        ).items()
        if isinstance(entree, dict) and entree.get("variante_de")
    }
    return [
        c
        for c in _regle_referentiel_choices()["code_prescription"]
        if c["value"] not in declinaisons
    ]


def _bloc(tree: DecisionTree) -> list:
    bloc = (tree.contenu or {}).get(CLE_RACINE)
    return list(bloc) if isinstance(bloc, list) else []


def contexte_panneau(tree: DecisionTree) -> dict:
    """Contexte du tableau des règles (page de l'arbre et fragment htmx)."""
    libelles_pc = {c["value"]: c["libelle"] for c in _choix_pc()}
    regles = regles_pour_tableau(tree.contenu, _catalogue(tree), libelles_pc)
    return {
        "regles_pt": regles,
        "pt_poids_differents": len({r["poids"] for r in regles}) > 1,
        "pt_poids_defaut": POIDS_DEFAUT,
    }


def _refus(tree: DecisionTree, user) -> HttpResponse | None:
    err = _check_editable(tree, user)
    return HttpResponseForbidden(err) if err else None


@method_decorator(staff_member_required, name="dispatch")
class PostTraitementsListeView(View):
    """GET : le tableau des règles (retour depuis le formulaire)."""

    def get(self, request, tree_pk):
        tree = get_object_or_404(DecisionTree, pk=tree_pk)
        return render(
            request,
            GABARIT_LISTE,
            {
                "tree": tree,
                "is_editing": _check_editable(tree, request.user) is None,
                **contexte_panneau(tree),
            },
        )


@method_decorator(staff_member_required, name="dispatch")
class PostTraitementFormView(View):
    """GET : formulaire d'une règle (`?id=pt_…` pour l'éditer, sans id pour
    en créer une). POST : contrôle la règle, l'enregistre dans le bloc du
    draft et recharge la page ; en cas d'erreur, le formulaire revient avec
    la saisie et les messages (422)."""

    def _rendre(self, request, tree, regle, id_origine, erreurs, status=200):
        catalogue = _catalogue(tree)
        donnees = regle_pour_formulaire(regle)
        return render(
            request,
            GABARIT_FORMULAIRE,
            {
                "tree": tree,
                "regle": donnees,
                "id_origine": id_origine,
                "erreurs": erreurs,
                "catalogue": catalogue,
                "analyse": analyser_condition(donnees["si"], catalogue),
                "choix_pc": _choix_pc(),
                "regimes": REGIMES,
                "dates_connues": dates_connues(_arbres_cascade(tree)),
                "poids_defaut": POIDS_DEFAUT,
            },
            status=status,
        )

    def get(self, request, tree_pk):
        tree = get_object_or_404(DecisionTree, pk=tree_pk)
        refus = _refus(tree, request.user)
        if refus:
            return refus
        rid = request.GET.get("id") or ""
        regle = next(
            (r for r in _bloc(tree) if isinstance(r, dict) and r.get("id") == rid),
            None,
        )
        return self._rendre(request, tree, regle, rid if regle else "", [])

    def post(self, request, tree_pk):
        tree = get_object_or_404(DecisionTree, pk=tree_pk)
        refus = _refus(tree, request.user)
        if refus:
            return refus
        bloc = _bloc(tree)
        id_origine = (request.POST.get("id_origine") or "").strip()
        ids_pris = {r.get("id") for r in bloc if isinstance(r, dict)} - {id_origine}
        regle, erreurs = regle_depuis_post(request.POST, ids_pris)
        nouveau_bloc = remplacer_regle(bloc, regle, id_origine or None)
        contenu = copy.deepcopy(tree.contenu)
        contenu[CLE_RACINE] = nouveau_bloc
        if not erreurs:
            erreurs = erreurs_de_la_regle(
                valider_post_traitements(contenu, _referentiels_depuis_orm()),
                regle["id"],
            )
        if erreurs:
            return self._rendre(request, tree, regle, id_origine, erreurs, 422)
        _enregistrer_bloc_racine(
            tree,
            request.user,
            CLE_RACINE,
            nouveau_bloc,
            contenu,
            f"Post-traitement {regle['id']}",
        )
        return _refresh_response(request, f"Post-traitement {regle['id']} enregistré.")


@method_decorator(staff_member_required, name="dispatch")
class PostTraitementSupprimerView(View):
    """POST `?id=pt_…` : retire la règle du bloc."""

    def post(self, request, tree_pk):
        tree = get_object_or_404(DecisionTree, pk=tree_pk)
        refus = _refus(tree, request.user)
        if refus:
            return refus
        rid = request.GET.get("id") or request.POST.get("id") or ""
        bloc = _bloc(tree)
        nouveau_bloc = [
            r for r in bloc if not (isinstance(r, dict) and r.get("id") == rid)
        ]
        if len(nouveau_bloc) == len(bloc):
            return HttpResponse(status=404)
        contenu = copy.deepcopy(tree.contenu)
        if nouveau_bloc:
            contenu[CLE_RACINE] = nouveau_bloc
        else:
            contenu.pop(CLE_RACINE, None)
        _enregistrer_bloc_racine(
            tree,
            request.user,
            CLE_RACINE,
            nouveau_bloc,
            contenu,
            f"Suppression du post-traitement {rid}",
        )
        return _refresh_response(request, f"Post-traitement {rid} supprimé.")


@method_decorator(staff_member_required, name="dispatch")
class PostTraitementOrdreView(View):
    """POST `order=pt_a,pt_b,…` : nouvel ordre de déclaration des règles
    (glisser-déposer). L'ordre d'application reste poids croissant, puis cet
    ordre : il ne départage que des règles de même poids."""

    def post(self, request, tree_pk):
        tree = get_object_or_404(DecisionTree, pk=tree_pk)
        refus = _refus(tree, request.user)
        if refus:
            return refus
        bloc = _bloc(tree)
        par_id = {r.get("id"): r for r in bloc if isinstance(r, dict)}
        ordre = [i for i in (request.POST.get("order") or "").split(",") if i]
        if sorted(ordre) != sorted(par_id):
            return HttpResponse(
                "La liste des règles a changé, rechargez la page.", status=409
            )
        nouveau_bloc = [par_id[i] for i in ordre]
        contenu = copy.deepcopy(tree.contenu)
        contenu[CLE_RACINE] = nouveau_bloc
        _enregistrer_bloc_racine(
            tree,
            request.user,
            CLE_RACINE,
            nouveau_bloc,
            contenu,
            "Ordre des post-traitements",
        )
        return _refresh_response(request, "Ordre des post-traitements enregistré.")


@method_decorator(staff_member_required, name="dispatch")
class PostTraitementConditionView(View):
    """POST `si=…` (à la frappe) : diagnostic de la condition saisie
    (syntaxe, paramètres et valeurs inconnus, lecture en français). Ne
    modifie rien."""

    def post(self, request, tree_pk):
        tree = get_object_or_404(DecisionTree, pk=tree_pk)
        return render(
            request,
            GABARIT_CONDITION,
            {"analyse": analyser_condition(request.POST.get("si"), _catalogue(tree))},
        )

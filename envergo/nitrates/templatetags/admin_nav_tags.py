"""Navigation de l'admin nitrates (#713) : menu des arbres actifs de la barre
du haut, liens vers les PC."""

from django import template
from django.urls import reverse

from envergo.nitrates.onglet import onglet_arbre

register = template.Library()


@register.simple_tag
def arbres_actifs():
    """Arbres actifs pour le menu de la barre (#717) : PAN d'abord, puis
    PAR et ZAR par region. [{pk, titre, url}]."""
    from envergo.nitrates.models import DecisionTree

    arbres = DecisionTree.objects.filter(status=DecisionTree.STATUS_ACTIVE).only(
        "pk", "name", "scope", "region_code", "status"
    )
    rang = {
        DecisionTree.SCOPE_NATIONAL: 0,
        DecisionTree.SCOPE_REGION: 1,
        DecisionTree.SCOPE_ZAR: 2,
    }
    base = reverse("nitrates_admin_yaml_tree")
    return [
        {"pk": t.pk, "titre": onglet_arbre(t)["titre"], "url": f"{base}?tree_id={t.pk}"}
        for t in sorted(
            arbres, key=lambda t: (rang.get(t.scope, 9), t.region_code or "", t.pk)
        )
    ]


@register.simple_tag
def arbres_touches_par_suppression(objets):
    """Page de confirmation de suppression de PC (#715) : arbres et feuilles
    d'ou chaque PC sera retiree. [{pc, arbres}] ; PC citee nulle part omise."""
    from envergo.nitrates.yaml_admin.suppression_pc import arbres_touches

    if objets is None:
        return []
    if not hasattr(objets, "__iter__"):
        objets = [objets]
    resultat = []
    for pc in objets:
        arbres = arbres_touches(pc.identifiant)
        if arbres:
            resultat.append({"pc": pc, "arbres": arbres})
    return resultat

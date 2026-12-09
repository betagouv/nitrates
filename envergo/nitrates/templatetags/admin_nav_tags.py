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

"""Tableau de bord KPI interne (#640) : le rapport hebdo en fenetre glissante
(7, 30, 90 jours, tout). Lecture seule, cf. kpi.rapport."""

from django.shortcuts import render
from django.utils import timezone

from envergo.nitrates import kpi
from envergo.nitrates.connexion import staff_member_required


@staff_member_required
def kpi_index(request):
    cle = request.GET.get("periode", kpi.PERIODE_DEFAUT)
    if cle not in kpi.PERIODES:
        cle = kpi.PERIODE_DEFAUT
    avec_equipe = request.GET.get("equipe") == "1"
    return render(
        request,
        "nitrates_admin/kpi/index.html",
        {
            "periode": cle,
            "periodes": [(c, libelle) for c, (_j, libelle) in kpi.PERIODES.items()],
            "periode_libelle": kpi.PERIODES[cle][1],
            "avec_equipe": avec_equipe,
            "r": kpi.rapport(cle, avec_equipe),
            # date d'export imprimee dans le PDF (remise a l'heure au clic)
            "genere_le": timezone.localtime(),
        },
    )

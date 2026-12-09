"""Raccourcis admin autour des PC (#713)."""

from django.shortcuts import redirect
from django.urls import reverse
from django.utils.http import urlencode

from envergo.nitrates.connexion import staff_member_required


@staff_member_required
def pc_par_identifiant(request, identifiant):
    """`/admin/nitrates/pc/<identifiant>/` : fiche de la PC. Les arbres ne
    connaissent que l'identifiant ; inconnu = recherche dans la liste (#716)."""
    from envergo.nitrates.models import CodePrescription

    pk = (
        CodePrescription.objects.filter(identifiant=identifiant)
        .values_list("pk", flat=True)
        .first()
    )
    if pk:
        return redirect("admin:nitrates_codeprescription_change", pk)
    url = reverse("admin:nitrates_codeprescription_changelist")
    return redirect(f"{url}?{urlencode({'q': identifiant})}")

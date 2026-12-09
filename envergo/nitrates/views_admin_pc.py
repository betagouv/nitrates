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


def _pc(ident):
    from envergo.nitrates.models import CodePrescription

    ident = str(ident or "").strip()
    if not ident:
        return None
    qs = CodePrescription.objects
    if ident.isdigit():
        return qs.filter(pk=ident).first()
    return qs.filter(identifiant=ident).first()


@staff_member_required
def comparer_pc(request):
    """Fragment HTML : la PC `a` et la PC `b` cote a cote (#714).

    POST `blocs` (JSON de l'editeur) : la PC `a` telle qu'en cours de
    modification, pas encore enregistree. Lecture seule : aucune ecriture,
    l'autre PC n'est jamais modifiable d'ici."""
    import json

    from django.http import Http404
    from django.shortcuts import render

    from envergo.nitrates import comparaison_pc
    from envergo.nitrates.sources_pc import blocs_affiches

    params = request.POST if request.method == "POST" else request.GET
    a, b = _pc(params.get("a")), _pc(params.get("b"))
    if a is None or b is None:
        raise Http404("PC introuvable")
    blocs_a = a.blocs
    brut = params.get("blocs")
    if brut:
        try:
            blocs_a = json.loads(brut)
        except ValueError:
            pass
    lignes = comparaison_pc.lignes(
        blocs_affiches(blocs_a, a.sources_reglementaires), b.blocs_affiches
    )
    return render(
        request,
        "admin/nitrates/codeprescription/_comparaison.html",
        {
            "a": a,
            "b": b,
            "en_cours": bool(brut),
            "groupes": comparaison_pc.grouper(lignes),
            "resume": comparaison_pc.resume(lignes),
        },
    )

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


def _geo_resolution(params):
    """Geo pour laquelle resoudre une PC : celle de l'arbre affiche (`tree`),
    sinon `region` / `zar` explicites. Rend (region_code, en_zar, libelle)."""
    from envergo.nitrates.models import DecisionTree
    from envergo.nitrates.templatetags.nitrates_tags import libelle_region

    region, en_zar = (params.get("region") or "").strip(), params.get("zar") == "1"
    tree_id = (params.get("tree") or "").strip()
    if tree_id.isdigit():
        tree = DecisionTree.objects.filter(pk=tree_id).first()
        if tree is not None:
            region = tree.region_code or ""
            en_zar = tree.scope == DecisionTree.SCOPE_ZAR
    if not region:
        return "", False, ""
    libelle = libelle_region(region) or region
    return region, en_zar, f"ZAR {libelle}" if en_zar else libelle


@staff_member_required
def pc_resolution(request):
    """JSON : ce que devient un code de PC ecrit dans un arbre, une fois passe
    par le resolveur du simulateur (#757).

    Une feuille cite des codes de base (pc12). La PC affichee depend de la geo
    : fusion des composants presents sur la feuille, puis declinaison
    regionale ou ZAR (cf. yaml_tree/prescriptions.py). Parametres : `code` (le
    code survole), `groupe` (codes de la feuille, separes par des virgules),
    `tree` (arbre affiche) ou `region` + `zar`. Lecture seule."""
    from django.http import JsonResponse

    from envergo.nitrates.constants import SCOPE_ZAR
    from envergo.nitrates.templatetags.nitrates_tags import libelle_region
    from envergo.nitrates.yaml_admin.usages_pc import referentiel_pc
    from envergo.nitrates.yaml_tree.prescriptions import _appliquer_fusions, _decliner

    code = (request.GET.get("code") or "").strip()
    if not code:
        return JsonResponse({"erreur": "code manquant"}, status=400)
    groupe = [c.strip() for c in (request.GET.get("groupe") or "").split(",")]
    groupe = [c for c in dict.fromkeys(groupe) if c]
    if code not in groupe:
        groupe.append(code)
    region, en_zar, libelle_geo = _geo_resolution(request.GET)

    ref = referentiel_pc()
    # 1. fusion : le code est-il absorbe par une redaction combinee ?
    apres_fusion = _appliquer_fusions(groupe, ref)
    fusion = None
    intermediaire = code
    if code not in apres_fusion:
        for candidat in apres_fusion:
            composants = (ref.get(candidat) or {}).get("composants_fusion") or []
            if code in composants:
                intermediaire = candidat
                fusion = {"code": candidat, "composants": sorted(composants)}
                break
    # 2. declinaison pour la geo de l'arbre
    resolue = _decliner(intermediaire, ref, region or None, en_zar)

    # Sans geo (arbre national), on liste ce que la PC devient ailleurs.
    declinaisons = []
    for ident, data in sorted(ref.items()):
        if data.get("variante_de") != intermediaire:
            continue
        zone = libelle_region(data.get("region_code")) or data.get("region_code") or ""
        if zone and data.get("scope") == SCOPE_ZAR:
            zone = f"ZAR {zone}"
        declinaisons.append({"code": ident, "zone": zone})

    return JsonResponse(
        {
            "code": code,
            "connue": code in ref,
            "geo": libelle_geo,
            "fusion": fusion,
            "resolue": resolue,
            "differe": resolue != code,
            "declinaisons": declinaisons,
        }
    )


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

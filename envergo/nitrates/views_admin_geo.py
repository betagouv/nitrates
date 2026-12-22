"""Données géographiques visibles dans l'admin (#721).

Une page, trois onglets, chacun en double panneau carte Leaflet + tableau :

- Cartes SIG (geodata Map / Zone : ZV, ZAR, RPG...) : les zones d'une carte,
  géométries simplifiées, limitées à l'emprise affichée ;
- Départements : contours, statut d'ouverture du simulateur ;
- Zones par commune : les zonages résolus par code INSEE depuis des CSV du
  code (zones maïs Bretagne, zones Est Grand Est, montagne, note 5...),
  c'est-à-dire les références des nœuds catalogue. Les contours de communes
  viennent du WFS IGN (ADMIN EXPRESS) côté navigateur ; le serveur rend la
  valeur de chaque commune avec le MÊME résolveur que le simulateur.

Lecture seule.
"""

import json

from django.db import connection
from django.db.models import Count, Sum
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_POST

from envergo.nitrates.connexion import staff_member_required

# Etendue affichee par defaut pour chaque zonage communal : une region
# (r<code>), ou tout le zonage (TOUT) quand il s'etend sur plusieurs regions
# sans etre trop lourd a charger.
TOUT = "tout"
ZONE_PAR_DEFAUT = {
    "zone_mais_bretagne": "r53",
    "zone_selune_couesnon_normandie": "r28",
    "zone_territoire_normandie": "r28",
    "zone_grand_est_1": "r44",
    "zone_grand_est_2": "r44",
    "zone_note_5": TOUT,
    "zone_montagne_d113_14": "r84",
    "zonage_prairie_III": "r76",
    "zone_note_7_montagne": "r76",
    "zone_note_7_vs_note_6": "r76",
}
REFERENCES_MONTAGNE = (
    "zone_montagne_d113_14",
    "zonage_prairie_III",
    "zone_note_7_montagne",
    "zone_note_7_vs_note_6",
)
# References resolues sur un point SIG, pas sur la commune : onglet Cartes.
REFERENCES_SIG = {"zone_vulnerable_nitrates"}

# Garde-fous : nombre d'entites renvoyees d'un coup.
MAX_ZONES_GEOJSON = 2500
MAX_ZONES_TABLE = 1000
MAX_CODES = 40000  # France entiere : ~35 000 communes


def references_communales():
    from envergo.nitrates.yaml_admin.catalogue_refs import CATALOGUE_RESOLVERS

    return [r for r in CATALOGUE_RESOLVERS if r.reference not in REFERENCES_SIG]


def _resolveur(reference):
    for r in references_communales():
        if r.reference == reference:
            return r
    return None


def departements_du_zonage(reference):
    """Departements ou le zonage a au moins une commune : ceux qu'on charge
    pour l'option « Tout le zonage » (un zonage peut couvrir plusieurs
    regions, ex note 5 : PACA, Occitanie et 5 departements)."""
    from envergo.nitrates.models import DepartementOuverture

    connus = set(DepartementOuverture.objects.values_list("code", flat=True))
    deps = set()
    if reference == "zone_note_5":
        from envergo.nitrates.zonage_note_5 import _codes_note_5

        regions, departements = _codes_note_5()
        deps = set(departements) | set(
            DepartementOuverture.objects.filter(region_code__in=regions).values_list(
                "code", flat=True
            )
        )
    elif reference in ("zone_grand_est_1", "zone_grand_est_2"):
        from envergo.nitrates.zonage_zones_est import _mapping

        zone = _mapping()["est_1" if reference.endswith("_1") else "est_2"]
        deps = set(zone["departements"]) | {c[:2] for c in zone["communes"]}
    elif reference == "zone_mais_bretagne":
        from envergo.nitrates.zonage_zones_mais_bretagne import _mapping

        deps = {c[:2] for c in _mapping()}
    elif reference == "zone_selune_couesnon_normandie":
        from envergo.nitrates.zonage_normandie import _communes_selune_couesnon

        deps = {c[:2] for c in _communes_selune_couesnon()}
    elif reference == "zone_territoire_normandie":
        from envergo.nitrates.zonage_normandie import _territoires

        data = _territoires()
        deps = set(data["departements"]) | {c[:2] for c in data["communes"]}
    elif reference in REFERENCES_MONTAGNE:
        from envergo.nitrates.zonage_montagne import _mapping

        deps = {d["departement"] for d in _mapping().values() if d["montagne"]}
    return sorted(deps & connus) if connus else sorted(deps)


def _regions():
    """[{code, label, departements: [{code, nom, ouvert}]}] depuis la table
    d'ouverture (une ligne par departement)."""
    from envergo.nitrates.models import DepartementOuverture

    regions = {}
    for d in DepartementOuverture.objects.order_by("region_label", "code"):
        r = regions.setdefault(
            d.region_code,
            {"code": d.region_code, "label": d.region_label, "departements": []},
        )
        r["departements"].append({"code": d.code, "nom": d.nom, "ouvert": d.est_ouvert})
    return sorted(regions.values(), key=lambda r: r["label"])


@staff_member_required
def index(request):
    from envergo.geodata.models import Map

    cartes = (
        Map.objects.annotate(nb_zones=Count("zones"), nb_points=Sum("zones__npoints"))
        .order_by("map_type", "-is_active", "name")
        .values(
            "id",
            "name",
            "display_name",
            "map_type",
            "is_active",
            "nb_zones",
            "nb_points",
            "import_status",
        )
    )
    references = [
        {
            "reference": r.reference,
            "label": r.label,
            "description": r.description,
            "valeurs": list(r.valeurs_branches),
            "zone_defaut": ZONE_PAR_DEFAUT.get(r.reference, TOUT),
            "departements": departements_du_zonage(r.reference),
        }
        for r in references_communales()
    ]
    onglet = request.GET.get("onglet", "communes")
    if onglet not in ("cartes", "departements", "communes"):
        onglet = "communes"
    return render(
        request,
        "nitrates_admin/geo/index.html",
        {
            "onglet": onglet,
            "cartes": list(cartes),
            "references": references,
            "regions": _regions(),
            "config": {
                "references": references,
                "regions": _regions(),
                "carte_initiale": request.GET.get("carte", ""),
                "reference_initiale": request.GET.get("reference", ""),
                "zone_initiale": request.GET.get("region", ""),
            },
        },
    )


def _bbox(request):
    """(ouest, sud, est, nord) depuis ?bbox=, ou None."""
    brut = request.GET.get("bbox", "")
    try:
        valeurs = [float(v) for v in brut.split(",")]
    except ValueError:
        return None
    return valeurs if len(valeurs) == 4 else None


def _tolerance(request, defaut=0.002):
    """Simplification adaptee au zoom : ~1 pixel a l'ecran."""
    try:
        zoom = int(request.GET.get("zoom", ""))
    except ValueError:
        return defaut
    return max(0.00002, 360 / (256 * 2**zoom))


def _attributs(attrs):
    if isinstance(attrs, str):
        try:
            attrs = json.loads(attrs)
        except ValueError:
            return {}
    return attrs or {}


@staff_member_required
def carte_geojson(request, pk):
    """Zones d'une carte SIG dans l'emprise affichee, simplifiees au zoom."""
    from envergo.geodata.models import Map

    if not Map.objects.filter(pk=pk).exists():
        raise Http404("Carte introuvable")
    bbox = _bbox(request)
    sql = """
        SELECT z.id,
               ST_AsGeoJSON(ST_SimplifyPreserveTopology(z.geometry::geometry, %s), 6),
               z.attributes, z.area, z.npoints
        FROM geodata_zone z
        WHERE z.map_id = %s
    """
    params = [_tolerance(request), pk]
    if bbox:
        sql += " AND z.geometry && ST_MakeEnvelope(%s, %s, %s, %s, 4326)"
        params += bbox
    sql += " ORDER BY z.id LIMIT %s"
    params.append(MAX_ZONES_GEOJSON + 1)
    with connection.cursor() as cur:
        cur.execute(sql, params)
        lignes = cur.fetchall()
    features = [
        {
            "type": "Feature",
            "id": zid,
            "geometry": json.loads(geom) if geom else None,
            "properties": {
                "id": zid,
                "attributs": _attributs(attrs),
                "surface": area,
                "points": npoints,
            },
        }
        for zid, geom, attrs, area, npoints in lignes[:MAX_ZONES_GEOJSON]
        if geom
    ]
    return JsonResponse(
        {
            "type": "FeatureCollection",
            "features": features,
            "tronque": len(lignes) > MAX_ZONES_GEOJSON,
        }
    )


@staff_member_required
def carte_zones(request, pk):
    """Tableau des zones d'une carte (sans geometrie) + emprise globale."""
    from envergo.geodata.models import Map

    carte = Map.objects.filter(pk=pk).first()
    if carte is None:
        raise Http404("Carte introuvable")
    with connection.cursor() as cur:
        cur.execute(
            """
            SELECT z.id, z.attributes, z.area, z.npoints,
                   ST_XMin(b), ST_YMin(b), ST_XMax(b), ST_YMax(b)
            FROM (
                SELECT id, attributes, area, npoints,
                       ST_Envelope(geometry::geometry) AS b
                FROM geodata_zone WHERE map_id = %s ORDER BY id LIMIT %s
            ) z
            """,
            [pk, MAX_ZONES_TABLE + 1],
        )
        lignes = cur.fetchall()
        cur.execute(
            "SELECT ST_XMin(e), ST_YMin(e), ST_XMax(e), ST_YMax(e) FROM "
            "(SELECT ST_Extent(geometry::geometry) e FROM geodata_zone "
            "WHERE map_id = %s) t",
            [pk],
        )
        emprise = cur.fetchone()
        cur.execute("SELECT count(*) FROM geodata_zone WHERE map_id = %s", [pk])
        total = cur.fetchone()[0]
    zones = [
        {
            "id": zid,
            "attributs": _attributs(attrs),
            "surface": area,
            "points": npoints,
            "emprise": [x1, y1, x2, y2],
        }
        for zid, attrs, area, npoints, x1, y1, x2, y2 in lignes[:MAX_ZONES_TABLE]
    ]
    return JsonResponse(
        {
            "carte": {
                "id": carte.pk,
                "nom": carte.display_name or carte.name,
                "type": carte.get_map_type_display() if carte.map_type else "",
                "actif": carte.is_active,
            },
            "total": total,
            "zones": zones,
            "tronque": len(lignes) > MAX_ZONES_TABLE,
            "emprise": list(emprise) if emprise and emprise[0] is not None else None,
        }
    )


def _reponse_gpkg(cartes, nom):
    from envergo.nitrates.export_sig import ExportImpossible, fichier_gpkg

    try:
        fichier = fichier_gpkg(cartes)
    except ExportImpossible as e:
        return HttpResponse(
            str(e), status=500, content_type="text/plain; charset=utf-8"
        )
    date = timezone.localdate().isoformat()
    return FileResponse(
        fichier,
        as_attachment=True,
        filename=f"{nom}_{date}.gpkg",
        content_type="application/geopackage+sqlite3",
    )


@staff_member_required
def carte_export(request, pk):
    """Une carte SIG en GeoPackage, geometries completes (pour QGIS)."""
    from envergo.geodata.models import Map

    carte = Map.objects.filter(pk=pk).first()
    if carte is None:
        raise Http404("Carte introuvable")
    from envergo.nitrates.export_sig import nom_fichier

    return _reponse_gpkg([carte], nom_fichier(carte))


@staff_member_required
def cartes_export(request):
    """Toutes les cartes SIG dans un seul GeoPackage, une couche par carte."""
    from envergo.geodata.models import Map

    cartes = list(Map.objects.filter(zones__isnull=False).distinct().order_by("pk"))
    if not cartes:
        raise Http404("Aucune carte avec des zones")
    return _reponse_gpkg(cartes, "couches_sig_nitrates")


@staff_member_required
def departements_geojson(request):
    """Contours des departements (simplifies) + statut d'ouverture."""
    from envergo.nitrates.models import DepartementOuverture

    ouverture = {
        d.code: d
        for d in DepartementOuverture.objects.all().only(
            "code", "nom", "region_code", "region_label", "est_ouvert"
        )
    }
    with connection.cursor() as cur:
        cur.execute(
            """
            SELECT department,
                   ST_AsGeoJSON(ST_SimplifyPreserveTopology(geometry::geometry, %s), 5)
            FROM geodata_department WHERE geometry IS NOT NULL
            """,
            [_tolerance(request, 0.005)],
        )
        lignes = cur.fetchall()
    from envergo.geodata.models import DEPARTMENT_CHOICES

    noms_geodata = {c: lib.rsplit(" (", 1)[0] for c, lib in DEPARTMENT_CHOICES}
    features = []
    for code, geom in lignes:
        d = ouverture.get(code)
        features.append(
            {
                "type": "Feature",
                "geometry": json.loads(geom),
                "properties": {
                    "code": code,
                    "nom": (d.nom if d else "") or noms_geodata.get(code, ""),
                    "region": d.region_label if d else "",
                    "ouvert": bool(d and d.est_ouvert),
                },
            }
        )
    return JsonResponse({"type": "FeatureCollection", "features": features})


def _valeur(v):
    from envergo.nitrates.yaml_admin.catalogue_refs import CATALOGUE_NON_RESOLVABLE

    if v is CATALOGUE_NON_RESOLVABLE:
        return "non résolu"
    if v is None:
        return "aucune"
    return str(v)


def codes_source(reference):
    """Codes INSEE listes explicitement dans le CSV source d'un zonage, pour
    reperer ceux qui n'existent pas (ou plus) sur la carte des communes."""
    if reference == "zone_mais_bretagne":
        from envergo.nitrates.zonage_zones_mais_bretagne import _mapping

        return set(_mapping())
    if reference in ("zone_grand_est_1", "zone_grand_est_2"):
        from envergo.nitrates.zonage_zones_est import _mapping

        zone = "est_1" if reference.endswith("_1") else "est_2"
        return set(_mapping()[zone]["communes"])
    if reference == "zone_selune_couesnon_normandie":
        from envergo.nitrates.zonage_normandie import _communes_selune_couesnon

        return set(_communes_selune_couesnon())
    if reference == "zone_territoire_normandie":
        from envergo.nitrates.zonage_normandie import _territoires

        return set(_territoires()["communes"])
    if reference in REFERENCES_MONTAGNE:
        from envergo.nitrates.zonage_montagne import _mapping

        return {c for c, d in _mapping().items() if d["montagne"]}
    return set()


@staff_member_required
@require_POST
def communes_valeurs(request):
    """POST reference + codes (INSEE, separes par des virgules) + departements :
    valeur de chaque commune par le resolveur du simulateur, et codes du CSV
    source absents de la carte sur ces departements."""
    from envergo.nitrates.yaml_admin.catalogue_refs import ResolveContext

    resolveur = _resolveur(request.POST.get("reference", ""))
    if resolveur is None:
        raise Http404("Référence inconnue")
    codes = [c.strip() for c in request.POST.get("codes", "").split(",") if c.strip()]
    codes = codes[:MAX_CODES]
    departements = {
        d.strip() for d in request.POST.get("departements", "").split(",") if d.strip()
    }
    valeurs = {
        code: _valeur(resolveur.resolve(ResolveContext(code_insee=code, lng_lat=None)))
        for code in codes
    }
    connus = set(codes)
    hors_carte = sorted(
        c
        for c in codes_source(resolveur.reference)
        if c not in connus and any(c.startswith(d) for d in departements)
    )
    return JsonResponse(
        {
            "reference": resolveur.reference,
            "valeurs": valeurs,
            "source_hors_carte": hors_carte,
        }
    )

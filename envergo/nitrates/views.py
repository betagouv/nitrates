import json
import logging
from functools import wraps

from django.conf import settings
from django.contrib.gis.geos import Point
from django.http import HttpResponsePermanentRedirect, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils.decorators import method_decorator
from django.views.decorators.cache import cache_page
from django.views.decorators.gzip import gzip_page
from django.views.generic import View

from envergo.geodata.models import MAP_TYPES, Zone
from envergo.nitrates import usage
from envergo.nitrates.bassins import (
    bassin_code_from_attributes,
    bassin_label_from_attributes,
)
from envergo.nitrates.contenu_rich.compilateur import resume_texte
from envergo.nitrates.form_backfill import backfill_form_fields
from envergo.nitrates.models import CodePrescription, DecisionTree, MoulinetteNitrates
from envergo.nitrates.models_ouverture import (
    departement_du_point,
    departement_est_ouvert,
)
from envergo.nitrates.models_usage import MesureUsage
from envergo.nitrates.onglet import onglet_simulation
from envergo.nitrates.permissions import can_access_closed_departments
from envergo.nitrates.regions import region_for_department
from envergo.nitrates.yaml_tree import load_active_tree, load_referentiels
from envergo.nitrates.zonage_normandie import (
    est_zone_selune_couesnon_normandie,
    territoire_normandie,
)
from envergo.nitrates.zonage_zones_est import est_zone_grand_est_1, est_zone_grand_est_2
from envergo.nitrates.zonage_zones_mais_bretagne import zone_mais_bretagne

logger = logging.getLogger(__name__)


def _cache_in_prod(seconds):
    """Decorateur cache_page activé uniquement quand DEBUG=False (prod).
    En dev (DEBUG=True), no-op : pas de cache, refresh instantané quand
    on modifie un referentiel cote ORM ou un YAML.
    """
    if settings.DEBUG:

        def _noop(view):
            return view

        return _noop
    return cache_page(seconds)


def _sans_query_string(view):
    """Redirige (301) vers l'adresse nue toute requête qui porte une query
    string, avant le cache et tout calcul.

    Pour les couches GeoJSON : la réponse ne dépend d'aucun paramètre, et
    cache_page met la query string dans sa clé. On garde une seule entrée de
    cache par couche (le calcul à l'import est suivi par la carte #206).
    refs #705
    """

    @wraps(view)
    def _vue(request, *args, **kwargs):
        if request.META.get("QUERY_STRING"):
            return HttpResponsePermanentRedirect(request.path)
        return view(request, *args, **kwargs)

    return _vue


# Mapping pour le recap des QC repondues (rendu dans le panneau gauche apres
# que l'utilisateur a repondu via le mini-form du panneau droit). Donne le
# texte de la question et le libelle humain de chaque valeur.
# Si on ajoute de nouveaux champs subsidiaires dans l'arbre, les ajouter ici.
_QC_LIBELLES = {
    "plan_epandage": {
        "texte": "Plan d'épandage",
        "choix": {
            "icpe_a": "À autorisation (ICPE A)",
            "icpe_e": "À enregistrement (ICPE E)",
            "icpe_d": "À déclaration (ICPE D)",
            "non_concerne": "Non concerné",
        },
    },
    "effluents_peu_charges": {
        "texte": "Effluents peu chargés",
        "choix": {
            "oui": "Oui",
            "non": "Non",
        },
    },
}


class HomeView(View):
    """Racine `/` : sert le meme simulateur que `/simulateur/`, mais en
    mode "alpha-testeur public" -> sans les panneaux debug et avec le
    bandeau "site en construction".

    Acces : ouvert sans connexion quand NITRATES_ROOT_OUVERT=True (le
    middleware RequireLoginEverywhere exempte alors `/`). Sinon, reste
    derriere le lockdown ProConnect comme le reste du site.

    On delegue tout a `MoulinetteView.get()` (via des flags surchargeables)
    pour eviter toute duplication de logique avec `/simulateur/`.
    """

    def get(self, request, *args, **kwargs):
        # Import retarde pour eviter d'instancier MoulinetteView avant que
        # ses dependances (referentiels DB, etc.) soient chargees.
        view = MoulinetteView()
        view.force_debug = False  # jamais de panneaux debug sur le root public
        view.is_building = True  # bandeau "site en construction"
        view.geo_appliquee = True  # root public : on borne au perimetre ouvert
        return view.get(request, *args, **kwargs)


class AideDefinitionsView(View):
    """Page « Aide & définitions » (cartes #110 / #288).

    Contenu 100% DB : les ContenuRichDSFR de type `definition`, groupés par
    catégorie (sections du design Coralie), + les éventuelles entrées FAQ
    (clés `faq.*`) en accordéons. Publique (exemptée du lockdown quand
    NITRATES_ROOT_OUVERT, cf. middleware)."""

    def get(self, request, *args, **kwargs):
        from envergo.nitrates.contenu_rich.compilateur import compile_dsfr
        from envergo.nitrates.contenu_rich.glossaire import load_definitions
        from envergo.nitrates.models_contenu_rich import (
            CATEGORIES_DEFINITION,
            TYPE_GENERAL,
            ContenuRichDSFR,
        )

        par_categorie = {code: [] for code, _ in CATEGORIES_DEFINITION}
        sans_categorie = []
        for d in load_definitions():
            # id_prefix DISTINCT par définition : deux accordéons « détail
            # réglementaire » sur la même page ne doivent jamais partager un
            # id/aria-controls (carte #157). niveau_base=4 : h1 page > h2
            # section > h3 terme (rendus par le template) > h4 foldables.
            html = compile_dsfr(
                d.liste_blocs, niveau_base=4, id_prefix=f"def-{d.ancre}"
            )
            entree = {"titre": d.titre_public, "ancre": d.ancre, "html": html}
            if d.categorie in par_categorie:
                par_categorie[d.categorie].append(entree)
            else:
                sans_categorie.append(entree)

        # Pictos SVG de la designeuse (batch 2 #110) : fichiers exportés du
        # Figma, palette DSFR (#000091 / #E1000F / #ECECFE), rendus en <img>.
        icones = {
            "fertilisants-effluents": "nitrates/icones_definitions/leaf.svg",
            "azote-bilans": "nitrates/icones_definitions/environment.svg",
            "pratique-documents": "nitrates/icones_definitions/document.svg",
            "reglementation-zonage": "nitrates/icones_definitions/map.svg",
        }
        sections = [
            {
                "code": code,
                "titre": libelle,
                "icone": icones.get(code, ""),
                "definitions": sorted(par_categorie[code], key=lambda e: e["titre"]),
            }
            for code, libelle in CATEGORIES_DEFINITION
            if par_categorie[code]
        ]
        # Filet de sécurité : une définition sans catégorie reste visible
        # (section « Autres définitions ») plutôt que silencieusement absente.
        if sans_categorie:
            sections.append(
                {
                    "code": "autres",
                    "titre": "Autres définitions",
                    "icone": "",
                    "definitions": sorted(sans_categorie, key=lambda e: e["titre"]),
                }
            )

        faqs = [
            {
                "titre": c.titre_public or c.libelle_admin,
                "ancre": f"faq-{c.ancre}",
                "html": compile_dsfr(
                    c.liste_blocs, niveau_base=4, id_prefix=f"faq-{c.ancre}"
                ),
            }
            for c in ContenuRichDSFR.objects.filter(
                cle__startswith="faq.", type_contenu=TYPE_GENERAL
            )
        ]

        return render(
            request,
            "nitrates/definitions.html",
            {
                "sections": sections,
                "faqs": faqs,
                # Bandeau « site en construction » : cohérent avec le root
                # public d'où provient la navigation (cf. HomeView).
                "is_building": True,
            },
        )


class PrescriptionDetailView(View):
    """Page publique d'un code de prescription (#147, demande juristes).

    Sert n'importe quel PC (base, déclinaison géographique, fusion) par son
    identifiant, pour que les rédactions puissent pointer l'une vers l'autre
    par lien direct (ex « voir PC11 Grand Est » -> /prescription/pc11_ge/).
    Contenu réglementaire public, même nature que /api/referentiels/ ;
    exempté du lockdown quand le root public est ouvert (cf. middleware).
    """

    def get(self, request, identifiant):
        pc = get_object_or_404(CodePrescription, identifiant=identifiant)
        blocs = pc.blocs_affiches
        # Meta description propre a chaque PC (#290, SEO).
        description = f"Prescription conditionnée {pc.identifiant.upper()}"
        if pc.mots_cles:
            description += f" : {pc.mots_cles}"
        resume = resume_texte(blocs, max_car=140)
        if resume:
            description += f". {resume}"
        return render(
            request,
            "nitrates/prescription_detail.html",
            {"pc": pc, "blocs": blocs or None, "meta_description": description},
        )


# Le plus externe : la redirection court-circuite cache_page.
@method_decorator(_sans_query_string, name="dispatch")
@method_decorator(_cache_in_prod(60 * 60 * 24), name="dispatch")
@method_decorator(gzip_page, name="dispatch")
class ZoneVulnerableGeoJSONView(View):
    """Renvoie les polygones ZV nitrates au format GeoJSON.

    Geometrie simplifiees via ST_SimplifyPreserveTopology pour rester
    raisonnable a charger cote client (sinon ~90 MB pour 8 polygones nationaux
    avec leur précision originale au mètre).

    Mis en cache 24h : les ZV ne changent qu'au rythme des arretes
    prefectoraux (pas plus d'une fois par an en pratique). La simplification
    PostGIS sur les polygones de 100k km2 coûte ~7s sans cache.

    Format : FeatureCollection WGS84.
    """

    # ~0.005° ≈ 500m à la latitude de la France métropolitaine.
    # Largement suffisant pour un overlay régional/national.
    SIMPLIFY_TOLERANCE = 0.005

    def get(self, request, *args, **kwargs):
        from django.db import connection

        with connection.cursor() as cur:
            cur.execute(
                """
                SELECT
                    ST_AsGeoJSON(
                        ST_SimplifyPreserveTopology(
                            z.geometry::geometry, %s
                        )
                    ),
                    z.attributes
                FROM geodata_zone z
                JOIN geodata_map m ON z.map_id = m.id
                WHERE m.map_type = %s AND m.is_active
                """,
                [self.SIMPLIFY_TOLERANCE, MAP_TYPES.zv_nitrates],
            )
            features = []
            for geom_json, attributes in cur.fetchall():
                attrs = attributes or {}
                if isinstance(attrs, str):
                    attrs = json.loads(attrs)
                features.append(
                    {
                        "type": "Feature",
                        "geometry": json.loads(geom_json),
                        "properties": {
                            "nom": bassin_label_from_attributes(attrs),
                            "bassin": bassin_code_from_attributes(attrs),
                        },
                    }
                )
        return JsonResponse({"type": "FeatureCollection", "features": features})


# Le plus externe : la redirection court-circuite cache_page.
@method_decorator(_sans_query_string, name="dispatch")
@method_decorator(_cache_in_prod(60 * 60 * 24), name="dispatch")
@method_decorator(gzip_page, name="dispatch")
class ZoneActionRenforceeGeoJSONView(View):
    """Renvoie les polygones ZAR (Zone d'Action Renforcée) en GeoJSON.

    Couvre TOUTES les Map de type zone_action_renforcee (potentiellement
    plusieurs régions ; pour l'instant le Grand Est seul). Affiché comme
    overlay optionnel sur la carte du simulateur (tickbox), cf. carte #34.

    Les ZAR sont des petites zones (aires d'alimentation de captage), donc
    une tolérance de simplification faible suffit. Cache 24h (mêmes raisons
    que la ZV : données quasi-statiques).

    Format : FeatureCollection WGS84.
    """

    # ~0.0005° ≈ 50m : les ZAR sont petites, on garde plus de détail que la ZV.
    SIMPLIFY_TOLERANCE = 0.0005

    def get(self, request, *args, **kwargs):
        from django.db import connection

        with connection.cursor() as cur:
            cur.execute(
                """
                SELECT
                    ST_AsGeoJSON(
                        ST_SimplifyPreserveTopology(
                            z.geometry::geometry, %s
                        )
                    ),
                    z.attributes
                FROM geodata_zone z
                JOIN geodata_map m ON z.map_id = m.id
                WHERE m.map_type = %s AND m.is_active
                """,
                [self.SIMPLIFY_TOLERANCE, MAP_TYPES.zone_action_renforcee],
            )
            features = []
            for geom_json, attributes in cur.fetchall():
                attrs = attributes or {}
                if isinstance(attrs, str):
                    attrs = json.loads(attrs)
                features.append(
                    {
                        "type": "Feature",
                        "geometry": json.loads(geom_json),
                        "properties": {
                            "nom": attrs.get("NOMZAR"),
                            "nom_complet": attrs.get("NOMCOMPL"),
                            "type": attrs.get("TYPABRG"),
                            "departement": attrs.get("CDDEPT"),
                        },
                    }
                )
        return JsonResponse({"type": "FeatureCollection", "features": features})


def _ouverture_imposee(request, page_publique: bool) -> bool:
    """True si l'ouverture par departement s'impose a l'appelant (refs #705).

    `page_publique` : la requete vient de la racine `/` (HomeView, ou
    `geo=1` envoye par sa page a /simulateur/debug/).

    Un compte connecte, actif et staff passe outre (can_access_closed_departments).
    Pour les autres, l'ouverture s'impose sur la page publique, et partout
    quand le site est ferme derriere la connexion (LOCKDOWN_BEHIND_LOGIN) :
    le parametre `geo` n'est alors qu'une indication de contexte.

    `/simulateur/` n'est protege que par le lockdown (seuls les comptes staff
    y accedent). Le jour ou le lockdown sera retire, il faudra lui donner son
    propre controle d'acces.
    """
    if can_access_closed_departments(getattr(request, "user", None)):
        return False
    return page_publique or bool(getattr(settings, "LOCKDOWN_BEHIND_LOGIN", False))


class DebugView(View):
    """Renvoie les infos géographiques pour un point (lng, lat) cliqué.

    Endpoint de démo end-to-end : département, région, appartenance
    à une zone vulnérable nitrates.

    Le RPG (Registre Parcellaire Graphique) a été retiré de cet
    endpoint en 0.0.3 (retour juriste 0.0.1 : la donnée correcte pour
    la zone d'activation est le cadastre, pas le RPG). L'import et la
    table sont conservés pour réactivation V1+ : résoudre la culture
    déclarée par l'agriculteur à partir de la parcelle RPG.
    """

    def get(self, request, *args, **kwargs):
        try:
            lng = float(request.GET["lng"])
            lat = float(request.GET["lat"])
        except (KeyError, ValueError):
            return JsonResponse(
                {"error": "Paramètres lng et lat requis (floats)"}, status=400
            )

        point = Point(lng, lat, srid=4326)

        department_code = departement_du_point(lng, lat)
        region_code, region_label = region_for_department(department_code or "")

        zv_zone = (
            Zone.objects.filter(
                map__map_type=MAP_TYPES.zv_nitrates,
                map__is_active=True,
                geometry__intersects=point,
            )
            .only("attributes")
            .first()
        )
        zv_info = None
        if zv_zone:
            attrs = zv_zone.attributes or {}
            zv_info = {
                "nom": bassin_label_from_attributes(attrs),
                "bassin": bassin_code_from_attributes(attrs),
            }

        zar_zone_id = (
            Zone.objects.filter(
                map__map_type=MAP_TYPES.zone_action_renforcee,
                map__is_active=True,
                geometry__intersects=point,
            )
            .values_list("id", flat=True)
            .first()
        )
        en_zar = zar_zone_id is not None

        # Zones Est (resolues par code INSEE) : on les expose pour le panneau
        # debug gauche. code_insee n'est pas connu de cet endpoint (pas de
        # geocodage commune ici), on passe le code recu du front s'il existe.
        code_insee = request.GET.get("code_insee") or ""
        en_grand_est = region_code == "44"

        # Ouverture geographique : appliquee uniquement quand la page appelante
        # le demande (root public `/` -> geo=1). Sur `/simulateur` (interne), le
        # front n'envoie pas le flag -> tout departement est considere ouvert.
        # Le flag vient du contexte serveur de la page (window.NITRATES_GEO_
        # APPLIQUEE), cf. MoulinetteView.geo_appliquee / HomeView.
        geo_appliquee = request.GET.get("geo") == "1"
        # refs #705 : sans `geo`, l'ouverture s'impose aussi quand le site est
        # ferme derriere la connexion, sauf compte staff (cf. _ouverture_imposee).
        ouverture_imposee = _ouverture_imposee(request, geo_appliquee)
        simulateur_ouvert = (
            departement_est_ouvert(department_code)
            if geo_appliquee or ouverture_imposee
            else True
        )
        if geo_appliquee:
            # #640 : compte les points places, dont ceux en departement ferme
            usage.enregistrer(
                request,
                MesureUsage.Evenement.LOCALISATION,
                departement=department_code or "",
                commune=usage.commune_valide(code_insee),
                ouvert=simulateur_ouvert,
            )

        return JsonResponse(
            {
                "lng": lng,
                "lat": lat,
                "department_code": department_code,
                "region_code": region_code,
                "region_label": region_label,
                "en_zone_vulnerable": zv_zone is not None,
                "zv_info": zv_info,
                "en_zar": en_zar,
                "en_grand_est": en_grand_est,
                # ZGE1/ZGE2 : pertinents seulement en Grand Est (sinon None ->
                # le front ne les affiche pas).
                "zone_grand_est_1": (
                    est_zone_grand_est_1(code_insee) if en_grand_est else None
                ),
                "zone_grand_est_2": (
                    est_zone_grand_est_2(code_insee) if en_grand_est else None
                ),
                # Zone maïs 1 / 2 du PAR Bretagne : seulement en Bretagne.
                "en_bretagne": region_code == "53",
                "zone_mais_bretagne": (
                    zone_mais_bretagne(code_insee) if region_code == "53" else None
                ),
                # Zonages du PAR Normandie : seulement en Normandie.
                "en_normandie": region_code == "28",
                "zone_selune_couesnon_normandie": (
                    est_zone_selune_couesnon_normandie(code_insee)
                    if region_code == "28"
                    else None
                ),
                "zone_territoire_normandie": (
                    territoire_normandie(code_insee) if region_code == "28" else None
                ),
                # Bornage géographique (carte #57) : le simulateur n'est ouvert
                # que dans certaines régions/départements. Si fermé, le front
                # affiche un message au lieu du formulaire. Allowlist : fermé
                # par défaut. Non applique sur `/simulateur` interne (geo!=1).
                "simulateur_ouvert": simulateur_ouvert,
                # #407 : rappels reglementaires sous les dates du couvert
                # (formulaire de gauche), selon les arbres actifs du point.
                # refs #705 : rien pour un departement ferme a cet appelant.
                "rappels_dates_couvert": (
                    {}
                    if ouverture_imposee and not simulateur_ouvert
                    else _rappels_dates_couvert(region_code, zar_zone_id)
                ),
            }
        )


def _rappels_dates_couvert(region_code, zar_zone_id) -> dict:
    """Rappels des dates du couvert pour les arbres actifs du point (#407).

    Best-effort : un arbre manquant ou mal forme ne doit jamais casser l'info
    parcelle, on renvoie alors {} (pas de rappel affiche)."""
    from envergo.nitrates.yaml_tree import select_active_trees
    from envergo.nitrates.yaml_tree.rappels_dates import rappels_dates_couvert

    try:
        arbres = select_active_trees(
            {"region_code": region_code or "", "zar_zone_id": zar_zone_id}
        )
        mapping = load_referentiels().get("mapping_sous_culture_vers_branche", {})
        return rappels_dates_couvert([a.contenu for a in arbres], mapping)
    except Exception:
        logger.exception("Rappels dates couvert : calcul impossible")
        return {}


class ReferentielsView(View):
    """Expose les listes fermees du referentiel (types fertilisants,
    cultures, codes prescription, notes...) en JSON pour le front.

    Permet a la cascade JS d'afficher les bons libelles (libelle_public)
    et de filtrer les options en fonction des choix precedents
    (mapping_sous_fertilisant_vers_type).

    PAS de cache_page HTTP (#228) : `load_referentiels()` porte deja un cache
    process-local (LRU) invalide sur ecriture ORM (signaux post_save/delete,
    cf. loader.invalider_cache_referentiels). Un cache_page HTTP en plus n'etait
    invalide par AUCUN signal -> apres l'ajout d'une culture en base, l'API
    continuait de servir l'ancien JSON pendant 1h (bug : 5 cultures en DB, 4
    rendues au formulaire). Le cout de (re)serialisation d'un petit dict est
    negligeable, le LRU couvre le seul cout reel (_build_referentiels).

    Cache 1h : ce fichier ne change qu'au rythme de la reglementation.
    """

    def get(self, request, *args, **kwargs):
        return JsonResponse(load_referentiels())


@method_decorator(_cache_in_prod(60 * 60), name="dispatch")
class DecisionTreeView(View):
    """Expose l'arbre de decision actif en JSON pour que le front puisse
    construire les selects en cascade (occupation_sol, sous_culture,
    type_fertilisant) en suivant la structure exacte de l'arbre.

    Source de verite : la table DecisionTree. Si aucun tree actif, on
    retourne 503 plutot que 500 (cause = data manquante en base).
    """

    def get(self, request, *args, **kwargs):
        try:
            return JsonResponse(load_active_tree())
        except DecisionTree.DoesNotExist:
            return JsonResponse(
                {
                    "error": (
                        "Aucun arbre de decision actif en base. "
                        "Importer via `manage.py import_decision_tree`."
                    )
                },
                status=503,
            )


def catalog_pour_js(catalog) -> dict:
    """Catalog de la parcelle expose au JS (window.NITRATES_CATALOG).

    Rendu en json_script plutot qu'en JS inline : apres une soumission htmx
    (#273), soumission_partielle.js relit ce bloc dans la reponse pour mettre a
    jour window.NITRATES_CATALOG sans recharger la page.

    Le catalog est un dict paresseux (MoulinetteCatalog.__missing__ calcule la
    donnee a la demande) : on lit par [] comme le faisait le template, et une
    donnee indisponible vaut vide, comme le `default:''` du template."""

    def lire(cle):
        try:
            valeur = catalog[cle]
        except KeyError:
            return None
        return valeur

    region_code = lire("region_code") or ""
    return {
        "department_code": lire("department_code") or "",
        "region_code": region_code,
        "region_label": lire("region_label") or "",
        "en_zone_vulnerable": bool(lire("en_zone_vulnerable")),
        "bassin": lire("bassin") or "",
        "bassin_label": lire("bassin_label") or "",
        "en_zar": bool(lire("en_zar")),
        "en_grand_est": region_code == "44",
        "zone_grand_est_1": bool(lire("zone_grand_est_1")),
        "zone_grand_est_2": bool(lire("zone_grand_est_2")),
        "en_bretagne": region_code == "53",
        "zone_mais_bretagne": lire("zone_mais_bretagne") or "",
        "en_normandie": region_code == "28",
        "zone_selune_couesnon_normandie": bool(lire("zone_selune_couesnon_normandie")),
        "zone_territoire_normandie": lire("zone_territoire_normandie") or "",
    }


class MoulinetteView(View):
    """Simulateur nitrates : instancie la moulinette avec les query params
    et rend un template debug brut (resultat ou questions subsidiaires).

    Tout passe en GET pour faciliter le debug et le partage d'URL. Plus
    tard on pourra convertir en POST + redirect si besoin.

    Sans lat/lng : on rend le formulaire vide.
    Avec lat/lng + (optionnel) reponses cascade : on rend le resultat.

    Deux flags surchargeables par les sous-vues (cf. HomeView) controlent
    le rendu sans dupliquer la logique :
      - `force_debug` : None -> suit NITRATES_FORM_DEBUG_PANELS (defaut
        simulateur). True/False -> force l'affichage des panneaux debug.
      - `is_building` : affiche le bandeau "site en construction" (mode
        alpha-testeur sur le root public).
    """

    # None = comportement par defaut (settings). Une sous-vue peut forcer.
    force_debug = None
    is_building = False

    # Ouverture geographique (allowlist departements, cf. DebugView /
    # departement_est_ouvert). Sur `/simulateur` (interne, derriere ProConnect),
    # on NE l'applique PAS : tout departement est accessible. Sur `/` (root
    # public, HomeView) on la REapplique pour borner l'acces public au
    # perimetre ouvert. La valeur est injectee dans la page (window.
    # NITRATES_GEO_APPLIQUEE) et le DebugView en tient compte.
    geo_appliquee = False

    def get(self, request, *args, **kwargs):
        from django.conf import settings

        # Charge les referentiels une fois (utilises pour resoudre les
        # libelles longs cote template).
        try:
            referentiels = load_referentiels()
        except FileNotFoundError:
            referentiels = {}

        # Mode preview admin : si ?draft_tree_id=<pk> est fourni ET que
        # l'utilisateur a le droit de voir ce draft, l'evaluateur charge
        # ce tree au lieu de l'actif. Sinon on strip le param (fallback
        # silencieux sur l'actif, pas d'erreur) pour eviter qu'un visiteur
        # non-staff puisse voir un brouillon non publie via une URL devinee.
        self._guard_draft_tree_id(request)
        # Bandeau « hors cascade » (#684) : la preview d'un draft l'evalue SEUL,
        # sans PAN/PAR/ZAR derriere. Utile pour tester un arbre isole, mais un
        # PAR qui renvoie au PAN sur une feuille vide y donne « non
        # disponible ». On le signale bien en vue, avec un lien vers l'arbre et
        # un lien pour revenir a la cascade globale. Rien en cascade normale.
        arbre_apercu = self._arbre_apercu(request)

        # Champs deja rendus dans le form principal (cascade + lat/lng +
        # code_insee + hidden type_fertilisant). On les exclut du
        # passthrough. Liste (et pas set) car Django templates rendent
        # mal les sets.
        cascade_fields = [
            "lat",
            "lng",
            "code_insee",
            "categorie_culture",
            "sous_culture_form",
            "occupation_sol",
            "sous_culture",
            "categorie_fertilisant",
            "sous_fertilisant",
            "type_fertilisant",
            "culture_irriguee_type",
            "prairie_permanente",
            # #430 : les radios FRONT du flow « Culture ou couvert » (#272) sont
            # rendues sur toutes les pages par question_couvert_flow.js et
            # portent deja ces `name`. Sans exclusion, le passthrough ajoutait un
            # hidden homonyme -> le param partait en double dans l'URL, avec le
            # risque de renvoyer l'ancienne reponse a cote de la nouvelle.
            "cflow_destination",
            "cflow_type_couvert",
            "cflow_couvert_recolte",
            "cflow_sous_culture",
        ]

        # #175 : un lien direct peut piloter le parcours via les seuls champs
        # backend (occupation_sol, sous_culture, type_fertilisant...) sans les
        # champs FRONT de cascade (categorie_culture, sous_culture_form,
        # categorie_fertilisant). Le resultat s'affiche alors, mais les radios
        # du form restent vides. On reconstruit ces champs front A L'AFFICHAGE
        # quand c'est non ambigu (cf. form_backfill). N'ecrase jamais l'existant.
        data = backfill_form_fields(request.GET.dict(), referentiels)

        ctx = {
            "data": data,
            "codes_prescription": referentiels.get("codes_prescription", {}),
            "notes_referentiel": referentiels.get("notes", {}),
            "afficher_resultat": False,
            # Active les panels debug (info parcelle, chemin parcouru,
            # result_code, etc.). Pilote par NITRATES_FORM_DEBUG_PANELS pour
            # pouvoir activer en staging sans avoir DEBUG=True. Une sous-vue
            # (HomeView, root public) peut forcer a False via force_debug.
            "debug": (
                settings.NITRATES_FORM_DEBUG_PANELS
                if self.force_debug is None
                else self.force_debug
            ),
            # Bandeau "site en construction" (mode alpha-testeur, root public).
            "is_building": self.is_building,
            # Ouverture geographique appliquee ? (False sur /simulateur interne,
            # True sur / public). Injecte dans la page pour que l'appel debug
            # cote front transmette le contexte, et que DebugView decide.
            "geo_appliquee": self.geo_appliquee,
            "cascade_fields": cascade_fields,
            "qc_actifs": [],
            "qc_repondues_champs": [],
            "arbre_apercu": arbre_apercu,
        }

        # Sans lat/lng -> on rend juste le panneau form (pas de resultat).
        if "lng" not in request.GET or "lat" not in request.GET:
            if self.geo_appliquee and not request.headers.get("HX-Request"):
                usage.enregistrer(
                    request,
                    MesureUsage.Evenement.VISITE,
                    source=usage.source_visite(request),
                )
            return render(request, "nitrates/simulateur.html", ctx)

        # refs #705 : ouverture par departement appliquee cote serveur. Point
        # dans un departement ferme (ou hors departement, ou coordonnees
        # invalides) : message « pas encore ouvert », sans moulinette.
        if _ouverture_imposee(request, self.geo_appliquee):
            department_code = departement_du_point(
                request.GET.get("lng"), request.GET.get("lat")
            )
            if not departement_est_ouvert(department_code):
                region_code, region_label = region_for_department(department_code or "")
                ctx["departement_ferme"] = {
                    "department_code": department_code or "",
                    "region_code": region_code or "",
                    "region_label": region_label or "",
                    # Meme regle que afficherMessageFerme (simulator.js).
                    "lieu": region_label
                    or (
                        f"votre département ({department_code})"
                        if department_code
                        else "votre secteur"
                    ),
                }
                if self.geo_appliquee and not request.headers.get("HX-Request"):
                    usage.enregistrer(
                        request,
                        MesureUsage.Evenement.VISITE,
                        source=usage.source_visite(request),
                    )
                return render(request, "nitrates/simulateur.html", ctx)

        # Avec lat/lng -> moulinette + resultat dans la 2e colonne.
        moulinette = MoulinetteNitrates(form_kwargs={"data": request.GET.dict()})
        # Le template ne peut pas acceder a `criterion._evaluator` (Django
        # interdit les attributs commencant par underscore). On expose
        # explicitement les evaluators evalues sous forme de liste
        # d'objets {regulation, criterion, evaluator}.
        regulations_evaluees = []
        for regulation in moulinette.regulations:
            for criterion in regulation.criteria.all():
                regulations_evaluees.append(
                    {
                        "regulation": regulation,
                        "criterion": criterion,
                        "evaluator": getattr(criterion, "_evaluator", None),
                    }
                )

        # Premier evaluator porteur de questions complementaires
        # (le QC est rendu sous le form principal, colonne gauche, pas
        # dans le panel resultat).
        premier_qc = next(
            (
                e["evaluator"]
                for e in regulations_evaluees
                if getattr(e["evaluator"], "questions_subsidiaires", None)
            ),
            None,
        )
        # Noms des QC en cours de saisie : exclus du passthrough hidden
        # pour eviter d'envoyer 2 fois la meme cle a la prochaine
        # soumission.
        qc_actifs = []
        if premier_qc and getattr(premier_qc, "questions_subsidiaires", None):
            qc_actifs = list(premier_qc.questions_subsidiaires.champs_set)

        # Recap des QC sur le chemin actuel : repondues + en attente
        # (les "en attente" sont aussi rendues a gauche en radio buttons
        # editables pour que l'utilisateur change la cascade sans repartir
        # de zero). Les choix sont issus DIRECTEMENT de l'arbre YAML
        # (pas d'une table hardcodee), donc seules les valeurs reellement
        # presentes dans la branche en cours sont proposees.
        from envergo.nitrates.yaml_tree import (
            collecter_qc_du_chemin,
            load_active_tree,
            load_tree_by_id,
        )

        # On collecte les QC sur l'arbre REELLEMENT evalue par la cascade
        # (peut etre un PAR/ZAR, pas le PAN). Sinon le panel gauche ne
        # retrouverait pas les QC du ZAR (le PAN ne les a pas).
        arbre_actif = None
        evaluateur_actif = None
        for e in regulations_evaluees:
            ac = getattr(e["evaluator"], "arbre_courant", None)
            if ac:
                arbre_actif = ac
                evaluateur_actif = e["evaluator"]
                break
        if arbre_actif is None:
            # Fallback (pas d'eval arbre, ex preview draft ou hors ZV).
            draft_id = request.GET.get("draft_tree_id")
            if draft_id:
                try:
                    arbre_actif = load_tree_by_id(int(draft_id))
                except (DecisionTree.DoesNotExist, ValueError, TypeError):
                    arbre_actif = load_active_tree()
            else:
                arbre_actif = load_active_tree()
        # Contexte de descente pour collecter les QC (panneau gauche). On PART
        # du contexte final de l'evaluateur (`.contexte`) quand il existe : le
        # dict mute par le parcours, deja porteur des catalogues SIG resolus au
        # fil de la cascade. On complete par les params d'URL (les reponses
        # recentes priment sur l'etat fige), en ignorant les valeurs vides pour
        # ne pas ecraser un catalogue deja resolu.
        contexte_courant = {}
        if evaluateur_actif is not None:
            contexte_courant.update(getattr(evaluateur_actif, "contexte", None) or {})
        for cle, valeur in request.GET.items():
            if valeur != "" or cle not in contexte_courant:
                contexte_courant[cle] = valeur
        contexte_courant.setdefault("en_zone_vulnerable", True)
        # Callback SIG : resout a la volee tout catalogue intercale sur le chemin
        # (geo-deterministe) pour que la descente ne bute pas dessus. Generique
        # (registre catalogue_refs), aucun champ en dur -> vaut pour tout arbre.
        resoudre_catalogue = getattr(
            evaluateur_actif, "_resoudre_catalogue_pour_collecte", None
        )
        # Arbres sur lesquels collecter les QC : TOUS les arbres traverses par
        # la cascade (le plus specifique d'abord), pas seulement l'arbre
        # gagnant. Une QC repondue dans un PAR/ZAR qui a ensuite bascule vers
        # le PAN (feuille_vide, no-match ou renvoi_arbre cible) doit rester
        # visible dans le recap : c'est elle qui explique le switch d'arbre.
        # Dedup par champ : la version de l'arbre le plus specifique prime.
        arbres_pour_qc = list(getattr(evaluateur_actif, "arbres_traverses", None) or [])
        if not any(a is arbre_actif for a, _ in arbres_pour_qc):
            arbres_pour_qc.append((arbre_actif, None))
        qc_collectees = []
        for arbre_qc, depart_qc in arbres_pour_qc:
            for q in collecter_qc_du_chemin(
                arbre_qc, contexte_courant, resoudre_catalogue, noeud_depart=depart_qc
            ):
                if any(x.champ == q.champ for x in qc_collectees):
                    continue
                qc_collectees.append(q)
        qc_repondues = []
        for q in qc_collectees:
            if q.champ in qc_actifs:
                # Deja en cours de saisie dans le panneau resultat (a droite),
                # on ne le redouble pas a gauche.
                continue
            raw = request.GET.get(q.champ) or ""
            # Stringify les valeurs des choix pour comparer avec ce qui
            # arrive par URL (toujours str). Sinon bool True != "True"
            # et le radio button n'est jamais coche.
            choix = [
                {
                    "valeur": str(c["valeur"]),
                    "libelle": c.get("libelle") or str(c["valeur"]),
                }
                for c in (q.choix or [])
            ]
            valeur = raw
            # #408 : les choix booleens du YAML stringifient en "True"/"False"
            # alors que l'URL porte "true"/"false" -> la comparaison stricte
            # echouait et on retombait sur la valeur brute (« true » affiche a
            # l'ecran dans le recap). On compare donc sans tenir compte de la
            # casse, ce qui est sans effet sur les valeurs non booleennes.
            libelle = next(
                (c["libelle"] for c in choix if c["valeur"].lower() == valeur.lower()),
                valeur,
            )
            qc_repondues.append(
                {
                    "champ": q.champ,
                    "valeur": valeur,
                    "texte": q.texte or q.champ,
                    "libelle": libelle,
                    "choix": choix,
                }
            )

        ctx.update(
            {
                "afficher_resultat": True,
                # Tant qu'une QC est en attente, on n'affiche PAS le panel
                # resultat : on reste en colonne unique et on pose les QC sous
                # le formulaire (cf. simulateur.html / _panneau_form.html). Le
                # resultat n'apparait a droite qu'une fois toutes les QC
                # repondues (premier_qc == None). (#112)
                "qc_en_attente": premier_qc is not None,
                "moulinette": moulinette,
                "catalog_js": catalog_pour_js(moulinette.catalog),
                "regulations_evaluees": regulations_evaluees,
                "premier_evaluator_avec_questions": premier_qc,
                "qc_actifs": qc_actifs,
                "qc_repondues": qc_repondues,
                "qc_repondues_champs": [e["champ"] for e in qc_repondues],
            }
        )
        # Onglet parlant (#701) : le cas simulé défile dans le titre.
        ctx["onglet"] = onglet_simulation(
            data,
            referentiels,
            ctx["catalog_js"],
            qc_repondues,
            qc_en_attente=premier_qc is not None,
        )
        if self.geo_appliquee:
            usage.enregistrer(
                request,
                MesureUsage.Evenement.RESULTAT,
                departement=usage.departement_de_commune(request.GET.get("code_insee"))
                or (ctx["catalog_js"] or {}).get("department_code", ""),
                commune=usage.commune_valide(request.GET.get("code_insee")),
                simulation=usage.empreinte_simulation(request.GET),
                qc_en_attente=premier_qc is not None,
            )
        return render(request, "nitrates/simulateur.html", ctx)

    def _arbre_apercu(self, request) -> dict | None:
        """Arbre evalue hors cascade via `?draft_tree_id=<pk>` (deja filtre
        par `_guard_draft_tree_id`), ou None en cascade normale."""
        draft_id = request.GET.get("draft_tree_id")
        if not draft_id:
            return None
        try:
            tree = DecisionTree.objects.get(pk=int(draft_id))
        except (DecisionTree.DoesNotExist, ValueError, TypeError):
            return None
        params = request.GET.copy()
        params.pop("draft_tree_id", None)
        qs = params.urlencode()
        return {
            "pk": tree.pk,
            "nom": tree.name,
            "statut": tree.get_status_display(),
            "url_arbre": f"/admin/nitrates/arbre-decision/?tree_id={tree.pk}&mode=lecture",
            "url_cascade": request.path + (f"?{qs}" if qs else ""),
        }

    def _guard_draft_tree_id(self, request) -> None:
        """Si `?draft_tree_id=<pk>` est present mais que l'utilisateur n'a
        pas la permission de previsualiser ce tree, on retire le param
        en mutant `request.GET` (devient mutable temporairement).

        Strategie fail-safe : pas d'erreur 403 / 404 -- on tombe
        silencieusement sur l'arbre actif. Empeche un visiteur non-staff
        de voir un brouillon non publie via une URL devinee, tout en
        gardant le simulateur fonctionnel.
        """
        draft_id = request.GET.get("draft_tree_id")
        if not draft_id:
            return
        from envergo.nitrates.permissions import can_preview_tree

        try:
            tree = DecisionTree.objects.get(pk=int(draft_id))
        except (DecisionTree.DoesNotExist, ValueError, TypeError):
            tree = None
        allowed = tree is not None and can_preview_tree(request.user, tree)
        if not allowed:
            mutable = request.GET._mutable
            request.GET._mutable = True
            request.GET.pop("draft_tree_id", None)
            request.GET._mutable = mutable

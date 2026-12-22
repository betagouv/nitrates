from django.urls import path
from django.utils.translation import gettext_lazy as _
from django.views.generic import TemplateView

from envergo.nitrates import views_admin_geo
from envergo.nitrates.views import (
    AideDefinitionsView,
    DebugView,
    DecisionTreeView,
    HomeView,
    MoulinetteView,
    PrescriptionDetailView,
    ReferentielsView,
    ZoneActionRenforceeGeoJSONView,
    ZoneVulnerableGeoJSONView,
)
from envergo.nitrates.views_admin_aplsh import aplsh_index
from envergo.nitrates.views_admin_cascade import cascade_apercu, cascade_index
from envergo.nitrates.views_admin_kpi import kpi_index
from envergo.nitrates.views_admin_matrice import matrice_index
from envergo.nitrates.views_admin_meteo import meteo_index
from envergo.nitrates.views_admin_nuclei import nuclei_index, nuclei_report
from envergo.nitrates.views_admin_ouverture import (
    ouverture_index,
    ouverture_toggle,
    ouverture_toggle_region,
)
from envergo.nitrates.views_admin_pc import (
    comparer_pc,
    pc_par_identifiant,
    pc_resolution,
)
from envergo.nitrates.views_admin_post_traitements import (
    PostTraitementConditionView,
    PostTraitementFormView,
    PostTraitementOrdreView,
    PostTraitementsListeView,
    PostTraitementSupprimerView,
)
from envergo.nitrates.views_admin_validation import (
    validation_create,
    validation_delete,
    validation_detail,
    validation_edit_meta,
    validation_index,
    validation_set_statut,
    validation_upload_miro,
    validation_upload_playwright,
    validation_upload_yaml_form,
    validation_upload_yaml_viewer,
)
from envergo.nitrates.views_admin_yaml import (
    CancelEditView,
    CloneConfirmView,
    CreateDraftView,
    EditActiveView,
    RenameTreeView,
    YamlTreeView,
)
from envergo.nitrates.views_admin_yaml_edit import (
    ActivateTreeView,
    AddChildView,
    CancelAddChildView,
    CancelChangeBranchContentView,
    CancelEditBrancheView,
    CancelEditNodeView,
    CancelEditRegleView,
    CancelInsertParentView,
    ChangeBranchContentView,
    ConvertNodeView,
    DeleteBrancheView,
    DeleteNodeView,
    EditBrancheView,
    EditNodeView,
    EditPostTraitementsView,
    EditRappelsDatesView,
    EditRawYamlView,
    EditRegleView,
    InsertParentView,
    NoeudsCiblesView,
    QcSuggestionsView,
    ReorderBranchesView,
    RestoreRevisionView,
    UndoLastView,
    ValidateTreeView,
)
from envergo.nitrates.views_contenu_rich_preview import ContenuRichPreviewView
from envergo.nitrates.views_kit_media import KitMediaView
from envergo.nitrates.views_mcp import IconeMcpView, ImageMcpView, McpView
from envergo.nitrates.views_mesure_avis import MesureAvisView
from envergo.nitrates.views_retour import RetourUtilisateurCreateView
from envergo.nitrates.views_seo import llms_txt, robots_txt, sitemap_xml
from envergo.nitrates.views_stats import StatsView
from envergo.nitrates.views_yaml_browser import (
    YamlBrowserDetailView,
    YamlBrowserListView,
)


def _page_riche(titre, cle):
    return TemplateView.as_view(
        template_name="nitrates/page_riche.html",
        extra_context={"titre": titre, "cle": cle},
    )


urlpatterns = [
    path("", HomeView.as_view(), name="home"),
    # Referencement SEO/GEO (#290, #565) : publics meme en lockdown, cf.
    # CHEMINS_SEO_PUBLICS dans envergo/contrib/middleware.py.
    path("robots.txt", robots_txt, name="nitrates_robots_txt"),
    path("sitemap.xml", sitemap_xml, name="nitrates_sitemap_xml"),
    path("llms.txt", llms_txt, name="nitrates_llms_txt"),
    path(
        "definitions/",
        AideDefinitionsView.as_view(),
        name="nitrates_definitions",
    ),
    path(
        _("simulateur/"),
        MoulinetteView.as_view(),
        name="nitrates_simulateur",
    ),
    path(
        _("simulateur/debug/"),
        DebugView.as_view(),
        name="nitrates_debug",
    ),
    path(
        "geojson/zv/",
        ZoneVulnerableGeoJSONView.as_view(),
        name="nitrates_zv_geojson",
    ),
    path(
        "geojson/zar/",
        ZoneActionRenforceeGeoJSONView.as_view(),
        name="nitrates_zar_geojson",
    ),
    path(
        "prescription/<slug:identifiant>/",
        PrescriptionDetailView.as_view(),
        name="nitrates_prescription_detail",
    ),
    path(
        "api/referentiels/",
        ReferentielsView.as_view(),
        name="nitrates_referentiels",
    ),
    path(
        "api/arbre/",
        DecisionTreeView.as_view(),
        name="nitrates_arbre",
    ),
    path(
        "api/retour/",
        RetourUtilisateurCreateView.as_view(),
        name="nitrates_retour",
    ),
    # #722 : armement / affichage de l'encart d'avis, pour le tableau KPI.
    path(
        "api/mesure-avis/",
        MesureAvisView.as_view(),
        name="nitrates_mesure_avis",
    ),
    # Serveur MCP pour les assistants conversationnels (POC, flag NITRATES_MCP).
    # Les deux formes : un client MCP ne suit pas la redirection APPEND_SLASH
    # d'un POST.
    path("mcp/", McpView.as_view(), name="nitrates_mcp"),
    path("mcp", McpView.as_view()),
    path("mcp/icone.png", IconeMcpView.as_view(), name="nitrates_mcp_icone"),
    path(
        "mcp/image/<slug:cle>.png",
        ImageMcpView.as_view(),
        name="nitrates_mcp_image",
    ),
    path("admin/nitrates/geo/", views_admin_geo.index, name="nitrates_admin_geo"),
    path(
        "admin/nitrates/geo/carte/<int:pk>/geojson/",
        views_admin_geo.carte_geojson,
        name="nitrates_admin_geo_carte_geojson",
    ),
    path(
        "admin/nitrates/geo/carte/<int:pk>/zones/",
        views_admin_geo.carte_zones,
        name="nitrates_admin_geo_carte_zones",
    ),
    path(
        "admin/nitrates/geo/carte/<int:pk>/export.gpkg",
        views_admin_geo.carte_export,
        name="nitrates_admin_geo_carte_export",
    ),
    path(
        "admin/nitrates/geo/cartes/export.gpkg",
        views_admin_geo.cartes_export,
        name="nitrates_admin_geo_cartes_export",
    ),
    path(
        "admin/nitrates/geo/departements/",
        views_admin_geo.departements_geojson,
        name="nitrates_admin_geo_departements",
    ),
    path(
        "admin/nitrates/geo/communes/",
        views_admin_geo.communes_valeurs,
        name="nitrates_admin_geo_communes",
    ),
    path(
        "admin/nitrates/pc-comparer/",
        comparer_pc,
        name="nitrates_admin_pc_comparer",
    ),
    path(
        "admin/nitrates/pc-resolution/",
        pc_resolution,
        name="nitrates_admin_pc_resolution",
    ),
    path(
        "admin/nitrates/pc/<str:identifiant>/",
        pc_par_identifiant,
        name="nitrates_admin_pc_par_identifiant",
    ),
    path(
        "admin/nitrates/contenu-rich/preview/",
        ContenuRichPreviewView.as_view(),
        name="nitrates_admin_contenu_rich_preview",
    ),
    path(
        "admin/nitrates/arbre-decision/",
        YamlTreeView.as_view(),
        name="nitrates_admin_yaml_tree",
    ),
    path(
        "admin/nitrates/arbre-decision/noeuds-cibles/<str:scope>/",
        NoeudsCiblesView.as_view(),
        name="nitrates_admin_noeuds_cibles",
    ),
    path(
        "admin/nitrates/arbre-decision/draft/nouveau/",
        CreateDraftView.as_view(),
        name="nitrates_admin_yaml_create_draft",
    ),
    path(
        "admin/nitrates/arbre-decision/<int:pk>/renommer/",
        RenameTreeView.as_view(),
        name="nitrates_admin_yaml_rename_tree",
    ),
    path(
        "admin/nitrates/arbre-decision/<int:pk>/cloner/",
        CloneConfirmView.as_view(),
        name="nitrates_admin_yaml_clone_confirm",
    ),
    path(
        "admin/nitrates/arbre-decision/editer-actif/",
        EditActiveView.as_view(),
        name="nitrates_admin_yaml_edit_active",
    ),
    path(
        "admin/nitrates/arbre-decision/<int:pk>/sortir-edition/",
        CancelEditView.as_view(),
        name="nitrates_admin_yaml_cancel_edit",
    ),
    # Endpoints htmx d'edition inline (etape 5c).
    path(
        "admin/nitrates/arbre-decision/<int:tree_pk>/edit/noeud/",
        EditNodeView.as_view(),
        name="nitrates_admin_yaml_edit_node",
    ),
    path(
        "admin/nitrates/arbre-decision/<int:tree_pk>/edit/noeud/cancel/",
        CancelEditNodeView.as_view(),
        name="nitrates_admin_yaml_edit_node_cancel",
    ),
    path(
        "admin/nitrates/arbre-decision/<int:tree_pk>/edit/regle/",
        EditRegleView.as_view(),
        name="nitrates_admin_yaml_edit_regle",
    ),
    path(
        "admin/nitrates/arbre-decision/<int:tree_pk>/edit/regle/cancel/",
        CancelEditRegleView.as_view(),
        name="nitrates_admin_yaml_edit_regle_cancel",
    ),
    path(
        "admin/nitrates/arbre-decision/<int:tree_pk>/edit/branche/",
        EditBrancheView.as_view(),
        name="nitrates_admin_yaml_edit_branche",
    ),
    path(
        "admin/nitrates/arbre-decision/<int:tree_pk>/edit/branche/cancel/",
        CancelEditBrancheView.as_view(),
        name="nitrates_admin_yaml_edit_branche_cancel",
    ),
    path(
        "admin/nitrates/arbre-decision/<int:tree_pk>/edit/add-child/",
        AddChildView.as_view(),
        name="nitrates_admin_yaml_add_child",
    ),
    path(
        "admin/nitrates/arbre-decision/<int:tree_pk>/edit/qc-suggestions/",
        QcSuggestionsView.as_view(),
        name="nitrates_admin_yaml_qc_suggestions",
    ),
    path(
        "admin/nitrates/arbre-decision/<int:tree_pk>/edit/add-child/cancel/",
        CancelAddChildView.as_view(),
        name="nitrates_admin_yaml_add_child_cancel",
    ),
    path(
        "admin/nitrates/arbre-decision/<int:tree_pk>/edit/delete-branche/",
        DeleteBrancheView.as_view(),
        name="nitrates_admin_yaml_delete_branche",
    ),
    path(
        "admin/nitrates/arbre-decision/<int:tree_pk>/edit/insert-parent/",
        InsertParentView.as_view(),
        name="nitrates_admin_yaml_insert_parent",
    ),
    path(
        "admin/nitrates/arbre-decision/<int:tree_pk>/edit/insert-parent/cancel/",
        CancelInsertParentView.as_view(),
        name="nitrates_admin_yaml_insert_parent_cancel",
    ),
    path(
        "admin/nitrates/arbre-decision/<int:tree_pk>/edit/change-content/",
        ChangeBranchContentView.as_view(),
        name="nitrates_admin_yaml_change_content",
    ),
    path(
        "admin/nitrates/arbre-decision/<int:tree_pk>/edit/change-content/cancel/",
        CancelChangeBranchContentView.as_view(),
        name="nitrates_admin_yaml_change_content_cancel",
    ),
    path(
        "admin/nitrates/arbre-decision/<int:tree_pk>/edit/delete-noeud/",
        DeleteNodeView.as_view(),
        name="nitrates_admin_yaml_delete_node",
    ),
    path(
        "admin/nitrates/arbre-decision/<int:tree_pk>/edit/convert-catalogue-parametre/",
        ConvertNodeView.as_view(),
        name="nitrates_admin_yaml_convert_catalogue_parametre",
    ),
    path(
        "admin/nitrates/arbre-decision/<int:tree_pk>/edit/reorder-branches/",
        ReorderBranchesView.as_view(),
        name="nitrates_admin_yaml_reorder_branches",
    ),
    path(
        "admin/nitrates/arbre-decision/<int:tree_pk>/edit/undo/",
        UndoLastView.as_view(),
        name="nitrates_admin_yaml_undo",
    ),
    path(
        "admin/nitrates/arbre-decision/<int:tree_pk>/edit/restore/",
        RestoreRevisionView.as_view(),
        name="nitrates_admin_yaml_restore_revision",
    ),
    # Mini browser YAML pleine page (dev) : liste -> detail avec
    # CodeMirror + theme Darcula. Endpoint temporaire.
    path(
        "yaml-browser/",
        YamlBrowserListView.as_view(),
        name="nitrates_yaml_browser_list",
    ),
    path(
        "yaml-browser/<int:pk>/",
        YamlBrowserDetailView.as_view(),
        name="nitrates_yaml_browser_detail",
    ),
    path(
        "admin/nitrates/arbre-decision/<int:tree_pk>/edit/validate/",
        ValidateTreeView.as_view(),
        name="nitrates_admin_yaml_validate_tree",
    ),
    path(
        "admin/nitrates/arbre-decision/<int:tree_pk>/edit/activate/",
        ActivateTreeView.as_view(),
        name="nitrates_admin_yaml_activate_tree",
    ),
    path(
        "admin/nitrates/arbre-decision/<int:tree_pk>/edit/raw-yaml/",
        EditRawYamlView.as_view(),
        name="nitrates_admin_yaml_edit_raw",
    ),
    path(
        "admin/nitrates/arbre-decision/<int:tree_pk>/edit/rappels-dates/",
        EditRappelsDatesView.as_view(),
        name="nitrates_admin_yaml_edit_rappels_dates",
    ),
    path(
        "admin/nitrates/arbre-decision/<int:tree_pk>/edit/post-traitements/",
        EditPostTraitementsView.as_view(),
        name="nitrates_admin_yaml_edit_post_traitements",
    ),
    # Éditeur des post-traitements règle par règle (#703).
    path(
        "admin/nitrates/arbre-decision/<int:tree_pk>/edit/post-traitements/liste/",
        PostTraitementsListeView.as_view(),
        name="nitrates_admin_post_traitements_liste",
    ),
    path(
        "admin/nitrates/arbre-decision/<int:tree_pk>/edit/post-traitements/regle/",
        PostTraitementFormView.as_view(),
        name="nitrates_admin_post_traitement_form",
    ),
    path(
        "admin/nitrates/arbre-decision/<int:tree_pk>/edit/post-traitements/supprimer/",
        PostTraitementSupprimerView.as_view(),
        name="nitrates_admin_post_traitement_supprimer",
    ),
    path(
        "admin/nitrates/arbre-decision/<int:tree_pk>/edit/post-traitements/ordre/",
        PostTraitementOrdreView.as_view(),
        name="nitrates_admin_post_traitements_ordre",
    ),
    path(
        "admin/nitrates/arbre-decision/<int:tree_pk>/edit/post-traitements/condition/",
        PostTraitementConditionView.as_view(),
        name="nitrates_admin_post_traitement_condition",
    ),
    # Pages du pied de page (#63, #550). Contenu riche editable en admin
    # (ContenuRichDSFR `page.*`, seede par la migration 0035), public meme
    # en lockdown (cf. RequireLoginEverywhere).
    path(
        _("contact-us/"),
        _page_riche("Contactez-nous", "page.contact"),
        name="contact_us",
    ),
    path(
        _("mentions-legales/"),
        _page_riche("Mentions légales", "page.mentions_legales"),
        name="nitrates_mentions_legales",
    ),
    path(
        "cgu/",
        _page_riche("Conditions générales d'utilisation de Nitrat'Info", "page.cgu"),
        name="nitrates_cgu",
    ),
    path(
        _("donnees-personnelles/"),
        _page_riche("Données personnelles", "page.donnees_personnelles"),
        name="nitrates_donnees_personnelles",
    ),
    path(
        _("accessibilite/"),
        _page_riche("Déclaration d'accessibilité", "page.accessibilite"),
        name="nitrates_accessibilite",
    ),
    # Page statistiques (#517) : texte `page.stats` + simulations lues dans
    # Matomo. Publique comme les autres pages du pied de page.
    path("stats/", StatsView.as_view(), name="nitrates_stats"),
    # Kit média (#293) : textes et visuels pour les relais, zip en statique.
    path("kit-media/", KitMediaView.as_view(), name="nitrates_kit_media"),
    # Validation manuelle des feuilles (issue #28 / sprint MVP-1 fin)
    path(
        "admin/nitrates/validation/",
        validation_index,
        name="nitrates_admin_validation_index",
    ),
    path(
        "admin/nitrates/validation/ajouter/",
        validation_create,
        name="nitrates_admin_validation_create",
    ),
    path(
        "admin/nitrates/validation/<int:pk>/",
        validation_detail,
        name="nitrates_admin_validation_detail",
    ),
    path(
        "admin/nitrates/validation/<int:pk>/supprimer/",
        validation_delete,
        name="nitrates_admin_validation_delete",
    ),
    path(
        "admin/nitrates/validation/<int:pk>/statut/",
        validation_set_statut,
        name="nitrates_admin_validation_set_statut",
    ),
    path(
        "admin/nitrates/validation/<int:pk>/upload-miro/",
        validation_upload_miro,
        name="nitrates_admin_validation_upload_miro",
    ),
    path(
        "admin/nitrates/validation/<int:pk>/upload-yaml-viewer/",
        validation_upload_yaml_viewer,
        name="nitrates_admin_validation_upload_yaml_viewer",
    ),
    path(
        "admin/nitrates/validation/<int:pk>/upload-yaml-form/",
        validation_upload_yaml_form,
        name="nitrates_admin_validation_upload_yaml_form",
    ),
    path(
        "admin/nitrates/validation/<int:pk>/upload-playwright/",
        validation_upload_playwright,
        name="nitrates_admin_validation_upload_playwright",
    ),
    path(
        "admin/nitrates/validation/<int:pk>/edit-meta/",
        validation_edit_meta,
        name="nitrates_admin_validation_edit_meta",
    ),
    # Matrice des calendriers d'épandage (playground admin).
    path(
        "admin/nitrates/matrice/",
        matrice_index,
        name="nitrates_admin_matrice_index",
    ),
    # Vue cascade (#727) : feuilles de tous les arbres pour une selection.
    path(
        "admin/nitrates/cascade/",
        cascade_index,
        name="nitrates_admin_cascade_index",
    ),
    path(
        "admin/nitrates/cascade/apercu/",
        cascade_apercu,
        name="nitrates_admin_cascade_apercu",
    ),
    # Tableau de bord KPI interne (#640).
    path("admin/nitrates/kpi/", kpi_index, name="nitrates_admin_kpi_index"),
    # Bornage géographique du simulateur (carte #57).
    path(
        "admin/nitrates/ouverture-geographique/",
        ouverture_index,
        name="nitrates_admin_ouverture_index",
    ),
    path(
        "admin/nitrates/ouverture-geographique/toggle/",
        ouverture_toggle,
        name="nitrates_admin_ouverture_toggle",
    ),
    path(
        "admin/nitrates/ouverture-geographique/toggle-region/",
        ouverture_toggle_region,
        name="nitrates_admin_ouverture_toggle_region",
    ),
    # Calculette APLSH (POC, page admin exploratoire).
    path(
        "admin/nitrates/aplsh/",
        aplsh_index,
        name="nitrates_admin_aplsh_index",
    ),
    # POC Météo : fenêtres d'épandage scorées (page admin exploratoire).
    path(
        "admin/nitrates/meteo/",
        meteo_index,
        name="nitrates_admin_meteo_index",
    ),
    # Rapports de scan Nuclei (spike securite #97). LOCAL ONLY.
    path(
        "admin/nitrates/nuclei/",
        nuclei_index,
        name="nitrates_admin_nuclei_index",
    ),
    path(
        "admin/nitrates/nuclei/<str:stamp>/",
        nuclei_report,
        name="nitrates_admin_nuclei_report",
    ),
]

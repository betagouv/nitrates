"""Admin Django pour l'app nitrates.

Note : `MoulinetteNitrates` n'est pas un model Django (il herite de
`Moulinette` qui est une ABC Python sans table DB), il n'apparait donc
pas ici.
"""

import json

from django import forms
from django.conf import settings
from django.contrib import admin, messages
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.html import format_html
from django.utils.safestring import mark_safe
from django.utils.translation import gettext_lazy as _

from envergo.nitrates.admin_historique import (  # noqa: F401  (enregistre RevisionContenuAdmin)
    HistoriqueAdminMixin,
    MotifRevisionFormMixin,
)
from envergo.nitrates.models import DecisionTree, RetourUtilisateur, RpgCulture
from envergo.nitrates.permissions import (
    can_change_tree,
    can_delete_tree,
    can_edit_active,
)
from envergo.nitrates.regions import REGIONS, libelle_region

# ─── Éditeur de contenu riche WYSIWYG (cartes #131/#136) ─────────────────────
# Widget + helper partagés par ContenuRichDSFR (textes volants) ET
# CodePrescription (champ blocs). Editor.js monté côté JS sur un <textarea>
# masqué qui porte le JSON.


class ContenuRichEditorWidget(forms.Textarea):
    """Widget WYSIWYG (Editor.js) pour un champ `blocs` JSON.

    Le <textarea> reste le champ réel du form (il porte le JSON), mais on le
    masque et on monte Editor.js par-dessus (cf. contenu_rich_editor.js). Le
    juriste n'édite jamais le JSON à la main."""

    def __init__(self, attrs=None):
        default = {"data-contenu-rich-editor": "1", "rows": 12}
        if attrs:
            default.update(attrs)
        super().__init__(default)

    JS = (
        "nitrates_admin/vendor/editorjs/editorjs.umd.min.js",
        "nitrates_admin/vendor/editorjs/header.umd.min.js",
        "nitrates_admin/vendor/editorjs/list-2.0.9.umd.js",
        "nitrates_admin/vendor/editorjs/quote.umd.min.js",
        "nitrates_admin/vendor/editorjs/table.umd.min.js",
        "nitrates_admin/foldable_tool.js",
        "nitrates_admin/indent_tune.js",
        "nitrates_admin/contenu_rich_editor.js",
    )
    CSS = ("nitrates_admin/contenu_rich_editor.css",)

    @property
    def media(self):
        # URLs versionnees (static_v) : sans ca le navigateur garde l'ancien
        # editeur en cache en dev (vu sur la comparaison de PC, #714).
        from envergo.nitrates.templatetags.nitrates_tags import static_v

        return forms.Media(
            js=[static_v(p) for p in self.JS],
            css={"all": [static_v(p) for p in self.CSS]},
        )


def _clean_blocs_json(valeur):
    """Parse la valeur postée par le widget (JSON string) -> objet Python.
    Vide -> enveloppe {schema, blocs:[]}. Lève ValidationError si illisible."""
    if isinstance(valeur, (dict, list)):
        return valeur
    if not valeur:
        return {"schema": 1, "blocs": []}
    try:
        return json.loads(valeur)
    except (TypeError, ValueError):
        raise forms.ValidationError(_("Contenu invalide (JSON illisible)."))


def _texte_item(item):
    texte = item.get("texte", "") if isinstance(item, dict) else item
    if isinstance(texte, list):
        texte = "".join(
            s if isinstance(s, str) else (s or {}).get("texte", "") for s in texte
        )
    return (texte or "").strip()


def _sous_puces(blocs):
    """{texte de la puce parente: [textes des sous-puces]} de tout le contenu
    (foldables compris)."""
    if isinstance(blocs, dict):
        blocs = blocs.get("blocs") or []
    trouvees = {}

    def items(liste):
        for item in liste or []:
            if not isinstance(item, dict):
                continue
            enfants = item.get("enfants") or []
            if enfants:
                trouvees.setdefault(_texte_item(item), []).extend(
                    _texte_item(e) for e in enfants
                )
            items(enfants)

    for bloc in blocs or []:
        data = (bloc or {}).get("data") or {}
        if bloc.get("type") == "liste":
            items(data.get("items"))
        elif bloc.get("type") == "foldable":
            for parent, enfants in _sous_puces(data.get("blocs")).items():
                trouvees.setdefault(parent, []).extend(enfants)
    return trouvees


def _textes_items(blocs):
    if isinstance(blocs, dict):
        blocs = blocs.get("blocs") or []
    textes = set()
    for bloc in blocs or []:
        data = (bloc or {}).get("data") or {}
        if bloc.get("type") == "liste":
            textes |= {_texte_item(i) for i in data.get("items") or []}
        elif bloc.get("type") == "foldable":
            textes |= _textes_items(data.get("blocs"))
    return textes


EDITEUR_LISTES_IMBRIQUEES = "listes-imbriquees"


def _clean_blocs_editeur(instance, valeur):
    """Blocs postés par l'éditeur. Le garde-fou des sous-puces ne vise que les
    envois d'un ancien éditeur resté en cache (sans signature) : l'éditeur
    actuel affiche les sous-puces, leur suppression y est donc voulue."""
    blocs = _clean_blocs_json(valeur)
    signe = (
        isinstance(blocs, dict)
        and blocs.pop("_editeur", None) == EDITEUR_LISTES_IMBRIQUEES
    )
    if instance.pk and not signe:
        verifier_sous_puces_conservees(instance.blocs, blocs)
    return blocs


def verifier_sous_puces_conservees(avant, apres):
    """Garde-fou : l'ancien éditeur admin jetait les sous-puces à
    l'enregistrement sans les afficher (incident du 14/10/2026). Pour un envoi
    de cet ancien éditeur, on refuse tout enregistrement qui ferait disparaître
    une sous-puce dont la puce parente est toujours là."""
    items_apres = _textes_items(apres)
    sous_puces_apres = _sous_puces(apres)
    perdues = [
        enfant
        for parent, enfants in _sous_puces(avant).items()
        if parent in items_apres
        for enfant in enfants
        if enfant not in sous_puces_apres.get(parent, [])
    ]
    if perdues:
        raise forms.ValidationError(
            "Enregistrement refusé, rien n'a été modifié : votre navigateur "
            "utilise une ancienne version de l'éditeur, qui supprimerait ces "
            "sous-puces : "
            + " ; ".join(f"« {p} »" for p in perdues)
            + ". Rechargez la page (Ctrl+Maj+R ou Cmd+Maj+R) puis recommencez."
        )


@admin.register(RpgCulture)
class RpgCultureAdmin(admin.ModelAdmin):
    list_display = ("code", "libelle", "code_groupe", "libelle_groupe")
    list_filter = ("code_groupe",)
    search_fields = ("code", "libelle", "libelle_groupe")
    ordering = ("code",)


class RegionListFilter(admin.SimpleListFilter):
    """Filtre par region avec le libelle en toutes lettres (jamais le code)."""

    title = "région"
    parameter_name = "region_code"

    def lookups(self, request, model_admin):
        return sorted(((c, l) for c, l in REGIONS.items()), key=lambda cl: cl[1])

    def queryset(self, request, queryset):
        if self.value():
            return queryset.filter(region_code=self.value())
        return queryset


def _boutons(html):
    """Boutons d'action d'une ligne : en flex avec un espace, ils ne se
    chevauchent plus quand la colonne est etroite (#718)."""
    return mark_safe(f'<div class="nitrates-actions-ligne">{html}</div>')


class StatutArbreFilter(admin.SimpleListFilter):
    """Statut des arbres, archives masquees par defaut (#718) : elles noient
    la liste. « Tout » les remontre."""

    title = "statut"
    parameter_name = "statut"
    DEFAUT = "en_cours"
    TOUT = "tout"

    def lookups(self, request, model_admin):
        return [
            (self.DEFAUT, "Brouillons et actifs"),
            (DecisionTree.STATUS_DRAFT, "Brouillons"),
            (DecisionTree.STATUS_ACTIVE, "Actifs"),
            (DecisionTree.STATUS_ARCHIVE, "Archives"),
            (self.TOUT, "Tout, archives comprises"),
        ]

    def value(self):
        return super().value() or self.DEFAUT

    def choices(self, changelist):
        for valeur, libelle in self.lookup_choices:
            yield {
                "selected": self.value() == valeur,
                "query_string": changelist.get_query_string(
                    {self.parameter_name: valeur}
                ),
                "display": libelle,
            }

    def queryset(self, request, queryset):
        valeur = self.value()
        if valeur == self.TOUT:
            return queryset
        if valeur == self.DEFAUT:
            return queryset.exclude(status=DecisionTree.STATUS_ARCHIVE)
        return queryset.filter(status=valeur)


@admin.register(DecisionTree)
class DecisionTreeAdmin(admin.ModelAdmin):
    change_list_template = "admin/nitrates/decisiontree/change_list.html"

    def has_change_permission(self, request, obj=None):
        # Liste : on laisse l'acces (les actions par ligne sont filtrees
        # par actions_links + les vues yaml_admin reverifient).
        if obj is None:
            return super().has_change_permission(request, obj)
        return can_change_tree(request.user, obj)

    def changelist_view(self, request, extra_context=None):
        # Injecte `can_edit_active` dans le contexte pour le template
        # custom change_list (qui cache le bouton "Editer l'arbre actif"
        # aux external_observator).
        extra_context = extra_context or {}
        extra_context["can_edit_active"] = can_edit_active(request.user)
        return super().changelist_view(request, extra_context=extra_context)

    def has_delete_permission(self, request, obj=None):
        if obj is None:
            return super().has_delete_permission(request, obj)
        return can_delete_tree(request.user, obj)

    list_display = (
        "id",
        "nom_col",
        "status_badge",
        "territoire_col",
        "weight_col",
        "maj_col",
        "actions_links",
    )
    list_display_links = ("id", "nom_col")
    list_filter = (StatutArbreFilter, "scope", RegionListFilter)
    search_fields = ("name", "region_code")

    def get_queryset(self, request):
        """Tri par defaut : actifs d'abord, puis par scope (national -> region
        -> zar), puis le plus recent. Les valeurs texte de status/scope ne
        s'ordonnent pas dans le bon ordre metier -> on annote un rang puis on
        ordonne dessus. Un clic sur un en-tete de colonne ecrase ce tri
        (comportement admin standard) ; c'est juste l'ordre au chargement.

        On pose l'annotation + l'order_by ICI (pas via l'attribut `ordering`)
        car ModelAdmin applique `ordering` avant l'annotation, ce qui ferait
        echouer la resolution des champs annotes."""
        from django.db.models import Case, IntegerField, Value, When

        qs = super().get_queryset(request)
        # La liste n'affiche ni `contenu` ni `contenu_yaml_brut`, mais Django
        # les charge et les deserialise pour chaque ligne : 1,4 Mo de JSON/YAML
        # pour 60 arbres (~11 kB de JSON par arbre, deserialise en objets
        # Python). Mesure locale : 41 ms -> 2 ms pour la liste complete.
        qs = qs.defer("contenu", "contenu_yaml_brut")
        return qs.annotate(
            _statut_rang=Case(
                When(status=DecisionTree.STATUS_ACTIVE, then=Value(0)),
                When(status=DecisionTree.STATUS_DRAFT, then=Value(1)),
                When(status=DecisionTree.STATUS_ARCHIVE, then=Value(2)),
                default=Value(3),
                output_field=IntegerField(),
            ),
            _scope_rang=Case(
                When(scope=DecisionTree.SCOPE_NATIONAL, then=Value(0)),
                When(scope=DecisionTree.SCOPE_REGION, then=Value(1)),
                When(scope=DecisionTree.SCOPE_ZAR, then=Value(2)),
                default=Value(3),
                output_field=IntegerField(),
            ),
        ).order_by("_statut_rang", "_scope_rang", "-activated_at", "-created_at")

    # `created_by` + `activation_map` sont affiches dans list_display : sans
    # select_related, 1 query par ligne pour les resoudre. Avec, des JOIN.
    list_select_related = ("created_by", "activation_map")
    readonly_fields = (
        "yaml_preview",
        "edit_link",
        "created_at",
        "updated_at",
        "activated_at",
        "created_by",
    )
    fieldsets = (
        (None, {"fields": ("name", "status", "parent", "edit_link")}),
        (
            "Zone d'activation (sélection dynamique PAN / PAR / ZAR)",
            {
                "fields": ("scope", "region_code", "activation_map", "weight"),
                "description": (
                    "PAN = national (ni région ni couche). PAR régional = "
                    "scope « region » + code région. ZAR = scope « zar » + "
                    "couche d'activation SIG. Le poids départage les "
                    "superpositions (le plus élevé gagne)."
                ),
            },
        ),
        (
            "Contenu YAML (lecture seule — utiliser l'éditeur pour modifier)",
            {"fields": ("yaml_preview",)},
        ),
        (
            "Métadonnées",
            {"fields": ("created_at", "updated_at", "activated_at", "created_by")},
        ),
    )

    @admin.display(description="Aperçu YAML")
    def yaml_preview(self, obj):
        """Rend le YAML avec coloration syntaxique Pygments.

        Theme `monokai` (fond sombre type Darcula). On force le theme
        independant du dark/light mode du systeme pour garder une
        coloration coherente.
        """
        if not obj or not obj.contenu_yaml_brut:
            return "(vide)"
        from pygments import highlight
        from pygments.formatters import HtmlFormatter
        from pygments.lexers import YamlLexer

        formatter = HtmlFormatter(
            cssclass="yaml-raw",
            linenos="inline",
            wrapcode=True,
            style="monokai",
        )
        css = formatter.get_style_defs(".yaml-raw")
        body = highlight(obj.contenu_yaml_brut, YamlLexer(), formatter)
        return format_html(
            "<style>{}\n"
            ".yaml-raw {{ max-height: 70vh; overflow: auto; "
            "border-radius: 4px; padding: 0.75rem 1rem; "
            "background: #272822 !important; "
            "color: #f8f8f2; "
            "font-family: ui-monospace, Menlo, monospace; "
            "font-size: 0.85rem; line-height: 1.5; }}\n"
            ".yaml-raw pre {{ background: transparent !important; "
            "color: inherit; margin: 0; }}\n"
            ".yaml-raw .linenos {{ color: #75715e; padding-right: 1rem; "
            "user-select: none; }}\n"
            "</style>{}",
            mark_safe(css),
            mark_safe(body),
        )

    @admin.display(description="Éditer")
    def edit_link(self, obj):
        """Lien vers l'éditeur YAML (depuis l'admin Django classique)."""
        if not obj or not obj.pk:
            return "—"
        view_url = reverse("nitrates_admin_yaml_tree") + f"?tree_id={obj.pk}"
        if obj.status == DecisionTree.STATUS_DRAFT:
            edit_url = view_url + "&mode=edition"
            return format_html(
                '<a class="button" href="{}">Voir</a> '
                '<a class="button" style="background:#1f4789;color:#fff;" href="{}">'
                "✏️ Éditer ce brouillon</a>",
                view_url,
                edit_url,
            )
        if obj.status == DecisionTree.STATUS_ACTIVE:
            # On passe tree_id pour que l'edition cible l'actif de CETTE zone
            # (PAN/PAR/ZAR), pas le PAN par defaut.
            edit_active_url = (
                reverse("nitrates_admin_yaml_edit_active") + f"?tree_id={obj.pk}"
            )
            return format_html(
                '<a class="button" href="{}">Voir</a> '
                '<a class="button" style="background:#1f4789;color:#fff;" href="{}">'
                "✏️ Éditer cet arbre</a>",
                view_url,
                edit_active_url,
            )
        # Archive
        clone_url = reverse("nitrates_admin_yaml_clone_confirm", kwargs={"pk": obj.pk})
        return format_html(
            '<a class="button" href="{}">Voir</a> '
            '<a class="button" href="{}">Cloner en draft</a>',
            view_url,
            clone_url,
        )

    @admin.display(description="Rég.", ordering="region_code")
    def region_col(self, obj):
        return libelle_region(obj.region_code) or "—"

    @admin.display(description="Nom", ordering="name")
    def nom_col(self, obj):
        # Couche d'activation sous le nom plutot qu'en colonne : la liste
        # tient en largeur (#718).
        if obj.activation_map_id:
            return format_html(
                '{}<br><small class="nitrates-arbre-couche">couche {}</small>',
                obj.name,
                obj.activation_map,
            )
        return obj.name

    @admin.display(description="Territoire", ordering="_scope_rang")
    def territoire_col(self, obj):
        from envergo.nitrates.onglet import territoire

        return format_html(
            '<span title="{}">{}</span>',
            " · ".join(
                x
                for x in (obj.get_scope_display(), libelle_region(obj.region_code))
                if x
            ),
            territoire(obj.scope, obj.region_code),
        )

    @admin.display(description="Modifié", ordering="updated_at")
    def maj_col(self, obj):
        from django.utils import timezone

        quand = timezone.localtime(obj.updated_at).strftime("%d/%m/%y %H:%M")
        # Nom, ou debut de l'email : un email entier elargit la colonne et
        # repousse les actions hors de l'ecran.
        auteur = obj.created_by and (
            obj.created_by.name or (obj.created_by.email or "").split("@")[0]
        )
        if auteur:
            return format_html(
                '{}<br><small class="nitrates-arbre-couche">par {}</small>',
                quand,
                auteur,
            )
        return quand

    @admin.display(description="Poids", ordering="weight")
    def weight_col(self, obj):
        return obj.weight

    @admin.display(description="Statut", ordering="status")
    def status_badge(self, obj):
        colors = {
            DecisionTree.STATUS_ACTIVE: "#1b5e20",
            DecisionTree.STATUS_DRAFT: "#e65100",
            DecisionTree.STATUS_ARCHIVE: "#616161",
        }
        bg = {
            DecisionTree.STATUS_ACTIVE: "#e8f5e9",
            DecisionTree.STATUS_DRAFT: "#fff3e0",
            DecisionTree.STATUS_ARCHIVE: "#f5f5f5",
        }
        return format_html(
            '<span style="background:{};color:{};padding:2px 8px;'
            'border-radius:3px;font-weight:600;font-size:0.85em;">{}</span>',
            bg.get(obj.status, "#eee"),
            colors.get(obj.status, "#333"),
            obj.get_status_display(),
        )

    @admin.display(description="Actions")
    def actions_links(self, obj):
        # Note : on n'a pas acces a request ici (limitation Django admin).
        # On affiche tous les boutons ; ceux qui menent a une vue non
        # autorisee retourneront 403 cote serveur. Les observateurs voient
        # donc le bouton Editer mais s'ils cliquent dessus ils sont
        # bloques par _check_editable / can_edit_active dans les vues.
        view_url = reverse("nitrates_admin_yaml_tree") + f"?tree_id={obj.pk}"
        edit_url = view_url + "&mode=edition"
        clone_url = reverse("nitrates_admin_yaml_clone_confirm", kwargs={"pk": obj.pk})
        # tree_id pour cibler l'actif de CETTE zone (PAN/PAR/ZAR), pas le PAN.
        edit_active_url = (
            reverse("nitrates_admin_yaml_edit_active") + f"?tree_id={obj.pk}"
        )
        if obj.status == DecisionTree.STATUS_DRAFT:
            # Draft : Voir + Éditer + Cloner (utile aux external_observator
            # pour cloner un draft d'autrui en faire le leur).
            return _boutons(
                f'<a class="button" href="{view_url}">Voir</a> '
                f'<a class="button" href="{edit_url}">Éditer</a> '
                f'<a class="button" href="{clone_url}">Cloner</a>'
            )
        if obj.status == DecisionTree.STATUS_ACTIVE:
            # Active : Voir + "Éditer" (intra : clone vers un draft puis
            # bascule) + Cloner explicite (utile aux observateurs externes
            # qui ne peuvent pas utiliser "Éditer" et ont besoin d'un point
            # d'entree pour creer leur propre brouillon).
            return _boutons(
                f'<a class="button" href="{view_url}">Voir</a> '
                f'<a class="button" href="{edit_active_url}">Éditer</a> '
                f'<a class="button" href="{clone_url}">Cloner</a>'
            )
        # Archive : Voir + Cloner (pas d'edition directe sur un archive).
        return _boutons(
            f'<a class="button" href="{view_url}">Voir</a> '
            f'<a class="button" href="{clone_url}">Cloner</a>'
        )

    actions = ["clone_to_draft"]

    @admin.action(description="Cloner en draft (1 seul à la fois)")
    def clone_to_draft(self, request, queryset):
        """Action admin : clone le tree selectionne en nouveau draft.

        N'accepte qu'une seule ligne a la fois (cloner plusieurs trees
        d'un coup n'a pas de sens : on perd le focus).
        """
        if queryset.count() != 1:
            self.message_user(
                request,
                "Sélectionnez exactement une ligne à cloner.",
                level=messages.ERROR,
            )
            return
        source = queryset.get()
        draft = DecisionTree.clone_to_draft(source, user=request.user)
        url = reverse("nitrates_admin_yaml_tree") + f"?tree_id={draft.pk}"
        self.message_user(
            request,
            f"Draft « {draft.name} » créé. Redirection vers l'éditeur.",
        )
        return redirect(url)


# ─── Référentiels (cf. carte #61 — migration referentiels.yaml) ───────────────


from envergo.nitrates.models import (  # noqa: E402
    BrancheCulturale,
    CodePrescription,
    Culture,
    EvenementPhenologique,
    Fertilisant,
    GroupeCultureUI,
    LienReference,
    NoteReglementaire,
)


class _ReferentielsListMixin:
    """Charge le CSS qui autorise le wrap des colonnes libelle_*/mots_cles
    sur les changelist des referentiels nitrates (carte #61). Sans ca,
    une longue valeur force une seule ligne et masque les colonnes
    suivantes."""

    class Media:
        css = {"all": ("nitrates_admin/referentiels_list.css",)}


@admin.register(GroupeCultureUI)
class GroupeCultureUIAdmin(_ReferentielsListMixin, admin.ModelAdmin):
    """Groupe affiché au 1er niveau de la cascade formulaire (UX seulement).

    Sert UNIQUEMENT à regrouper visuellement les cultures dans le 1er
    select du formulaire front. Aucune logique métier de l'arbre ne
    branche dessus -- l'arbre passe par Culture -> BrancheCulturale.
    """

    list_display = ("identifiant", "libelle_public", "ordre_affichage")
    search_fields = ("identifiant", "libelle_public")
    ordering = ("ordre_affichage", "libelle_public")


@admin.register(BrancheCulturale)
class BrancheCulturaleAdmin(_ReferentielsListMixin, admin.ModelAdmin):
    list_display = ("identifiant", "libelle_court", "ordre_affichage")
    search_fields = ("identifiant", "libelle_court")
    ordering = ("ordre_affichage", "identifiant")


class _JsonEmptyAsDictField(forms.JSONField):
    """Variante du JSONField admin qui traite `""` (textarea vide) comme
    `{}`. Sans ca, l'utilisateur qui vide le champ se prend une
    ValidationError "Enter a valid JSON" -> 500 visuel.
    """

    def to_python(self, value):
        if value is None or (isinstance(value, str) and value.strip() == ""):
            return {}
        return super().to_python(value)


class CultureAdminForm(forms.ModelForm):
    champs_prefill = _JsonEmptyAsDictField(
        required=False,
        widget=forms.Textarea(attrs={"rows": 4}),
        help_text=(
            "Champs à injecter dans le contexte quand cette culture est "
            'choisie. Ex pour Maïs : {"culture_irriguee_type": "mais"}. '
            "Laisser vide pour le cas nominal."
        ),
    )

    class Meta:
        fields = "__all__"


@admin.register(Culture)
class CultureAdmin(_ReferentielsListMixin, admin.ModelAdmin):
    form = CultureAdminForm
    list_display = (
        "identifiant",
        "libelle_public",
        "categorie",
        "branche_culturale",
        "occupation_sol",
        "ordre_affichage",
    )
    search_fields = ("identifiant", "libelle_public")
    autocomplete_fields = ("categorie", "branche_culturale")
    ordering = ("categorie__ordre_affichage", "ordre_affichage", "libelle_public")


@admin.register(Fertilisant)
class FertilisantAdmin(_ReferentielsListMixin, admin.ModelAdmin):
    list_display = (
        "identifiant",
        "libelle_public",
        "categorie",
        "type_reglementaire",
    )
    search_fields = ("identifiant", "libelle_public")
    # Ordre liste admin : par type reglementaire (type_0, type_Ia, ...)
    # puis alphabetique. Plus parlant que l'ordre d'affichage UI quand
    # on revoit le seed depuis l'admin.
    ordering = ("type_reglementaire", "libelle_public")


@admin.register(NoteReglementaire)
class NoteReglementaireAdmin(_ReferentielsListMixin, admin.ModelAdmin):
    list_display = ("identifiant", "libelle_court", "ordre_affichage")
    search_fields = ("identifiant", "libelle_court")
    ordering = ("ordre_affichage", "identifiant")


class SourcesReglementairesField(forms.Field):
    """Saisie des sources d'une PC (#700) : une ligne par texte cité,
    « texte | articles | lien ». Le lien est une URL ou « ref:<identifiant> »
    d'un lien de référence. Stocké en liste de dicts (JSON)."""

    widget = forms.Textarea(attrs={"rows": 3, "cols": 100})

    def prepare_value(self, value):
        if isinstance(value, str):
            return value
        lignes = []
        for s in value or []:
            if not isinstance(s, dict):
                continue
            lien = f"ref:{s['lien_ref']}" if s.get("lien_ref") else s.get("lien", "")
            morceaux = [s.get("texte", ""), s.get("articles", ""), lien]
            while morceaux and not morceaux[-1]:
                morceaux.pop()
            lignes.append(" | ".join(morceaux))
        return "\n".join(lignes)

    def to_python(self, value):
        from envergo.nitrates.sources_pc import normaliser_sources

        if isinstance(value, list):
            return normaliser_sources(value)
        sources = []
        for n, ligne in enumerate((value or "").splitlines(), start=1):
            if not ligne.strip():
                continue
            morceaux = [m.strip() for m in ligne.split("|")]
            if len(morceaux) > 3:
                raise forms.ValidationError(
                    f"Ligne {n} : au plus 3 colonnes « texte | articles | lien »."
                )
            morceaux += [""] * (3 - len(morceaux))
            texte, articles, lien = morceaux
            if not texte:
                raise forms.ValidationError(f"Ligne {n} : le texte cité est vide.")
            source = {"texte": texte, "articles": articles}
            if lien.startswith("ref:"):
                ident = lien[4:].strip()
                if not LienReference.objects.filter(identifiant=ident).exists():
                    raise forms.ValidationError(
                        f"Ligne {n} : lien de référence « {ident} » inconnu."
                    )
                source["lien_ref"] = ident
            elif lien:
                if not lien.startswith(("https://", "http://", "/")):
                    raise forms.ValidationError(
                        f"Ligne {n} : le lien doit commencer par https:// "
                        "(ou ref:<identifiant>)."
                    )
                source["lien"] = lien
            sources.append(source)
        return normaliser_sources(sources)


class CodePrescriptionForm(MotifRevisionFormMixin, forms.ModelForm):
    """Form admin du PC : le champ `blocs` est édité via l'éditeur WYSIWYG
    (carte #136), comme ContenuRichDSFR. Le JSON est produit sous le capot.

    Valide aussi la cohérence des composants de fusion (#147) — un M2M
    n'est pas vérifiable dans Model.clean() (instance pas encore sauvée).
    """

    class Meta:
        model = CodePrescription
        fields = "__all__"
        widgets = {"blocs": ContenuRichEditorWidget}

    sources_reglementaires = SourcesReglementairesField(
        label="Sources réglementaires",
        required=False,
        help_text=(
            "Une ligne par texte cité : « texte | articles | lien ». Ex : "
            "« Arrêté préfectoral régional du 19/07/2024 (PAR 7 "
            "Auvergne-Rhône-Alpes) | art. 2-I 2° a | https://… ». Lien "
            "optionnel : URL, ou ref:<identifiant> d'un lien de référence. "
            "Affichées en fin de rédaction sous « Référence(s) » ; une "
            "section « Référence » encore rédigée dans le contenu est alors "
            "masquée au rendu."
        ),
    )

    def clean_blocs(self):
        return _clean_blocs_editeur(self.instance, self.cleaned_data.get("blocs"))

    def clean(self):
        cleaned = super().clean()
        composants = cleaned.get("composants_fusion")
        if not composants:
            return cleaned
        if cleaned.get("variante_de"):
            raise forms.ValidationError(
                "Une déclinaison géographique ne porte pas de composants : "
                "les composants vivent sur la fusion de base, la déclinaison "
                "n'a que « déclinaison de »."
            )
        for composant in composants:
            if self.instance.pk and composant.pk == self.instance.pk:
                raise forms.ValidationError(
                    "Une fusion ne peut pas se contenir elle-même."
                )
            if composant.variante_de_id:
                raise forms.ValidationError(
                    f"Composant « {composant.identifiant} » : une fusion "
                    "regroupe des PC de base, pas des déclinaisons "
                    "géographiques."
                )
            if composant.composants_fusion.exists():
                raise forms.ValidationError(
                    f"Composant « {composant.identifiant} » : pas de fusion "
                    "de fusions."
                )
        return cleaned


@admin.register(CodePrescription)
class CodePrescriptionAdmin(
    HistoriqueAdminMixin, _ReferentielsListMixin, admin.ModelAdmin
):
    form = CodePrescriptionForm
    list_display = (
        "identifiant",
        "mots_cles",
        "scope",
        "region_code",
        "variante_de",
        "a_du_contenu_riche",
        "toujours_affiche",
        "plafond",
        "note_reglementaire",
        "a_des_sources",
        "ordre_affichage",
    )
    list_filter = ("scope", "region_code", "plafond", "toujours_affiche")
    search_fields = ("identifiant", "mots_cles")
    autocomplete_fields = ("note_reglementaire", "variante_de")
    filter_horizontal = ("composants_fusion",)
    ordering = ("ordre_affichage", "identifiant")
    readonly_fields = ("apercu_rendu", "feuilles_arbres_actifs", "historique_revisions")
    change_form_template = "admin/nitrates/codeprescription/change_form.html"
    delete_confirmation_template = (
        "admin/nitrates/codeprescription/delete_confirmation.html"
    )
    delete_selected_confirmation_template = (
        "admin/nitrates/codeprescription/delete_selected_confirmation.html"
    )

    def delete_model(self, request, obj):
        # Retire la PC des arbres actifs et brouillons avant de la supprimer
        # (#715) : plus de reference vide a corriger a la main. Meme
        # transaction que la suppression (delete_view est atomique).
        from envergo.nitrates.yaml_admin.suppression_pc import nettoyer_arbres

        nettoyer_arbres(obj.identifiant, request.user)
        super().delete_model(request, obj)

    def delete_queryset(self, request, queryset):
        from django.db import transaction

        from envergo.nitrates.yaml_admin.suppression_pc import nettoyer_arbres

        with transaction.atomic():
            for pc in queryset:
                nettoyer_arbres(pc.identifiant, request.user)
            super().delete_queryset(request, queryset)

    def change_view(self, request, object_id, form_url="", extra_context=None):
        # Comparaison avec une autre PC (#714) : liste du selecteur.
        extra_context = extra_context or {}
        extra_context["pc_comparables"] = [
            {"identifiant": pc.identifiant, "titre": pc.titre}
            for pc in CodePrescription.objects.exclude(pk=object_id).order_by(
                "identifiant"
            )
        ]
        extra_context["pc_comparer"] = request.GET.get("comparer", "")
        return super().change_view(request, object_id, form_url, extra_context)

    @admin.display(description="Feuilles des arbres actifs")
    def feuilles_arbres_actifs(self, obj):
        """Feuilles des arbres actifs sur lesquelles cette PC s'affiche, y
        compris par fusion ou declinaison (une PC regionale n'est citee par
        aucun arbre)."""
        if not obj or not obj.pk:
            return "— (enregistrer d'abord)"
        from django.template.loader import render_to_string

        from envergo.nitrates.yaml_admin.usages_pc import feuilles_ou_apparait

        return mark_safe(
            render_to_string(
                "admin/nitrates/codeprescription/_feuilles_arbres.html",
                {"usages": feuilles_ou_apparait(obj)},
            )
        )

    @admin.display(description="Sources", boolean=True)
    def a_des_sources(self, obj):
        """PC dont les textes fondateurs sont saisis en données structurées
        (#700)."""
        return bool(obj.sources_reglementaires)

    @admin.display(description="Contenu riche", boolean=True)
    def a_du_contenu_riche(self, obj):
        """Indique en liste si le PC a un contenu riche (champ `blocs`) saisi,
        sinon il retombe sur le texte legacy (carte #136)."""
        b = obj.blocs
        if isinstance(b, dict):
            return bool(b.get("blocs"))
        return bool(b)

    @admin.display(description="Aperçu du rendu")
    def apercu_rendu(self, obj):
        """Lien (nouvel onglet) vers la prévisualisation du rendu HTML DSFR de
        ce PC (carte #136)."""
        if not obj or not obj.pk:
            return "— (enregistrer d'abord)"
        url = reverse("nitrates_admin_contenu_rich_preview") + f"?type=pc&id={obj.pk}"
        return format_html(
            '<a class="button" href="{}" target="_blank" rel="noopener">'
            "🔎 Prévisualiser le rendu</a>",
            url,
        )


@admin.register(EvenementPhenologique)
class EvenementPhenologiqueAdmin(_ReferentielsListMixin, admin.ModelAdmin):
    list_display = ("identifiant", "libelle_public", "date_calendrier")
    search_fields = ("identifiant", "libelle_public")
    ordering = ("identifiant",)


@admin.register(LienReference)
class LienReferenceAdmin(_ReferentielsListMixin, admin.ModelAdmin):
    """Liens syndiqués des contenus riches (#467). Changer l'`url` ici met à
    jour instantanément tous les segments {lien_ref} qui la référencent."""

    list_display = ("identifiant", "url", "libelle")
    search_fields = ("identifiant", "url", "libelle", "description")
    ordering = ("identifiant",)


from envergo.nitrates.models import DepartementOuverture  # noqa: E402


@admin.register(DepartementOuverture)
class DepartementOuvertureAdmin(admin.ModelAdmin):
    """Ouverture géographique du simulateur (carte #57).

    Le pilotage visuel se fait sur la page dédiée « Ouverture géographique »
    (drag&drop). Cet admin ORM offre une vue tabulaire + actions bulk en
    secours (filtre par région, ouvrir/fermer une sélection).
    """

    list_display = ("code", "nom", "region_label", "est_ouvert")
    list_filter = ("est_ouvert", "region_label")
    search_fields = ("code", "nom", "region_label", "region_code")
    list_editable = ("est_ouvert",)
    ordering = ("region_label", "ordre_affichage", "code")
    actions = ("ouvrir_selection", "fermer_selection")

    # Actions réservées aux comptes qui peuvent modifier (refs #705).
    @admin.action(
        permissions=["change"],
        description="Ouvrir le simulateur pour les départements sélectionnés",
    )
    def ouvrir_selection(self, request, queryset):
        n = queryset.update(est_ouvert=True)
        self.message_user(request, f"{n} département(s) ouvert(s).")

    @admin.action(
        permissions=["change"],
        description="Fermer le simulateur pour les départements sélectionnés",
    )
    def fermer_selection(self, request, queryset):
        n = queryset.update(est_ouvert=False)
        self.message_user(request, f"{n} département(s) fermé(s).")


# ─── Couleurs des zones sur la carte du simulateur ───────────────────────────

from envergo.nitrates.models import CouleurZone  # noqa: E402


@admin.register(CouleurZone)
class CouleurZoneAdmin(admin.ModelAdmin):
    """Couleur de chaque bassin ZV sur la carte. Prise en compte au
    rechargement de la page (pas de cache sur les couleurs)."""

    list_display = ("cle", "libelle", "apercu", "couleur", "map_type")
    list_editable = ("couleur",)
    list_filter = ("map_type",)
    search_fields = ("cle", "libelle")

    @admin.display(description="Aperçu")
    def apercu(self, obj):
        return format_html(
            '<span style="display:inline-block;width:2.5em;height:1em;'
            'background:{};border:1px solid #666"></span>',
            obj.couleur,
        )


# ─── Contenu riche éditable « textes volants » (carte #131) ──────────────────

from envergo.nitrates.models import ContenuRichDSFR  # noqa: E402


class ContenuRichDSFRForm(MotifRevisionFormMixin, forms.ModelForm):
    # Les juristes n'écrivent pas de JSON : les termes déclencheurs s'éditent
    # en « une variante par ligne » et sont convertis ↔ liste (carte #110).
    termes_declencheurs = forms.CharField(
        required=False,
        label="Termes déclencheurs",
        widget=forms.Textarea(attrs={"rows": 4}),
        help_text=(
            "Une variante par ligne (ex. « C/N » puis « rapport C/N »). "
            "Le titre public est toujours cliquable, inutile de le répéter."
        ),
    )

    class Meta:
        model = ContenuRichDSFR
        fields = "__all__"
        widgets = {"blocs": ContenuRichEditorWidget}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk:
            self.initial["termes_declencheurs"] = "\n".join(self.instance.liste_termes)

    def clean_blocs(self):
        return _clean_blocs_editeur(self.instance, self.cleaned_data.get("blocs"))

    def clean_termes_declencheurs(self):
        brut = self.cleaned_data.get("termes_declencheurs") or ""
        return [ligne.strip() for ligne in brut.splitlines() if ligne.strip()]


@admin.register(ContenuRichDSFR)
class ContenuRichDSFRAdmin(HistoriqueAdminMixin, admin.ModelAdmin):
    form = ContenuRichDSFRForm
    list_display = (
        "cle",
        "libelle_admin",
        "type_contenu",
        "titre_public",
        "categorie",
        "updated_at",
    )
    list_filter = ("type_contenu", "categorie")
    search_fields = ("cle", "libelle_admin", "titre_public")
    readonly_fields = ("updated_at", "apercu_rendu", "historique_revisions")
    fieldsets = (
        (
            None,
            {
                "fields": (
                    "cle",
                    "libelle_admin",
                    "blocs",
                    "motif_modification",
                    "updated_at",
                    "apercu_rendu",
                )
            },
        ),
        (
            "Glossaire (définitions — carte #110)",
            {
                "fields": (
                    "type_contenu",
                    "titre_public",
                    "categorie",
                    "termes_declencheurs",
                ),
                "description": (
                    "Une « définition » apparaît sur la page Aide & définitions "
                    "et rend son terme cliquable dans le simulateur."
                ),
            },
        ),
        ("Historique", {"fields": ("historique_revisions",)}),
    )

    @admin.display(description="Aperçu du rendu")
    def apercu_rendu(self, obj):
        """Lien (nouvel onglet) vers la prévisualisation du rendu HTML DSFR de
        ce contenu (carte #136)."""
        if not obj or not obj.pk:
            return "— (enregistrer d'abord)"
        url = reverse("nitrates_admin_contenu_rich_preview") + f"?type=rich&id={obj.pk}"
        return format_html(
            '<a class="button" href="{}" target="_blank" rel="noopener">'
            "🔎 Prévisualiser le rendu</a>",
            url,
        )


# ─── Retours utilisateurs (cartes #284/#287/#285) ───────────────────────────
# Admin en lecture seule : les retours sont collectés côté public, on ne fait
# que les consulter/exporter ici. On n'autorise pas la création/édition (ce
# sont des données brutes d'utilisateurs, append-only).
#
# Pour un signalement « bug » (#285), le champ `contexte` embarque le maximum
# d'infos techniques dumpées par le navigateur (URL, user-agent, taille écran,
# logs console, requêtes réseau). On le rend lisible ci-dessous plutôt que de
# laisser du JSON brut.


@admin.register(RetourUtilisateur)
class RetourUtilisateurAdmin(admin.ModelAdmin):
    list_display = (
        "cree_le",
        "type",
        "note",
        "a_email",
        "region_col",
        "apercu_commentaire",
    )
    list_filter = ("type", "consentement_email", RegionListFilter)
    search_fields = ("email", "commentaire", "region_code")
    date_hierarchy = "cree_le"
    ordering = ("-cree_le",)
    readonly_fields = (
        "type",
        "note",
        "commentaire",
        "email",
        "consentement_email",
        "region_col",
        "contexte_lisible",
        "contexte",
        "cree_le",
    )

    @admin.display(description="Région", ordering="region_code")
    def region_col(self, obj):
        return libelle_region(obj.region_code) or "—"

    @admin.display(description="A un email", boolean=True)
    def a_email(self, obj):
        return obj.a_email

    @admin.display(description="Commentaire")
    def apercu_commentaire(self, obj):
        txt = (obj.commentaire or "").strip()
        return (txt[:60] + "…") if len(txt) > 60 else txt

    @admin.display(description="Contexte technique (bug)")
    def contexte_lisible(self, obj):
        """Rend le `contexte` d'un signalement bug (#285) sous forme lisible :
        infos page + logs console + requêtes réseau. Pour les autres types, le
        contexte est du JSON anonyme minimal, on le laisse tel quel."""
        ctx = obj.contexte or {}
        if not isinstance(ctx, dict) or not ctx:
            return "—"

        def _bloc(titre, corps):
            return format_html(
                '<div style="margin-bottom:1em"><strong>{}</strong>'
                '<pre style="white-space:pre-wrap;background:#f6f6f6;'
                'padding:.5em;border-radius:4px;max-height:22em;overflow:auto">'
                "{}</pre></div>",
                titre,
                corps,
            )

        parties = []

        infos = {
            "URL": ctx.get("url"),
            "Titre page": ctx.get("titre_page"),
            "User-agent": ctx.get("user_agent"),
            "Écran": ctx.get("viewport"),
            "Référent": ctx.get("referrer"),
            "Horodatage client": ctx.get("horodatage"),
        }
        infos_txt = "\n".join(f"{k} : {v}" for k, v in infos.items() if v)
        if infos_txt:
            parties.append(_bloc("Page", infos_txt))

        logs = ctx.get("console") or []
        if logs:
            lignes = "\n".join(
                f"[{e.get('level', '?')}] {e.get('message', '')}"
                for e in logs
                if isinstance(e, dict)
            )
            parties.append(_bloc(f"Console ({len(logs)} entrées)", lignes))

        reseau = ctx.get("network") or []
        if reseau:
            lignes = "\n".join(
                f"{e.get('method', '?')} {e.get('url', '')} "
                f"→ {e.get('status', '?')}"
                for e in reseau
                if isinstance(e, dict)
            )
            parties.append(_bloc(f"Réseau ({len(reseau)} requêtes)", lignes))

        if not parties:
            return "—"
        return mark_safe("".join(parties))

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        # Lecture seule : on autorise l'accès à la fiche (consultation) mais pas
        # l'édition (tous les champs sont readonly ci-dessus).
        return True

    def has_delete_permission(self, request, obj=None):
        # On garde la possibilité de purge RGPD (droit à l'effacement).
        return True


# ─── Référentiels APLSH (POC calculette APLSH) ────────────────────────────────

from envergo.nitrates.models import ReferentielAPLSH  # noqa: E402


class ReferentielAPLSHForm(forms.ModelForm):
    class Meta:
        model = ReferentielAPLSH
        fields = "__all__"
        widgets = {
            "tableau_produits": forms.Textarea(
                attrs={
                    "rows": 28,
                    "style": "font-family: monospace; width: 100%; "
                    "white-space: pre; overflow-x: auto;",
                }
            ),
            "tableau_generique": forms.Textarea(
                attrs={
                    "rows": 16,
                    "style": "font-family: monospace; width: 100%; "
                    "white-space: pre; overflow-x: auto;",
                }
            ),
        }


@admin.register(ReferentielAPLSH)
class ReferentielAPLSHAdmin(admin.ModelAdmin):
    form = ReferentielAPLSHForm
    change_form_template = "admin/nitrates/referentielaplsh/change_form.html"

    # POC : invisible et inaccessible hors flag NITRATES_POC_APLSH.
    def has_module_permission(self, request):
        return settings.NITRATES_POC_APLSH and super().has_module_permission(request)

    def has_view_permission(self, request, obj=None):
        return settings.NITRATES_POC_APLSH and super().has_view_permission(request, obj)

    def has_add_permission(self, request):
        return settings.NITRATES_POC_APLSH and super().has_add_permission(request)

    def has_change_permission(self, request, obj=None):
        return settings.NITRATES_POC_APLSH and super().has_change_permission(
            request, obj
        )

    def has_delete_permission(self, request, obj=None):
        return settings.NITRATES_POC_APLSH and super().has_delete_permission(
            request, obj
        )

    def render_change_form(self, request, context, *args, **kwargs):
        # Liste des fertilisants pour le select de l'éditeur tableau JS.
        from envergo.nitrates.models_referentiels import Fertilisant

        context["fertilisants_aplsh"] = [
            {"id": f.identifiant, "libelle": f.libelle_public}
            for f in Fertilisant.objects.order_by("libelle_public")
        ]
        return super().render_change_form(request, context, *args, **kwargs)

    list_display = (
        "region_code",
        "intitule",
        "actif",
        "plafond_defaut_kg_n_ha",
        "nb_produits",
        "a_grille_generique",
        "updated_at",
    )
    list_filter = ("actif",)
    readonly_fields = ("updated_at",)
    fieldsets = (
        (None, {"fields": ("region_code", "intitule", "source", "actif")}),
        (
            "Méta-paramètres",
            {
                "fields": (
                    "plafond_defaut_kg_n_ha",
                    "fin_apports_ete",
                    "fin_apports_ete_generique",
                )
            },
        ),
        (
            "Tableaux de valeurs (parsés et validés à l'enregistrement)",
            {"fields": ("tableau_produits", "tableau_generique")},
        ),
        ("Divers", {"fields": ("notes", "updated_at")}),
    )

    @admin.display(description="Produits")
    def nb_produits(self, obj):
        return len(obj.tableau_produits_parse)

    @admin.display(description="Grille générique", boolean=True)
    def a_grille_generique(self, obj):
        return bool(obj.tableau_generique_parse)


from envergo.nitrates import admin_perimetre  # noqa: E402,F401

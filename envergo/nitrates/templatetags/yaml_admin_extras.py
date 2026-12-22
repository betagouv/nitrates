"""Filtres et tags template pour le viewer YAML admin (phase 2bis)."""

from django import template
from django.utils.html import escape

from envergo.nitrates.yaml_admin.tags import get_tags
from envergo.nitrates.yaml_admin.tags import regime_tag as _regime_tag
from envergo.nitrates.yaml_tree.rappels_dates import rappels_pour_regle, resume_groupes

register = template.Library()


@register.filter
def tags_for(data, kind):
    if not isinstance(data, dict):
        return []
    return get_tags(kind, data)


@register.filter
def regime_tag(regime):
    """Tag visuel pour un `regime` de periode (interdiction, autorisation...)."""
    return _regime_tag(regime)


@register.filter
def codes_pc_periode(periode):
    """Codes de prescription limites a une periode (#729), en liste."""
    from envergo.nitrates.yaml_tree.parcours import codes_prescription_periode

    return codes_prescription_periode(periode)


@register.filter
def affichage_pc_periode_libelle(periode):
    """Libelle court du mode d'affichage des prescriptions d'une periode
    (#755), vide pour le tiroir (le defaut)."""
    from envergo.nitrates.yaml_tree.parcours import affichage_pc_periode

    return {
        "sous_periode": "sous la période",
        "sous_calendrier": "sous le calendrier",
    }.get(affichage_pc_periode(periode), "")


@register.simple_tag
def rappel_input(arbre, regle, input_id):
    """Rappel réglementaire (#407) que l'arbre applique à cet input de cette
    feuille, ou None. Déclaré une fois au niveau de l'arbre (bloc
    `rappels_dates`), affiché sur chaque feuille concernée."""
    if not isinstance(regle, dict) or not regle.get("id"):
        return None
    return rappels_pour_regle(arbre, regle["id"]).get(input_id)


def _bloc_racine_yaml(arbre, cle: str) -> str:
    from io import StringIO

    from ruamel.yaml import YAML

    bloc = (arbre or {}).get(cle)
    if not bloc:
        return ""
    yaml = YAML()
    yaml.width = 4096
    yaml.default_flow_style = None
    buf = StringIO()
    yaml.dump(bloc, buf)
    return buf.getvalue()


@register.simple_tag
def rappels_dates_yaml(arbre):
    """Bloc `rappels_dates` en YAML, pour le champ d'édition de l'éditeur."""
    return _bloc_racine_yaml(arbre, "rappels_dates")


@register.simple_tag
def post_traitements_yaml(arbre):
    """Bloc `post_traitements` en YAML, pour le champ d'édition (#703)."""
    return _bloc_racine_yaml(arbre, "post_traitements")


@register.simple_tag
def post_traitements_panneau(tree):
    """Contexte du tableau des post-traitements de l'arbre (#703) : règles
    dans leur ordre d'application, condition lue en français, effets."""
    # Import tardif : le module de vues importe les gabarits.
    from envergo.nitrates.views_admin_post_traitements import contexte_panneau

    return contexte_panneau(tree)


@register.simple_tag
def rappels_dates_arbre(arbre):
    """Groupes du bloc racine `rappels_dates` avec conditions et phrases."""
    return resume_groupes(arbre)


@register.filter(name="code_inline")
def code_inline(texte):
    """Rend les passages entre accents graves en <code> (messages de
    l'analyse d'une condition), le reste échappé."""
    import re

    from django.utils.html import escape
    from django.utils.safestring import mark_safe

    return mark_safe(  # noqa: S308 (texte échappé avant insertion des balises)
        re.sub(r"`([^`]*)`", r"<code>\1</code>", escape(texte or ""))
    )


@register.filter(name="split")
def split_filter(value, sep=","):
    """Filtre simple pour splitter une chaine dans un template."""
    if not value:
        return []
    return str(value).split(sep)


@register.simple_tag
def join_path(ancestors_str, node_id):
    """Concatene un parent_path string avec un id pour produire le path
    courant. ancestors_str peut etre vide (racine)."""
    if ancestors_str:
        return f"{ancestors_str}/{node_id}"
    return node_id


@register.simple_tag
def is_open(open_paths, path):
    """True si ce path est dans le set des noeuds ouverts."""
    if open_paths is None:
        return False
    return path in open_paths


@register.simple_tag
def fold_link(querystring_base, expand_paths, expand_deep_paths, path, deep=False):
    """Construit l'URL pour ouvrir/refermer un noeud.

    deep=False : ajoute le path dans expand
    deep=True  : ajoute le path dans expand_deep (recursif)

    Conserve l'etat existant des autres noeuds (toggle implicite : si
    le path est deja dans la liste cible, on l'enleve, sinon on l'ajoute)."""
    expand = list(expand_paths or [])
    expand_deep = list(expand_deep_paths or [])

    if deep:
        if path in expand_deep:
            expand_deep = [p for p in expand_deep if p != path]
        else:
            expand_deep.append(path)
    else:
        if path in expand:
            expand = [p for p in expand if p != path]
        else:
            expand.append(path)

    parts = []
    if querystring_base:
        parts.append(querystring_base)
    parts += [f"expand={escape(p)}" for p in expand]
    parts += [f"expand_deep={escape(p)}" for p in expand_deep]
    return "?" + "&".join(parts) if parts else "?"


_KIND_LABELS = {
    "noeud_formulaire_culture": "🌱 Question — culture",
    "noeud_formulaire_sous_culture": "🌿 Question — sous-culture",
    "noeud_formulaire_type_fertilisant": "💧 Question — type de fertilisant",
    "noeud_formulaire_complement": "➕ Question — complément",
    "noeud_catalogue": "📋 Catalogue (SIG / référentiel / calcul / expression)",
    "regle": "⚖️ Règle (interdiction, plafond, calculatrice…)",
    "renvoi_vers": "↪️ Renvoi vers une règle existante",
    "renvoi_arbre": "🔀 Renvoi vers un autre arbre (région / national)",
    "feuille_vide": "∅ Feuille vide (réponse sans règle — PAR/ZAR)",
}


@register.filter
def kind_label(kind):
    """Libelle humain pour un kind d'enfant autorise."""
    return _KIND_LABELS.get(kind, kind)


@register.simple_tag
def reset_link(querystring_base):
    """Lien qui efface tous les expand/expand_deep mais garde vue + filtre."""
    if querystring_base:
        return "?" + querystring_base
    return "?"


_CACHE_ARBRES: dict = {}


def _contexte_arbre(tree_pk):
    """(point par defaut du scope, zone de l'arbre) pour `tree_pk`, cache
    quelques secondes : un rendu d'arbre appelle ces tags des centaines de fois.

    Point par defaut :
      - scope ZAR        -> point A L'INTERIEUR de sa couche d'activation
                            (point_on_surface), sinon point ZAR connu
      - scope region     -> point PAR de la region
      - sinon (PAN, ...) -> None (resolveur SIG du chemin)
    Zone : {scope, region_code, activation_map_id}, sert a verifier le point
    (cf. preview_points, #584). Le point retourne porte son code_insee quand
    la zone se resout par commune (Zones Est)."""
    import time

    from envergo.nitrates.models import DecisionTree
    from envergo.nitrates.yaml_admin.preview import (
        point_for_activation_map,
        point_par_defaut_scope,
    )

    entree = _CACHE_ARBRES.get(tree_pk)
    if entree and time.monotonic() - entree[0] < 30:
        return entree[1]
    try:
        tree = DecisionTree.objects.select_related("activation_map").get(pk=tree_pk)
    except (DecisionTree.DoesNotExist, ValueError, TypeError):
        return None, None
    if tree.scope == DecisionTree.SCOPE_ZAR:
        point = point_for_activation_map(tree.activation_map) or point_par_defaut_scope(
            tree.scope, tree.region_code
        )
    else:
        point = point_par_defaut_scope(
            tree.scope, tree.region_code
        ) or point_for_activation_map(tree.activation_map)
    zone = {
        "scope": tree.scope,
        "region_code": tree.region_code or "",
        "activation_map_id": tree.activation_map_id,
    }
    _CACHE_ARBRES[tree_pk] = (time.monotonic(), (point, zone))
    return point, zone


def _activation_point(tree_pk):
    """Point par defaut du scope de l'arbre (cf. _contexte_arbre)."""
    return _contexte_arbre(tree_pk)[0]


@register.simple_tag
def preview_url_regle(arbre, parent_path_str, valeur, tree_pk, tree_status="draft"):
    """Construit l'URL preview pour une règle (feuille) d'une branche.

    Une règle est dans une branche d'un nœud parent. On calcule les params
    via le path parent + on injecte {champ_du_parent: valeur} pour que le
    simulateur descende jusqu'à la branche correspondante.
    """
    from envergo.nitrates.yaml_admin import editor
    from envergo.nitrates.yaml_admin.preview import (
        build_preview_url,
        compute_simulator_params,
    )

    if not parent_path_str:
        parent_path: tuple = ()
    else:
        parent_path = tuple(p for p in parent_path_str.split("/") if p)
    # Champ du parent + valeur de la branche : permet au simulateur de
    # descendre jusqu'à la regle ciblee. On passe la combinaison comme
    # leaf_branch a compute_simulator_params pour qu'elle soit aussi prise
    # en compte par le resolveur SIG / cascade form (typiquement quand la
    # branche feuille est sur un catalogue note_5/montagne).
    parent = editor.get_node_at(arbre, parent_path)
    point, zone = _contexte_arbre(tree_pk)
    leaf_branch = None
    if isinstance(parent, dict):
        champ = parent.get("champ")
        if champ and valeur is not None:
            leaf_branch = (champ, _coerce_valeur_for_constraint(valeur))
    params = compute_simulator_params(
        arbre,
        parent_path,
        leaf_branch=leaf_branch,
        point_override=point,
        zone_arbre=zone,
    )
    use_draft_id = tree_status != "active"
    return build_preview_url(tree_pk if use_draft_id else None, params)


def _coerce_valeur_for_constraint(v):
    """Garde le typage natif (bool/str) pour matcher les comparaisons des
    resolveurs SIG (qui utilisent `is True`, `== "montagne_note_6"`, etc.).
    Sert pour leaf_branch ; pour les params URL on continue d'utiliser
    `_stringify_valeur_for_url`."""
    return v


def _stringify_valeur_for_url(v):
    if v is True:
        return "True"
    if v is False:
        return "False"
    return str(v)


@register.simple_tag
def preview_url(arbre, path_str, tree_pk, tree_status="draft"):
    """Construit l'URL preview du simulateur pour un noeud.

    `arbre` : dict de l'arbre (root key "arbre").
    `path_str` : path slash-joined (ex: "n_zvn/q_occupation_sol/q_colza").
    `tree_pk` : pk du tree.
    `tree_status` : "draft" / "active" / "archive". Si "active" on n'ajoute
       pas `draft_tree_id` (le simulateur charge deja l'actif par defaut).

    Retourne `/simulateur/?[draft_tree_id=<pk>&]<param1>=<val1>...`
    """
    from envergo.nitrates.yaml_admin.preview import (
        build_preview_url,
        compute_simulator_params,
    )

    if not path_str:
        path: tuple = ()
    else:
        path = tuple(p for p in path_str.split("/") if p)
    point, zone = _contexte_arbre(tree_pk)
    params = compute_simulator_params(
        arbre, path, point_override=point, zone_arbre=zone
    )
    # Si on previsualise un draft (statut != active), on injecte draft_tree_id.
    # Sur l'arbre actif, l'URL n'a pas besoin de ce param (le simulateur le
    # charge par defaut) -- ca evite une URL avec un id qui pointe sur l'actif.
    use_draft_id = tree_status != "active"
    return build_preview_url(tree_pk if use_draft_id else None, params)


@register.simple_tag(takes_context=True)
def admin_url_for_resultat(context, chemin, draft_tree_id=None, tree_pk=None):
    """Lien retour depuis le simulateur (panneau debug "Chemin parcouru")
    vers l'admin YAML, ciblé sur le dernier nœud du chemin de résolution.

    Symétrique du bouton ↗ depuis l'admin vers le simulateur.

    - Si `draft_tree_id` est fourni, on cible ce tree (perm verifiee via
      can_preview_tree).
    - Sinon si `tree_pk` est fourni (= l'arbre qui a EMIS la regle dans la
      cascade, PAN/PAR/ZAR), on cible CET arbre.
    - Sinon, fallback sur le PAN national.
    - Visible uniquement pour staff (= acces admin YAML).
    Retourne "" si l'utilisateur ne peut pas / n'a rien a voir.
    """
    user = getattr(context.get("request"), "user", None)
    if not user or not getattr(user, "is_staff", False):
        return ""
    if not chemin:
        return ""

    from django.utils import timezone

    from envergo.nitrates.models import DecisionTree
    from envergo.nitrates.permissions import can_preview_tree

    tree = None
    is_draft = False
    if draft_tree_id:
        try:
            tree = DecisionTree.objects.filter(pk=int(draft_tree_id)).first()
        except (TypeError, ValueError):
            tree = None
        if tree is None or not can_preview_tree(user, tree):
            return ""
        is_draft = tree.status == DecisionTree.STATUS_DRAFT
    elif tree_pk:
        # Arbre qui a reellement emis la regle (cascade PAN/PAR/ZAR).
        try:
            tree = DecisionTree.objects.filter(pk=int(tree_pk)).first()
        except (TypeError, ValueError):
            tree = None
        if tree is None:
            return ""
        is_draft = tree.status == DecisionTree.STATUS_DRAFT
    else:
        tree = DecisionTree.objects.filter(
            status=DecisionTree.STATUS_ACTIVE, scope=DecisionTree.SCOPE_NATIONAL
        ).first()
        if tree is None:
            return ""

    # `chemin` = liste d'ids du parcours (ex: ["n_zvn", "q_occupation_sol",
    # "n_zone_note_5", "r_truc"]). Le dernier est la feuille resolue.
    # On construit la liste des paths cumulatifs pour les params expand=,
    # ce qui depliera la cascade jusqu'a la feuille.
    parts = [str(p) for p in chemin if p]
    cumul: list[str] = []
    prefix = ""
    for p in parts:
        prefix = f"{prefix}/{p}" if prefix else p
        cumul.append(prefix)

    # Choix du mode :
    # - actif : toujours lecture (l'edition se fait via un draft)
    # - draft + le user detient deja un lock valide : edition (cas nominal,
    #   on continue le travail en cours sans creer un nouveau draft fantome)
    # - draft + verrouille par un autre OU sans lock : lecture (laisse l'user
    #   decider d'acquerir le lock depuis l'admin)
    mode = "lecture"
    if is_draft and tree.locked_by_id == user.pk and tree.locked_at is not None:
        if tree.locked_at >= timezone.now() - DecisionTree.LOCK_TIMEOUT:
            mode = "edition"

    from urllib.parse import urlencode

    qs = [("tree_id", str(tree.pk)), ("mode", mode)]
    for path in cumul:
        qs.append(("expand", path))
    # Fragment d'ancre : conforme au _noeud.html (id="node-{{ path|slugify }}").
    last_path = cumul[-1] if cumul else ""
    fragment = ""
    if last_path:
        from django.utils.text import slugify

        fragment = "#node-" + slugify(last_path)
    return f"/admin/nitrates/arbre-decision/?{urlencode(qs)}{fragment}"


def _lien_pc(code, groupe=()) -> str:
    """Lien vers la fiche d'une PC. `groupe` : les codes portes ensemble par
    la feuille (ou la periode). Le survol s'en sert pour montrer la PC
    reellement affichee, apres fusion et declinaison (#757)."""
    from django.urls import reverse
    from django.utils.html import format_html

    code = str(code).strip()
    if not code:
        return ""
    return format_html(
        '<a class="yaml-tree__pc-lien" href="{}" target="_blank" rel="noopener" '
        'data-pc-apercu="{}" data-pc-groupe="{}" '
        'title="Ouvrir la PC {} (nouvel onglet)">{}</a>',
        reverse("nitrates_admin_pc_par_identifiant", args=[code]),
        code,
        ",".join(groupe) or code,
        code,
        code,
    )


@register.filter
def liens_pc(valeur):
    """Codes de prescription d'une regle (chaine ou liste) en liens vers la
    fiche de chaque PC, apercu au survol (#716)."""
    from django.utils.safestring import mark_safe

    from envergo.nitrates.yaml_tree.parcours import normaliser_codes_prescription

    codes = normaliser_codes_prescription(valeur)
    return mark_safe(", ".join(_lien_pc(c, codes) for c in codes))


@register.filter
def lien_pc(code):
    from django.utils.safestring import mark_safe

    return mark_safe(_lien_pc(code))

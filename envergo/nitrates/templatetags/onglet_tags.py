"""Tags des onglets parlants (#701) : <meta> d'onglet + script onglet.js.

{% load onglet_tags %}
{% onglet_meta icone="📅" %}
{% onglet_meta onglet=tree|onglet_arbre %}
{% onglet_meta onglet=onglet favicon=False %}
"""

from django import template
from django.utils.html import format_html, format_html_join
from django.utils.safestring import mark_safe

from envergo.nitrates import onglet as _onglet
from envergo.nitrates.templatetags.nitrates_tags import static_v

register = template.Library()


@register.simple_tag
def onglet_meta(onglet=None, icone="", badge="", defilant=False, favicon=True):
    """<meta name="onglet-*"> lus par onglet.js, et le script lui-même.

    `favicon=False` : pas d'icône (le favicon officiel reste), seul le titre
    défilant éventuel est piloté."""
    onglet = dict(onglet or {})
    icone = icone or onglet.get("icone", "")
    badge = badge or onglet.get("badge", "")
    defilant = defilant or onglet.get("defilant", False)
    metas = []
    if favicon and icone:
        metas.append(("icone", icone))
        if badge:
            metas.append(("badge", badge))
    if defilant:
        metas.append(("defilant", "1"))
    html = format_html_join(
        "\n", '<meta name="onglet-{}" content="{}">', ((n, v) for n, v in metas)
    )
    script = format_html(
        '<script defer src="{}"></script>', static_v("nitrates/onglet.js")
    )
    return mark_safe(f"{html}\n{script}")


@register.filter
def onglet_arbre(tree):
    return _onglet.onglet_arbre(tree) if tree else {}


@register.filter
def onglet_prescription(pc):
    return _onglet.onglet_prescription(pc) if pc else {}


@register.simple_tag(takes_context=True)
def onglet_admin(context):
    """Onglet d'une page de l'admin Django : icône du modèle (liste, fiche),
    titre = l'objet ouvert (arbre, PC...) quand il y en a un."""
    opts = context.get("opts")
    original = context.get("original")
    og = _onglet.onglet_modele(opts, original)
    if not og.get("titre"):
        if original is not None:
            og["titre"] = str(original)
        elif opts is not None and context.get("cl") is not None:
            # Liste : « Prescriptions conditionnées » plutôt que « Sélectionnez
            # l'objet … à changer ».
            og["titre"] = str(opts.verbose_name_plural).capitalize()
    return og


@register.filter
def icone_modele(model):
    """Pastille d'un modèle de la liste admin (entrée de `app_list`)."""
    classe = model.get("model") if isinstance(model, dict) else None
    return _onglet.icone_modele(classe._meta) if classe else ""

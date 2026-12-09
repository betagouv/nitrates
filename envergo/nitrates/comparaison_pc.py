"""Comparaison de deux PC côte à côte (#714).

Sur la fiche d'une PC, on choisit une autre PC (en lecture seule) et on voit
les deux contenus riches alignés ligne à ligne, comme dans Meld : à gauche la
PC ouverte (avec les modifications en cours dans l'éditeur), à droite l'autre ;
retraits en rouge à gauche, ajouts en vert à droite, mots changés surlignés.

L'alignement reprend le moteur de l'historique des contenus
(`historique_diff.differences`), qui sait apparier une phrase reformulée.
Lecture seule : rien n'est écrit.
"""

import difflib
import re

from django.utils.html import format_html
from django.utils.safestring import mark_safe

from envergo.nitrates import historique_diff

_MOTS = re.compile(r"\s+|\w+|[^\w\s]", re.UNICODE)
# Lignes inchangees gardees autour d'un changement ; au-dela, repliees.
CONTEXTE = 2


def _texte(u) -> str:
    data = u["data"]
    if u["k"] == "item":
        return historique_diff._texte(data.get("texte"))
    if u["k"] == "volet":
        return historique_diff._texte(data.get("titre"))
    d = data.get("data") or {}
    if data.get("type") == "tableau":
        return " / ".join(
            " | ".join(historique_diff._texte(c) for c in ligne)
            for ligne in d.get("lignes") or []
        )
    return historique_diff._texte(d.get("texte"))


def _genre(u) -> str:
    """Classe CSS de la ligne : titre, sous-titre, paragraphe, puce, volet."""
    if u["k"] in ("item", "volet"):
        return u["k"]
    t = (u["data"] or {}).get("type") or ""
    return {
        "titre_principal": "titre",
        "titre_paragraphe": "sous-titre",
        "citation": "citation",
        "tableau": "tableau",
    }.get(t, "paragraphe")


def _cote(u, html):
    return {
        "html": html,
        "genre": _genre(u),
        "profondeur": u["d"],
        "niveau": u["n"],
    }


def _diff_mots(avant: str, apres: str):
    """(html gauche, html droite) : mots retires surlignes a gauche, ajoutes a
    droite."""
    a, b = _MOTS.findall(avant), _MOTS.findall(apres)
    gauche, droite = [], []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b).get_opcodes():
        if op == "equal":
            gauche.append(format_html("{}", "".join(a[i1:i2])))
            droite.append(format_html("{}", "".join(b[j1:j2])))
            continue
        if i2 > i1:
            gauche.append(format_html("<del>{}</del>", "".join(a[i1:i2])))
        if j2 > j1:
            droite.append(format_html("<ins>{}</ins>", "".join(b[j1:j2])))
    return mark_safe("".join(gauche)), mark_safe("".join(droite))


def _visible(u) -> bool:
    return u["k"] not in ("liste", "/liste", "/volet")


def lignes(blocs_gauche, blocs_droite) -> list[dict]:
    """Lignes alignees : {genre: egal|modif|retrait|ajout, gauche, droite,
    loin}. `gauche`/`droite` : None (case vide) ou {html, genre, profondeur,
    niveau}. `loin` : ligne inchangee eloignee des changements (repliee)."""
    ug, ud, brutes = historique_diff.differences(blocs_gauche, blocs_droite)
    sortie = []
    for lg in brutes:
        g = ug[lg["base"]] if lg["base"] is not None else None
        d = ud[lg["cible"]] if lg["cible"] is not None else None
        if not _visible(g or d):
            continue
        genre = lg["genre"]
        if genre == "modif":
            hg, hd = _diff_mots(_texte(g), _texte(d))
            gauche, droite = _cote(g, hg), _cote(d, hd)
        else:
            gauche = _cote(g, format_html("{}", _texte(g))) if g else None
            droite = _cote(d, format_html("{}", _texte(d))) if d else None
        sortie.append({"genre": genre, "gauche": gauche, "droite": droite})
    changes = [i for i, lg in enumerate(sortie) if lg["genre"] != "egal"]
    for i, lg in enumerate(sortie):
        lg["loin"] = lg["genre"] == "egal" and not any(
            abs(i - c) <= CONTEXTE for c in changes
        )
    return sortie


def grouper(lignes_: list[dict]) -> list[dict]:
    """Lignes inchangees eloignees regroupees en plis depliables."""
    groupes = []
    for lg in lignes_:
        if lg["loin"] and groupes and groupes[-1]["pli"]:
            groupes[-1]["lignes"].append(lg)
        else:
            groupes.append({"pli": lg["loin"], "lignes": [lg]})
    return groupes


def resume(lignes_: list[dict]) -> dict:
    compte = {"modif": 0, "retrait": 0, "ajout": 0}
    for lg in lignes_:
        if lg["genre"] in compte:
            compte[lg["genre"]] += 1
    compte["identiques"] = not any(compte.values())
    return compte

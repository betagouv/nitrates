"""Sources réglementaires structurées des PC (#700).

Une PC cite le ou les textes qui la fondent (arrêté, article, annexe). Jusqu'ici
la citation était rédigée en fin de contenu riche, sous un sous-titre
« Référence » suivi d'un paragraphe libre. Elle vit désormais dans le champ
`CodePrescription.sources_reglementaires`, une liste de :

    {"texte": "Arrêté préfectoral régional du 19/07/2024 (PAR 7 ...)",
     "articles": "art. 2-I 2° a",          # optionnel
     "lien": "https://www.legifrance...",  # optionnel, URL brute
     "lien_ref": "par_aura_arrete"}        # optionnel, LienReference (#467)

Compatibilité : les blocs historiques ne sont PAS modifiés par la migration
(d'autres branches lisent et écrivent encore ces blocs). Au rendu, quand une PC
porte des sources structurées, la paire legacy « Référence » + paragraphe est
masquée et remplacée par une section générée depuis le champ structuré ; sans
source structurée, les blocs sont rendus tels quels.
"""

import re

TITRES_LEGACY = {"reference", "references", "source", "sources"}

_ACCENTS = str.maketrans("éèêÉÈÊ", "eeeeee")


def _texte_plat(valeur) -> str:
    if isinstance(valeur, str):
        return valeur
    if isinstance(valeur, list):
        return "".join(
            s if isinstance(s, str) else (s or {}).get("texte", "") or ""
            for s in valeur
        )
    return ""


def _norm_titre(valeur) -> str:
    t = _texte_plat(valeur).strip().rstrip(":").strip().lower()
    return t.translate(_ACCENTS)


def _liste_blocs(blocs) -> list:
    if isinstance(blocs, dict):
        blocs = blocs.get("blocs") or []
    return list(blocs or [])


def trouver_reference_legacy(blocs):
    """Index (titre, paragraphe) de la section « Référence » rédigée à la main,
    ou None. Le paragraphe est le bloc qui suit immédiatement le sous-titre."""
    liste = _liste_blocs(blocs)
    for i, bloc in enumerate(liste):
        if not isinstance(bloc, dict) or bloc.get("type") != "titre_paragraphe":
            continue
        if _norm_titre((bloc.get("data") or {}).get("texte")) not in TITRES_LEGACY:
            continue
        if i + 1 < len(liste):
            suivant = liste[i + 1]
            if isinstance(suivant, dict) and suivant.get("type") == "paragraphe":
                return i, i + 1
    return None


def parser_citation(texte: str) -> list:
    """Découpe une citation libre en sources structurées.

    « A (B), art. 2-I ; arrêté X du 29/03/2023. » ->
        [{"texte": "A (B)", "articles": "art. 2-I"},
         {"texte": "arrêté X du 29/03/2023"}]
    """
    sources = []
    for morceau in re.split(r"\s*;\s*", (texte or "").strip()):
        morceau = morceau.strip().rstrip(".").strip()
        if not morceau:
            continue
        # Le texte cité se termine à la première parenthèse fermante suivie
        # d'une virgule (« ... (PAR 7 ARA), art. 2 »), sinon à la 1re virgule.
        m = re.match(r"^(.*?\)),\s*(.+)$", morceau) or re.match(
            r"^([^,]+),\s*(.+)$", morceau
        )
        if m:
            source = {"texte": m.group(1).strip(), "articles": m.group(2).strip()}
        else:
            source = {"texte": morceau}
        source["texte"] = source["texte"][:1].upper() + source["texte"][1:]
        sources.append(source)
    return sources


def extraire_sources_legacy(blocs) -> list:
    """Sources structurées déduites de la section « Référence » des blocs."""
    idx = trouver_reference_legacy(blocs)
    if idx is None:
        return []
    paragraphe = _liste_blocs(blocs)[idx[1]]
    return parser_citation(_texte_plat((paragraphe.get("data") or {}).get("texte")))


def normaliser_sources(sources) -> list:
    """Liste propre (clés connues, chaînes non vides) ; tolère None."""
    propres = []
    for s in sources or []:
        if not isinstance(s, dict):
            continue
        entree = {
            k: str(s.get(k) or "").strip()
            for k in ("texte", "articles", "lien", "lien_ref")
        }
        if not entree["texte"]:
            continue
        propres.append({k: v for k, v in entree.items() if v})
    return propres


def _segments(source) -> list:
    seg = {"texte": source["texte"]}
    if source.get("lien_ref"):
        seg["lien_ref"] = source["lien_ref"]
    elif source.get("lien"):
        seg["lien"] = source["lien"]
    segments = [seg]
    if source.get("articles"):
        segments.append({"texte": f", {source['articles']}"})
    return segments


def blocs_sources(sources) -> list:
    """Section générée : sous-titre + paragraphe (1 source) ou liste."""
    sources = normaliser_sources(sources)
    if not sources:
        return []
    titre = "Référence" if len(sources) == 1 else "Références"
    blocs = [{"type": "titre_paragraphe", "data": {"texte": titre}}]
    if len(sources) == 1:
        blocs.append({"type": "paragraphe", "data": {"texte": _segments(sources[0])}})
    else:
        blocs.append(
            {
                "type": "liste",
                "data": {
                    "style": "unordered",
                    "items": [{"texte": _segments(s), "enfants": []} for s in sources],
                },
            }
        )
    return blocs


def blocs_affiches(blocs, sources) -> list:
    """Blocs à rendre pour une PC : contenu riche + section des sources.

    Sans source structurée, renvoie les blocs tels quels (comportement
    historique). Avec, retire la section « Référence » rédigée à la main
    (doublon) et ajoute la section générée en fin de contenu.
    """
    liste = _liste_blocs(blocs)
    generes = blocs_sources(sources)
    if not generes:
        return liste
    idx = trouver_reference_legacy(liste)
    if idx is not None:
        liste = [b for i, b in enumerate(liste) if i not in idx]
    return liste + generes


def citation_texte(sources) -> str:
    """Rendu texte d'une liste de sources (admin, MCP)."""
    return " ; ".join(
        s["texte"] + (f", {s['articles']}" if s.get("articles") else "")
        for s in normaliser_sources(sources)
    )

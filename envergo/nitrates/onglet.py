"""Titres et icônes d'onglet parlants (#701).

Quand l'équipe garde dix onglets ouverts (arbres, PC, simulations), le titre
et le favicon doivent dire d'un coup d'œil ce que contient chaque onglet :
« 🌳 PAR AURA · … », « 📜 PC12_ZAR_GE · … », ou, sur un résultat, le cas
simulé qui défile en boucle (culture, fertilisant, territoire, réponses).

Ce module ne produit que des données ({icone, badge, titre, defilant}) ;
le rendu passe par le tag `{% onglet %}` et `static/nitrates/onglet.js`.
"""

from envergo.nitrates.constants import SCOPE_NATIONAL, SCOPE_REGION, SCOPE_ZAR
from envergo.nitrates.regions import REGIONS

# Sigles usuels des régions (en-têtes des PAR, échanges avec les DREAL).
SIGLES_REGIONS = {
    "11": "IDF",
    "24": "CVL",
    "27": "BFC",
    "28": "NOR",
    "32": "HDF",
    "44": "GE",
    "52": "PDL",
    "53": "BZH",
    "75": "NA",
    "76": "OCC",
    "84": "AURA",
    "93": "PACA",
    "94": "COR",
    "01": "GP",
    "02": "MQ",
    "03": "GF",
    "04": "RE",
    "06": "YT",
}

# Icône par section, reprise des pastilles de l'accueil de l'admin nitrates
# (app_index.html) et des badges du simulateur.
ICONES = {
    "simulateur": "🧮",
    "resultat": "🗓️",
    "questions": "❓",
    "prescription": "📜",
    "arbre": "🌳",
    "validation": "📋",
    "yaml": "📝",
    "kpi": "📊",
    "ouverture": "🗺️",
    "matrice": "📅",
    "aplsh": "🧪",
    "meteo": "🌦️",
    "contenu": "✍️",
    "historique": "🕰️",
    "retours": "💬",
    "aide": "📖",
    "admin": "🛠️",
}

# Icône de chaque modèle de l'admin (app_label.model_name) : pastille de la
# liste des modèles (/admin/nitrates/) et favicon de ses pages.
ICONES_MODELES = {
    "nitrates.decisiontree": ICONES["arbre"],
    "nitrates.decisiontreerevision": ICONES["arbre"],
    "nitrates.codeprescription": ICONES["prescription"],
    "nitrates.notereglementaire": "📑",
    "nitrates.contenurichdsfr": ICONES["contenu"],
    "nitrates.revisioncontenu": ICONES["historique"],
    "nitrates.retourutilisateur": ICONES["retours"],
    "nitrates.branchevalidation": ICONES["validation"],
    "nitrates.departementouverture": ICONES["ouverture"],
    "nitrates.referentielaplsh": ICONES["aplsh"],
    "nitrates.lienreference": "🔗",
    "nitrates.culture": "🌾",
    "nitrates.groupecultureui": "🌱",
    "nitrates.brancheculturale": "🌿",
    "nitrates.fertilisant": "🪣",
    "nitrates.evenementphenologique": "🌸",
    "nitrates.couleurzone": "🎨",
    "nitrates.rpgculture": ICONES["kpi"],
    "nitrates.mesureusage": ICONES["kpi"],
    "users.user": "👤",
}


def sigle_region(code: str) -> str:
    return SIGLES_REGIONS.get(code or "", code or "")


def territoire(scope: str, region_code: str = "") -> str:
    """« PAN », « PAR AURA », « ZAR GE »."""
    if scope == SCOPE_ZAR:
        return f"ZAR {sigle_region(region_code)}".strip()
    if scope == SCOPE_REGION:
        return f"PAR {sigle_region(region_code)}".strip()
    return "PAN"


def badge_territoire(scope: str, region_code: str = "") -> str:
    """Pastille du favicon : sigle de région, ou PAN."""
    if scope == SCOPE_NATIONAL or not region_code:
        return "PAN"
    return sigle_region(region_code)


def onglet_arbre(tree) -> dict:
    t = territoire(tree.scope, tree.region_code)
    nom = tree.name or ""
    # Le nom porte souvent déjà le territoire en toutes lettres (« ZAR
    # Auvergne-Rhône-Alpes – v2 ») : on l'abrège en sigle, sans doublon.
    region = REGIONS.get(tree.region_code or "")
    if region and region in nom:
        nom = nom.replace(region, sigle_region(tree.region_code))
    titre = nom if t.lower() in nom.lower() else f"{t} · {nom}"
    if getattr(tree, "status", "") and tree.status != "active":
        titre += f" ({tree.get_status_display().lower()})"
    return {
        "icone": ICONES["arbre"],
        "badge": badge_territoire(tree.scope, tree.region_code),
        "titre": titre,
    }


def onglet_prescription(pc) -> dict:
    titre = pc.identifiant.upper()
    libelle = pc.titre
    if libelle and libelle.upper() != titre:
        titre += f" · {libelle}"
    return {
        "icone": ICONES["prescription"],
        "badge": badge_territoire(pc.scope, pc.region_code),
        "titre": titre,
    }


def icone_modele(opts) -> str:
    cle = f"{opts.app_label}.{opts.model_name}" if opts else ""
    return ICONES_MODELES.get(cle, "")


def onglet_modele(opts, original=None) -> dict:
    """Admin Django : icône du modèle, titre = l'objet ouvert s'il y en a un."""
    cle = f"{opts.app_label}.{opts.model_name}" if opts else ""
    if original is not None:
        if cle == "nitrates.decisiontree":
            return onglet_arbre(original)
        if cle == "nitrates.codeprescription":
            return onglet_prescription(original)
    return {"icone": icone_modele(opts) or ICONES["admin"], "badge": "", "titre": ""}


def _libelle(referentiel: dict, cle: str) -> str:
    entree = (referentiel or {}).get(cle or "") or {}
    # str() : les libellés des types réglementaires sont des traductions
    # paresseuses (TextChoices), que join() refuse.
    return str(entree.get("libelle_public") or entree.get("libelle_court") or "")


def onglet_simulation(data, referentiels, catalog, qc_repondues, qc_en_attente):
    """Résumé du cas simulé, pour le titre défilant d'un résultat.

    Culture (et branche culturale quand elle précise la culture), fertilisant,
    territoire, puis les réponses aux questions complémentaires.
    """
    morceaux = []
    culture = _libelle(referentiels.get("sous_cultures"), data.get("sous_culture_form"))
    branche = data.get("sous_culture") or ""
    if culture:
        morceaux.append(culture)
    elif branche:
        morceaux.append(branche.replace("_", " "))
    fertilisant = _libelle(
        referentiels.get("sous_fertilisants"), data.get("sous_fertilisant")
    ) or _libelle(referentiels.get("types_fertilisants"), data.get("type_fertilisant"))
    if fertilisant:
        morceaux.append(fertilisant)

    region_code = (catalog or {}).get("region_code") or ""
    region = REGIONS.get(region_code, "")
    dept = (catalog or {}).get("department_code") or ""
    if region or dept:
        lieu = region or "Département"
        if dept:
            lieu += f" ({dept})"
        if (catalog or {}).get("en_zar"):
            lieu += " · ZAR"
        morceaux.append(lieu)

    for qc in qc_repondues or []:
        libelle = str(qc.get("libelle") or "").strip()
        if libelle and libelle.lower() not in ("true", "false"):
            morceaux.append(libelle)

    titre = " · ".join(morceaux) or "Simulation"
    return {
        "icone": ICONES["questions"] if qc_en_attente else ICONES["resultat"],
        "badge": sigle_region(region_code) if region_code else "",
        "titre": ("Questions · " + titre) if qc_en_attente else titre,
        "defilant": not qc_en_attente,
    }

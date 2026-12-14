"""Calendriers de la vue cascade (#727) : le gabarit du simulateur, en
version compacte, pour chaque feuille atteinte.

Meme choix de calendrier que le simulateur (_panneau_resultat.html) : une
calculatrice des couverts est calculee jour par jour (moteur de la matrice,
portage du calendrier dynamique) ; toute autre feuille passe par le
calendrier statique, y compris celles qui lisent un evenement phenologique
(brunissement des soies, derniere coupe de la luzerne), ou la periode posee
en dernier se peint par-dessus les autres.

Les dates lues par une feuille (semis ou fin du couvert, semis du colza,
brunissement des soies…) se reglent dans la vue. Chaque date prend, dans
l'ordre :
la valeur choisie dans la vue (une par libelle de date, pour toutes les
feuilles), sinon la valeur par defaut de la feuille (placeholder de l'input,
celle que montre le simulateur), sinon la date conventionnelle de
l'evenement phenologique, sinon une date d'exemple de la matrice. Une valeur
choisie hors des bornes min / max de l'input d'une feuille n'y est pas
appliquee (le simulateur la refuserait) : la feuille garde son defaut et le
dit.

Changer une date ne renvoie que les calendriers qui la lisent, chaque
calendrier distinct une fois (barres_datees) : quelques dizaines de dessins
pour des centaines de feuilles, recopies dans la page par la vue.
"""

from __future__ import annotations

import copy
import re
from collections import Counter

from envergo.nitrates.matrice import (
    _BORNE_RE,
    _CONDITION_RE,
    _DATE_RE,
    _normaliser_texte,
    compute_regime_par_jour,
    parse_borne,
    segments_depuis_regimes,
)
from envergo.nitrates.templatetags.nitrates_tags import (
    _DAYS_PER_MONTH,
    _MOIS_PAIRES,
    _day_of_year,
    _flags_bord,
    _jour_agricole_to_date,
    calendrier_epandage,
    regle_uniquement_plafonds,
)
from envergo.nitrates.yaml_tree import load_referentiels

PREFIXE_DATE = "d_"

_RANG_COULEUR = {"vert": 0, "gris": 1, "orange": 2, "rouge": 3}

_REGIME_LISIBLE = {
    "interdiction": "Interdit",
    "autorisation_sous_condition": "Autorisé sous conditions",
    "plafonnement": "Plafonné",
    "libre": "Autorisé",
    "non_applicable": "Non applicable",
}

_SLUG_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_SAISIE_RE = re.compile(r"^\s*(\d{1,2})\s*/\s*(\d{1,2})\s*$")


# ─── Dates ─────────────────────────────────────────────────────────────────


def date_saisie(texte) -> str | None:
    """« 1/9 » ou « 01/09 » -> « 01/09 », None si ce n'est pas un jour reel
    (pas de 29/02 : l'annee agricole du moteur compte 365 jours)."""
    m = _SAISIE_RE.match(texte or "")
    if not m:
        return None
    jour, mois = int(m.group(1)), int(m.group(2))
    if not 1 <= mois <= 12 or not 1 <= jour <= _DAYS_PER_MONTH[mois - 1]:
        return None
    return f"{jour:02d}/{mois:02d}"


def jour_agricole(jjmm: str | None) -> int | None:
    """« JJ/MM » -> index de l'annee agricole (0 = 1er juillet)."""
    valide = date_saisie(jjmm)
    if valide is None:
        return None
    jour, mois = valide.split("/")
    return _day_of_year(int(jour), int(mois))


def dans_bornes(description: dict, jjmm: str) -> bool:
    """Meme regle que le simulateur (calculatrice-calendrier.js, #126) : la
    date reste dans [min, max] en ordre d'annee agricole."""
    jour = jour_agricole(jjmm)
    if jour is None:
        return True
    bas = jour_agricole(description.get("min"))
    haut = jour_agricole(description.get("max"))
    return (bas is None or jour >= bas) and (haut is None or jour <= haut)


def evenements(resultat) -> list[str]:
    """Dates lues par les bornes et les conditions des periodes d'une feuille
    (slugs, sans decalage : « date_semis_couvert-15jours » ->
    « date_semis_couvert »)."""
    slugs: list[str] = []
    for periode in resultat.periodes or []:
        if not isinstance(periode, dict):
            continue
        termes = [periode.get("du"), periode.get("au")]
        condition = periode.get("condition")
        if isinstance(condition, str):
            for comparaison in condition.split("&&"):
                m = _CONDITION_RE.match(comparaison)
                if m:
                    termes += [m.group(1), m.group(3)]
        for terme in termes:
            if not isinstance(terme, str) or _DATE_RE.match(terme.strip()):
                continue
            m = _BORNE_RE.match(terme.strip())
            if m and m.group(1) not in slugs:
                slugs.append(m.group(1))
    return slugs


# Composant du calendrier dynamique du simulateur (calculatrice des couverts).
COMPOSANT_DYNAMIQUE = "calendrier_dynamique_couvert"


def est_dynamique(resultat) -> bool:
    """Le simulateur dessine cette feuille avec le calendrier dynamique."""
    return (
        resultat.type == "calculatrice"
        and getattr(resultat, "composant", None) == COMPOSANT_DYNAMIQUE
    )


def _court(libelle: str) -> str:
    """« Brunissement des soies (maïs) » -> « brunissement des soies »."""
    texte = libelle.split(" (")[0].strip()
    return texte[:1].lower() + texte[1:]


def descriptions_dates(resultat, branches: list[str]) -> list[dict]:
    """Pour chaque date lue par la feuille : slug, libelle, libelle court,
    valeur par defaut, bornes min / max de l'input."""
    from envergo.nitrates.views_admin_matrice import DATES_DEFAUT_COUVERT

    evenements_ref = load_referentiels().get("evenements_phenologiques") or {}
    declarees = {}
    for inp in resultat.inputs_requis or []:
        if isinstance(inp, dict) and inp.get("id"):
            declarees[inp["id"]] = inp
    descriptions = []
    for slug in evenements(resultat):
        decl = declarees.get(slug) or {}
        evenement = evenements_ref.get(slug) or {}
        libelle = (
            decl.get("label")
            or evenement.get("libelle_public")
            or slug.replace("_", " ").capitalize()
        )
        # Defaut : celui du simulateur (placeholder de l'input), sinon la date
        # conventionnelle de l'evenement, sinon une date d'exemple.
        source, defaut = "simulateur", date_saisie(decl.get("placeholder"))
        if defaut is None:
            source = "conventionnelle"
            defaut = date_saisie(evenement.get("date_calendrier"))
        if defaut is None:
            source = "exemple"
            defaut = next(
                (
                    DATES_DEFAUT_COUVERT[b][slug]
                    for b in branches
                    if slug in DATES_DEFAUT_COUVERT.get(b, {})
                ),
                None,
            )
        descriptions.append(
            {
                "slug": slug,
                "cle": _normaliser_texte(libelle),
                "libelle": libelle,
                "court": decl.get("label_court") or _court(libelle),
                "defaut": defaut,
                "source_defaut": source if defaut else "",
                "min": date_saisie(decl.get("min")),
                "max": date_saisie(decl.get("max")),
            }
        )
    return descriptions


def dates_choisies(get) -> dict[str, str]:
    """{slug: « JJ/MM »} des dates choisies dans la vue (parametres d_<slug>).
    Une saisie invalide est ignoree (cf. saisies_invalides)."""
    choisies = {}
    for cle, valeur in get.items():
        if not cle.startswith(PREFIXE_DATE):
            continue
        slug = cle.removeprefix(PREFIXE_DATE)
        date = date_saisie(valeur)
        if _SLUG_RE.match(slug) and date:
            choisies[slug] = date
    return choisies


def saisies_invalides(get) -> dict[str, str]:
    """{slug: saisie brute} des dates saisies qui ne sont pas des jours."""
    invalides = {}
    for cle, valeur in get.items():
        slug = cle.removeprefix(PREFIXE_DATE)
        if (
            cle.startswith(PREFIXE_DATE)
            and _SLUG_RE.match(slug)
            and (valeur or "").strip()
            and date_saisie(valeur) is None
        ):
            invalides[slug] = valeur
    return invalides


# ─── Calendriers ───────────────────────────────────────────────────────────


def _borne_date(jour: int, pct: float, **extra) -> dict:
    j, m = _jour_agricole_to_date(jour)
    return {"label": f"{j:02d}/{m:02d}", "pct": pct, **_flags_bord(pct, 0), **extra}


def _bornes_saisies(lues: list[dict]) -> list[dict]:
    """Les dates lues, en second rang : trait noir et libelle en italique
    (« semis 15/08 »), comme les dates saisies du simulateur."""
    bornes = []
    for date in lues:
        jour = jour_agricole(date["valeur"])
        if jour is None:
            continue
        borne = _borne_date(jour, jour / 365 * 100, row=1, is_phenologique=True)
        borne["label"] = f"{date['court']} {borne['label']}"
        bornes.append(borne)
    return bornes


def calendrier_statique(resultat, lues: list[dict], referentiel_pc) -> dict:
    """Calendrier statique du simulateur pour une feuille qui lit une date
    (evenement phenologique) : la date lue remplace l'evenement dans les
    bornes, le calendrier statique fait le reste (ordre de peinture, plafonds,
    bornes fusionnees)."""
    valeurs = {d["slug"]: d["valeur"] for d in lues if d["valeur"]}
    periodes = []
    for periode in resultat.periodes or []:
        if isinstance(periode, dict):
            periode = dict(periode)
            for cle in ("du", "au"):
                brute = periode.get(cle)
                if not isinstance(brute, str) or _DATE_RE.match(brute.strip()):
                    continue
                jour = parse_borne(brute.strip(), valeurs).jour
                if jour is not None:
                    j, m = _jour_agricole_to_date(jour)
                    periode[cle] = f"{j:02d}/{m:02d}"
        periodes.append(periode)
    copie = copy.copy(resultat)
    copie.periodes = periodes
    contexte = calendrier_epandage(copie, referentiel_pc)
    contexte["bornes"] = list(contexte.get("bornes") or []) + _bornes_saisies(lues)
    return contexte


def calendrier_dynamique(resultat, lues: list[dict], referentiel_pc) -> dict:
    """Contexte du gabarit calendrier du simulateur pour une calculatrice :
    regimes jour par jour (moteur de la matrice) avec les dates `lues`, et
    les dates elles-memes en second rang (« semis 15/08 »)."""
    valeurs = {d["slug"]: d["valeur"] for d in lues if d["valeur"]}
    regimes = compute_regime_par_jour(
        resultat.type,
        list(resultat.periodes or []),
        valeurs,
        tous_plafonds=regle_uniquement_plafonds(resultat, referentiel_pc),
    )
    segments, bornes = [], []
    precedent = None
    for seg in segments_depuis_regimes(regimes):
        debut = round(seg["start_pct"] * 365 / 100)
        fin = round((seg["start_pct"] + seg["width_pct"]) * 365 / 100) - 1
        j1, m1 = _jour_agricole_to_date(debut)
        j2, m2 = _jour_agricole_to_date(fin)
        segments.append(
            {
                **seg,
                "tooltip": (
                    f"{_REGIME_LISIBLE.get(seg['regime'], seg['regime'])}"
                    f" du {j1:02d}/{m1:02d} au {j2:02d}/{m2:02d}"
                ),
                **_flags_bord(seg["start_pct"], seg["width_pct"]),
            }
        )
        if precedent is not None:
            # Comme le simulateur : la date affichee a une frontiere est celle
            # de la zone la plus restrictive (fin d'une interdiction, debut
            # d'une autre).
            avant, fin_avant = precedent
            plus_dur = _RANG_COULEUR.get(avant["couleur"], 0) > _RANG_COULEUR.get(
                seg["couleur"], 0
            )
            bornes.append(
                _borne_date(fin_avant if plus_dur else debut, seg["start_pct"], row=0)
            )
        precedent = (seg, fin)
    bornes += _bornes_saisies(lues)
    return {
        "vide": False,
        "mois": _MOIS_PAIRES,
        "fond": "vert",
        "label": "",
        "segments": segments,
        "today_pct": 0,
        "bornes": bornes,
        "periodes_phenologiques": [],
        "regle_type": resultat.type,
        "legende": [],
    }


_SOURCES_DEFAUT = {
    "simulateur": "défaut du simulateur",
    "conventionnelle": "date conventionnelle du référentiel",
    "exemple": "date d'exemple",
}


def _note_date(date: dict) -> str:
    """Precision sous un calendrier : d'ou vient la date lue."""
    source = _SOURCES_DEFAUT.get(date["source_defaut"], "sans défaut")
    if date["statut"] == "defaut":
        return f"({source})"
    if date["statut"] == "hors_bornes":
        bornes = ", ".join(
            texte
            for texte in (
                f"au plus tôt le {date['min']}" if date["min"] else "",
                f"au plus tard le {date['max']}" if date["max"] else "",
            )
            if texte
        )
        return f"({date['choisie']} hors des bornes de la feuille, {bornes} : {source})"
    return ""


def _aide_date(nb_feuilles: int, defauts: list, nb_hors_bornes: int) -> str:
    """« 18 feuilles · défauts : 01/11 (9), 15/01 (8) · 9 feuilles gardent leur
    défaut : date hors de leurs bornes »."""
    morceaux = [f"{nb_feuilles} feuille{'s' if nb_feuilles > 1 else ''}"]
    if len(defauts) == 1:
        morceaux.append(f"défaut : {defauts[0][0]}")
    elif defauts:
        morceaux.append("défauts : " + ", ".join(f"{d} ({n})" for d, n in defauts))
    else:
        morceaux.append("sans défaut")
    if nb_hors_bornes == 1:
        morceaux.append("1 feuille garde son défaut : date hors de ses bornes")
    elif nb_hors_bornes:
        morceaux.append(
            f"{nb_hors_bornes} feuilles gardent leur défaut : date hors de leurs bornes"
        )
    return " · ".join(morceaux)


def _rang_date(groupe: dict) -> tuple:
    """Ordre du simulateur : semis, puis les autres, puis la fin du couvert."""
    slugs = " ".join(groupe["slugs"])
    rang = 0 if "semis" in slugs else 2 if "destruction" in slugs else 1
    return (rang, groupe["libelle"])


def calendriers(
    resultats, referentiel_pc, choisies: dict[str, str], seulement_datees=False
) -> list[dict]:
    """Pose le HTML du calendrier de chaque feuille (s["calendrier_html"]) et
    ses dates lues (s["dates_lues"]). Retourne le panneau des dates : une
    entree par libelle de date, pour toutes les feuilles qui la lisent.

    seulement_datees : ne dessine que les feuilles qui lisent une date (mise
    a jour apres un changement de date, les autres ne bougent pas)."""
    from django.template.loader import get_template

    # Gabarit compile une fois ; un calendrier deja dessine (meme feuille
    # atteinte par plusieurs chemins, memes dates) n'est pas redessine.
    gabarit = get_template("nitrates/fragments/_calendrier.html")
    dessins: dict[str, str] = {}

    def rendre(contexte: dict) -> str:
        cle = repr(contexte)
        if cle not in dessins:
            dessins[cle] = gabarit.render(contexte)
        return dessins[cle]

    # 1. Dates lues par chaque feuille, regroupees par libelle : une meme
    # date porte deux noms d'un arbre a l'autre (date_destruction_couvert,
    # date_destruction_prevue).
    groupes: dict[str, dict] = {}
    for res in resultats:
        for s in res.situations:
            resultat = s["resultat"]
            s["dynamique"] = est_dynamique(resultat)
            branches = []
            for p in s["profils"]:
                if p.branche and p.branche not in branches:
                    branches.append(p.branche)
            s["dates_lues"] = descriptions_dates(resultat, branches)
            for d in s["dates_lues"]:
                groupe = groupes.setdefault(
                    d["cle"],
                    {
                        "libelle": d["libelle"],
                        "slugs": [],
                        "defauts": Counter(),
                        "feuilles": set(),
                        "hors_bornes": set(),
                    },
                )
                if d["slug"] not in groupe["slugs"]:
                    groupe["slugs"].append(d["slug"])
                # Une feuille compte une fois, meme atteinte par plusieurs
                # chemins (renvois, plusieurs arbres).
                feuille = ((s["arbre_feuille"] or res.tree).pk, s["regle_id"])
                if d["defaut"] and feuille not in groupe["feuilles"]:
                    groupe["defauts"][d["defaut"]] += 1
                groupe["feuilles"].add(feuille)

    # 2. Valeur choisie de chaque groupe (sous l'un de ses noms).
    for groupe in groupes.values():
        groupe["slugs"].sort()
        groupe["valeur"] = next(
            (choisies[slug] for slug in groupe["slugs"] if slug in choisies), ""
        )

    # 3. Calendriers.
    for res in resultats:
        for s in res.situations:
            resultat = s["resultat"]
            if seulement_datees and not s["dates_lues"]:
                continue
            if not s["dynamique"] and not s["dates_lues"]:
                contexte = calendrier_epandage(resultat, referentiel_pc)
            else:
                for d in s["dates_lues"]:
                    groupe = groupes[d["cle"]]
                    d["choisie"] = groupe["valeur"]
                    d["valeur"], d["statut"] = d["defaut"], "defaut"
                    if d["choisie"]:
                        if dans_bornes(d, d["choisie"]):
                            d["valeur"], d["statut"] = d["choisie"], "choisie"
                        else:
                            d["statut"] = "hors_bornes"
                            groupe["hors_bornes"].add(
                                ((s["arbre_feuille"] or res.tree).pk, s["regle_id"])
                            )
                    d["note"] = _note_date(d)
                dessiner = (
                    calendrier_dynamique if s["dynamique"] else calendrier_statique
                )
                contexte = dessiner(resultat, s["dates_lues"], referentiel_pc)
            s["deux_rangs"] = any(b.get("row") for b in contexte.get("bornes") or [])
            s["calendrier_html"] = rendre(contexte)

    panneau = []
    for groupe in sorted(groupes.values(), key=_rang_date):
        defauts = groupe["defauts"].most_common()
        reference = groupe["valeur"] or (defauts[0][0] if defauts else "")
        panneau.append(
            {
                "nom": PREFIXE_DATE + groupe["slugs"][0],
                "id": "cascade-date-" + groupe["slugs"][0],
                "slugs": groupe["slugs"],
                "libelle": groupe["libelle"],
                "valeur": groupe["valeur"],
                "placeholder": defauts[0][0] if len(defauts) == 1 else "jj/mm",
                "defauts": [{"date": date, "nb": nb} for date, nb in defauts],
                "jour": jour_agricole(reference) or 0,
                # Position du curseur quand le champ est vide (defaut le plus
                # frequent), reprise cote navigateur.
                "jour_defaut": (jour_agricole(defauts[0][0]) or 0) if defauts else 0,
                "nb_feuilles": len(groupe["feuilles"]),
                "nb_hors_bornes": len(groupe["hors_bornes"]),
                "aide": _aide_date(
                    len(groupe["feuilles"]), defauts, len(groupe["hors_bornes"])
                ),
            }
        )
    return panneau


def barres_datees(resultats) -> list[dict]:
    """Calendriers des feuilles qui lisent une date, chacun une fois avec la
    liste des emplacements (s["id_barre"]) ou il s'affiche. La cle reprend
    tout ce que montre la barre : dessin, hauteur, dates lues et leurs notes."""
    blocs: dict[tuple, dict] = {}
    for res in resultats:
        for s in res.situations:
            if not s.get("dates_lues"):
                continue
            cle = (s["calendrier_html"], s["deux_rangs"], repr(s["dates_lues"]))
            bloc = blocs.setdefault(cle, {"s": s, "cibles": []})
            bloc["cibles"].append(s["id_barre"])
    return [{"s": b["s"], "cibles": " ".join(b["cibles"])} for b in blocs.values()]

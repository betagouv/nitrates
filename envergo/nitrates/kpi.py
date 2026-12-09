"""Tableau de bord KPI interne (#640) et stats d'avis publiques (#674).

Reprend le rapport hebdo (max-notes/stats/hebdo) sur une fenêtre glissante
(7, 30, 90 jours ou tout), à partir de MesureUsage (simulateur public, IP
hachée) et de RetourUtilisateur. Définitions :

- visite : même IP + même navigateur, coupée après 30 min sans activité ;
- simulation : couple (IP, point + culture + fertilisant) distinct ; les
  étapes de questions complémentaires et les rechargements n'en créent pas ;
- rafale : une IP qui lance au moins SEUIL_RAFALE simulations dans une
  journée balaie le simulateur (recette, démo) : sa semaine est sortie des
  chiffres et détaillée à part, comme l'équipe ;
- département fermé : point placé là où le simulateur n'est pas ouvert ;
- encart d'avis (#722) : armé quand une page de résultat pouvait l'ouvrir
  seule (visiteur pas sollicité depuis 6 h), affiché quand il s'est ouvert.
  Ces deux mesures, postées par le navigateur, restent hors des visites,
  simulations et parcours ci-dessus ; elles ne servent qu'au bloc encart.

Les notes ne sont jamais rapprochées d'une simulation (règle #645 : un avis
ne porte que la note, le commentaire, la région et l'e-mail éventuel).
"""

import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from urllib.parse import urlparse

from django.conf import settings
from django.db.models import Avg, Count
from django.db.models.functions import TruncMonth
from django.utils import timezone
from localflavor.fr.fr_department import DEPARTMENT_CHOICES

from envergo.nitrates.models_ouverture import DepartementOuverture
from envergo.nitrates.models_retour import RetourUtilisateur
from envergo.nitrates.models_usage import MesureUsage
from envergo.nitrates.regions import REGIONS

PERIODES = {
    "7": (7, "7 derniers jours"),
    "30": (30, "30 derniers jours"),
    "90": (90, "90 derniers jours"),
    "tout": (None, "Depuis le début"),
}
PERIODE_DEFAUT = "7"
SEUIL_RAFALE = 15
COUPURE_VISITE = timedelta(minutes=30)
TRANCHES_PAR_IP = ((1, 1, "1"), (2, 2, "2"), (3, 5, "3 à 5"), (6, 10, "6 à 10"))

MOIS = (
    "janvier",
    "février",
    "mars",
    "avril",
    "mai",
    "juin",
    "juillet",
    "août",
    "septembre",
    "octobre",
    "novembre",
    "décembre",
)
JOURS = ("lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim.")

E = MesureUsage.Evenement
AVIS = (E.AVIS_ARME, E.AVIS_AFFICHE)
CHAMPS = (
    "evenement",
    "quand",
    "visiteur",
    "navigateur",
    "commune",
    "departement",
    "region_code",
    "ouvert",
    "simulation",
    "qc_en_attente",
    "source",
    "equipe",
)


def libelle_region(code):
    return REGIONS.get(code or "", "") or "Région inconnue"


def noms_departements():
    """Nom des départements : base si renseigné, sinon localflavor."""
    noms = {code: lib.split(" - ", 1)[-1] for code, lib in DEPARTMENT_CHOICES}
    noms.update(DepartementOuverture.objects.exclude(nom="").values_list("code", "nom"))
    return noms


def date_ouverture():
    brute = getattr(settings, "NITRATES_STATS_DATE_DEBUT", "")
    return datetime.strptime(brute, "%Y-%m-%d").date() if brute else None


def _lundi(d):
    return d - timedelta(days=d.weekday())


def _local(dt):
    return timezone.localtime(dt)


def _jour(dt):
    return _local(dt).date()


# --- Fenêtre ---------------------------------------------------------------


@dataclass(frozen=True)
class Fenetre:
    debut: datetime
    fin: datetime
    precedente: tuple | None  # (debut, fin) de la fenetre d'avant, meme duree
    par_jour: bool


def fenetre(cle, maintenant=None):
    maintenant = maintenant or timezone.now()
    jours, _ = PERIODES[cle]
    if jours is None:
        premiere = MesureUsage.objects.order_by("quand").values_list("quand", flat=True)
        debut = premiere.first() or maintenant
        return Fenetre(debut, maintenant, None, False)
    debut = maintenant - timedelta(days=jours)
    return Fenetre(
        debut, maintenant, (debut - timedelta(days=jours), debut), jours <= 31
    )


# --- Filtrage : équipe et rafales ----------------------------------------


def _rafales(lignes):
    """{(visiteur, lundi): [jours]} des IP qui ont lancé au moins
    SEUIL_RAFALE simulations un même jour."""
    par_jour = defaultdict(set)
    for x in lignes:
        if x["evenement"] == E.RESULTAT:
            par_jour[(x["visiteur"], _jour(x["quand"]))].add(x["simulation"])
    semaines = defaultdict(list)
    for (visiteur, jour), sims in par_jour.items():
        if len(sims) >= SEUIL_RAFALE:
            semaines[(visiteur, _lundi(jour))].append(jour)
    return semaines


def _separer(lignes, avec_equipe):
    """Renvoie (gardées, sorties par catégorie, rafales)."""
    sorties = {"equipe": [], "rafale": []}
    if not avec_equipe:
        gardees = []
        for x in lignes:
            (sorties["equipe"] if x["equipe"] else gardees).append(x)
        lignes = gardees
    rafales = _rafales(lignes)
    gardees = []
    for x in lignes:
        cle = (x["visiteur"], _lundi(_jour(x["quand"])))
        (sorties["rafale"] if cle in rafales else gardees).append(x)
    return gardees, sorties, rafales


# --- Calculs sur un lot de mesures -------------------------------------


def _visites(lignes):
    """Découpe en visites (IP + navigateur, 30 min sans activité)."""
    par_nav = defaultdict(list)
    for x in lignes:
        par_nav[(x["visiteur"], x["navigateur"])].append(x)
    visites = []
    for evts in par_nav.values():
        evts.sort(key=lambda e: e["quand"])
        courante = None
        for e in evts:
            if courante is None or e["quand"] - courante[-1]["quand"] > COUPURE_VISITE:
                courante = []
                visites.append(courante)
            courante.append(e)
    return visites


def _sims(lignes, abouties=False):
    return {
        (x["visiteur"], x["simulation"])
        for x in lignes
        if x["evenement"] == E.RESULTAT
        and (not abouties or x["qc_en_attente"] is False)
    }


def _fermes_de(lignes):
    return [
        x for x in lignes if x["evenement"] == E.LOCALISATION and x["ouvert"] is False
    ]


def _chiffres(lignes):
    resultats = [x for x in lignes if x["evenement"] == E.RESULTAT]
    fermes = _fermes_de(lignes)
    sims = _sims(lignes)
    return {
        "visites": len(_visites(lignes)),
        "visiteurs": len({x["visiteur"] for x in lignes}),
        "sims": len(sims),
        "sims_abouties": len(_sims(lignes, abouties=True)),
        "ips_sim": len({v for v, _ in sims}),
        "communes": len({x["commune"] for x in resultats if x["commune"]}),
        "depts": len({x["departement"] for x in resultats if x["departement"]}),
        "ip_fermes": len({x["visiteur"] for x in fermes}),
        "loc_fermes": len(fermes),
    }


def _barre(libelle, valeur, maximum, total=None):
    return {
        "libelle": libelle,
        "valeur": valeur,
        "largeur": round(100 * valeur / maximum) if maximum else 0,
        "part": round(100 * valeur / total) if total else None,
    }


def _entonnoir(visites):
    def compte(test):
        return sum(1 for v in visites if any(test(e) for e in v))

    def localise(e):
        return e["evenement"] == E.LOCALISATION

    def ouvert(e):
        return (localise(e) and e["ouvert"]) or e["evenement"] == E.RESULTAT

    def simule(e):
        return e["evenement"] == E.RESULTAT

    total = len(visites)
    return [
        _barre(libelle, n, total, total)
        for libelle, n in (
            ("Visites", total),
            ("… qui ont localisé une parcelle", compte(localise)),
            ("… dans un département ouvert", compte(ouvert)),
            ("… qui ont lancé au moins une simulation", compte(simule)),
        )
    ]


def _source_de(visite):
    for e in visite:
        if e["evenement"] == E.VISITE:
            return e["source"] or "Accès direct ou favori"
    return "Lien direct vers un résultat"


def _sources(visites):
    compte = Counter()
    avec_sim = Counter()
    for v in visites:
        s = _source_de(v)
        compte[s] += 1
        if any(e["evenement"] == E.RESULTAT for e in v):
            avec_sim[s] += 1
    maximum = max(compte.values(), default=0)
    return [
        {**_barre(s, n, maximum), "avec_sim": avec_sim[s]}
        for s, n in compte.most_common()
    ]


def _nom_dept(noms, code):
    return f"{noms.get(code, code)} ({code})" if code else "Inconnu"


def _depts(lignes, noms, total_sims):
    sims = defaultdict(set)
    ips = defaultdict(set)
    communes = defaultdict(set)
    for x in lignes:
        if x["evenement"] != E.RESULTAT or not x["departement"]:
            continue
        d = x["departement"]
        sims[d].add((x["visiteur"], x["simulation"]))
        ips[d].add(x["visiteur"])
        if x["commune"]:
            communes[d].add(x["commune"])
    maximum = max((len(s) for s in sims.values()), default=0)
    lignes_d = [
        {
            **_barre(_nom_dept(noms, d), len(s), maximum, total_sims),
            "ips": len(ips[d]),
            "communes": len(communes[d]),
        }
        for d, s in sims.items()
    ]
    return sorted(lignes_d, key=lambda r: (-r["valeur"], r["libelle"]))


def _par_ip(lignes):
    par_visiteur = Counter(v for v, _ in _sims(lignes))
    tranches = []
    for bas, haut, libelle in (*TRANCHES_PAR_IP, (11, None, "11 et plus")):
        dans = [
            n for n in par_visiteur.values() if n >= bas and (haut is None or n <= haut)
        ]
        if dans:
            tranches.append(
                {"libelle": libelle, "valeur": len(dans), "sims": sum(dans)}
            )
    maximum = max((t["valeur"] for t in tranches), default=0)
    for t in tranches:
        t["largeur"] = round(100 * t["valeur"] / maximum) if maximum else 0
    return tranches


def _fermes(lignes, noms):
    par_dept = defaultdict(lambda: {"ips": set(), "clics": 0, "region": ""})
    par_region = defaultdict(set)
    for x in _fermes_de(lignes):
        d = par_dept[x["departement"]]
        d["ips"].add(x["visiteur"])
        d["clics"] += 1
        d["region"] = x["region_code"]
        par_region[x["region_code"]].add(x["visiteur"])
    maximum = max((len(d["ips"]) for d in par_dept.values()), default=0)
    depts = sorted(
        (
            {
                **_barre(_nom_dept(noms, code), len(d["ips"]), maximum),
                "clics": d["clics"],
                "region": libelle_region(d["region"]),
            }
            for code, d in par_dept.items()
        ),
        key=lambda r: (-r["valeur"], -r["clics"]),
    )
    maximum = max((len(v) for v in par_region.values()), default=0)
    regions = sorted(
        (_barre(libelle_region(c), len(v), maximum) for c, v in par_region.items()),
        key=lambda r: -r["valeur"],
    )
    return depts, regions


# --- Graphes en barres verticales (SVG calculé ici, pas de JS) -----------

LARGEUR = 640
HAUTEUR = 220
MARGE_G = 34
MARGE_B = 26
MARGE_H = 18


def _pas(maximum):
    for pas in (2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000):
        if maximum / pas <= 6:
            return pas
    return 10000


def barres(points, hauteur=HAUTEUR):
    """points : [{libelle, a, b (sorti des chiffres, optionnel), titre,
    en_cours}] -> géométrie du SVG."""
    if not points:
        return None
    maximum = max(1, *(p["a"] + p.get("b", 0) for p in points))
    pas = _pas(maximum)
    haut = -(-maximum // pas) * pas
    zone = hauteur - MARGE_H - MARGE_B

    def y(v):
        return round(MARGE_H + zone * (1 - v / haut), 1)

    slot = (LARGEUR - MARGE_G) / len(points)
    une_sur = max(1, round(len(points) / 14))
    sortie = []
    for i, p in enumerate(points):
        x = MARGE_G + i * slot + slot * 0.18
        w = slot * 0.64
        b = p.get("b", 0)
        sortie.append(
            {
                **p,
                "x": round(x, 1),
                "w": round(w, 1),
                "centre": round(x + w / 2, 1),
                "slot_x": round(MARGE_G + i * slot, 1),
                "slot_w": round(slot, 1),
                "ya": y(p["a"]),
                "ha": round(y(0) - y(p["a"]), 1),
                "yb": y(p["a"] + b),
                "hb": round(y(p["a"]) - y(p["a"] + b), 1),
                "y_val": round(y(p["a"] + b) - 6, 1),
                "etiquette": i % une_sur == 0,
            }
        )
    return {
        "largeur": LARGEUR,
        "hauteur": hauteur,
        "x0": MARGE_G,
        "y0": y(0),
        "y_etiquettes": hauteur - 8,
        "y_haut": MARGE_H,
        "hauteur_zone": zone,
        "valeurs": len(points) <= 16,
        "graduations": [{"v": v, "y": y(v)} for v in range(0, haut + 1, pas)],
        "barres": sortie,
    }


def _series(gardees, sorties, f):
    """Par jour (fenêtre <= 31 j), sinon par semaine."""
    if f.par_jour:

        def cle_de(dt):
            return _jour(dt)

    else:

        def cle_de(dt):
            return _lundi(_jour(dt))

    groupes = defaultdict(list)
    filtrees = defaultdict(set)
    for x in gardees:
        groupes[cle_de(x["quand"])].append(x)
    for lot in sorties.values():
        for x in lot:
            if x["evenement"] == E.RESULTAT:
                filtrees[cle_de(x["quand"])].add((x["visiteur"], x["simulation"]))
    fin = _jour(f.fin)
    pas = timedelta(days=1 if f.par_jour else 7)
    cle = cle_de(f.debut)
    lignes = []
    while cle <= fin:
        c = _chiffres(groupes.get(cle, []))
        if f.par_jour:
            libelle = f"{JOURS[cle.weekday()]} {cle.day}"
        else:
            libelle = f"{cle.day}/{cle.month:02d}"
        lignes.append(
            {
                "debut": cle,
                "libelle": libelle,
                **c,
                "filtrees": len(filtrees.get(cle, ())),
                "en_cours": cle + pas > fin + timedelta(days=1),
            }
        )
        cle += pas
    unite = "" if f.par_jour else "semaine du "
    graphe_sims = barres(
        [
            {
                "libelle": s["libelle"],
                "a": s["sims"],
                "b": s["filtrees"],
                "en_cours": s["en_cours"],
                "titre": f"{unite}{s['libelle']} : {s['sims']} simulations, "
                f"{s['ips_sim']} IP, {s['filtrees']} sorties des chiffres",
            }
            for s in lignes
        ]
    )
    graphe_visites = barres(
        [
            {
                "libelle": s["libelle"],
                "a": s["visites"],
                "en_cours": s["en_cours"],
                "titre": f"{unite}{s['libelle']} : {s['visites']} visites, "
                f"{s['visiteurs']} IP",
            }
            for s in lignes
        ]
    )
    return lignes, graphe_sims, graphe_visites


# --- Retours (notes, alertes d'ouverture, signalements) -------------------


def _avis(qs):
    return qs.filter(
        type=RetourUtilisateur.Type.FEEDBACK, note__isnull=False, note__lte=5
    )


def _stat_notes(notes):
    dist = [0] * 6
    for n in notes:
        dist[n] += 1
    return {
        "n": len(notes),
        "moy": round(float(statistics.mean(notes)), 1) if notes else None,
        "med": statistics.median(notes) if notes else None,
        "dist": dist,
    }


def _decimal(x):
    return f"{x:.1f}".replace(".", ",")


def _phrase_notes(stat, mediane=False, avec_nombre=True):
    """« 5 notes, moyenne 3,8 / 5 » : construit ici, pas dans le gabarit
    (djLint y casse les lignes et laisse une espace avant la virgule)."""
    n = stat["n"]
    texte = (
        f"{n} note{'s' if n > 1 else ''}"
        if avec_nombre
        else f"note{'s' if n > 1 else ''}"
    )
    if stat["moy"] is not None:
        texte += f", moyenne {_decimal(stat['moy'])} / 5"
        if mediane:
            texte += f" (médiane {_decimal(stat['med'])})"
    return texte


def _chemin(url):
    return (urlparse(str(url or "")).path or "")[:120]


def _avis_ligne(r):
    return {
        "quand": _local(r.cree_le),
        "note": r.note,
        "region": libelle_region(r.region_code) if r.region_code else "",
        "commentaire": r.commentaire,
        "email": bool(r.email),
    }


def _retours(f):
    ouverture = date_ouverture()
    tous = RetourUtilisateur.objects.all()
    if ouverture:
        tous = tous.filter(cree_le__date__gte=ouverture)
    fen = tous.filter(cree_le__gte=f.debut, cree_le__lte=f.fin)
    avis_fen = list(_avis(fen).order_by("-cree_le"))
    cumul = _stat_notes(list(_avis(tous).values_list("note", flat=True)))
    notes_avant = None
    if f.precedente:
        notes_avant = _avis(
            tous.filter(cree_le__gte=f.precedente[0], cree_le__lt=f.precedente[1])
        ).count()
    interet_tous = tous.filter(type=RetourUtilisateur.Type.INTERET_REGION)
    interet_regions = Counter(
        libelle_region(c) for c in interet_tous.values_list("region_code", flat=True)
    )
    interet_fen = interet_tous.filter(
        cree_le__gte=f.debut, cree_le__lte=f.fin
    ).order_by("-cree_le")
    bugs = fen.filter(type=RetourUtilisateur.Type.BUG).order_by("-cree_le")[:30]
    notes = _stat_notes([r.note for r in avis_fen])
    notes["phrase"] = _phrase_notes(notes)
    notes["phrase_tuile"] = _phrase_notes(notes, avec_nombre=False)
    cumul["phrase"] = _phrase_notes(cumul)
    cumul["phrase_mediane"] = _phrase_notes(cumul, mediane=True)
    return {
        "notes": notes,
        "notes_delta": (
            {"avant": notes_avant, "ecart": len(avis_fen) - notes_avant}
            if notes_avant is not None
            else None
        ),
        "notes_cumul": cumul,
        "graphe_notes": barres(
            [
                {"libelle": f"{i} / 5", "a": n, "titre": f"{i} / 5 : {n} note(s)"}
                for i, n in enumerate(cumul["dist"])
            ],
            hauteur=170,
        ),
        "liste_notes": [_avis_ligne(r) for r in avis_fen[:50]],
        "notes_basses": [
            _avis_ligne(r)
            for r in _avis(tous).filter(note__lte=3).order_by("-cree_le")[:30]
        ],
        "interet": [
            {"quand": _local(r.cree_le), "region": libelle_region(r.region_code)}
            for r in interet_fen
        ],
        "interet_regions": interet_regions.most_common(),
        "interet_cumul": sum(interet_regions.values()),
        "bugs": [
            {
                "quand": _local(r.cree_le),
                "page": _chemin((r.contexte or {}).get("url")),
                "commentaire": r.commentaire,
                "email": bool(r.email),
            }
            for r in bugs
        ],
    }


# --- Encart d'avis (#722) -------------------------------------------------


def _part(n, total):
    return round(100 * n / total) if total else None


def _pl(n, singulier, pluriel=None):
    return f"{n} {singulier if n <= 1 else (pluriel or singulier + 's')}"


def _taux(t):
    return f" ({t} %)" if t is not None else ""


def _phrase_encart(armees, vues, manuelles, avec_encart, nb_avis, t_aff, t_rep):
    """Construite ici, pas dans le gabarit (cf. _phrase_notes)."""
    perdues = armees - vues
    parti = "est parti" if perdues <= 1 else "sont partis"
    return (
        f"Ouvert seul dans {_pl(vues, 'visite')} sur {armees} où il pouvait "
        f"l'être{_taux(t_aff)} : {_pl(perdues, 'visiteur')} {parti} avant. "
        f"Ouvert à la main dans {_pl(manuelles, 'visite')}. "
        f"{_pl(nb_avis, 'avis', 'avis')} envoyé{'s' if nb_avis > 1 else ''} pour "
        f"{_pl(avec_encart, 'visite')} avec l'encart ouvert{_taux(t_rep)}."
    )


def _encart(gardees, avis, nb_avis):
    """Visites avec résultat -> encart armé -> encart affiché, et réponses.

    Les visites sont découpées sur les mesures serveur ET les mesures
    d'encart réunies : l'armement et l'affichage tombent dans la visite de
    la page de résultat qui les a produits."""
    visites = _visites(list(gardees) + list(avis))

    def a(v, evenement, source=None):
        return any(
            e["evenement"] == evenement and (source is None or e["source"] == source)
            for e in v
        )

    avec_resultat = sum(1 for v in visites if a(v, E.RESULTAT))
    armees = [v for v in visites if a(v, E.AVIS_ARME)]
    vues = sum(1 for v in armees if a(v, E.AVIS_AFFICHE, "auto"))
    manuelles = sum(1 for v in visites if a(v, E.AVIS_AFFICHE, "manuel"))
    avec_encart = sum(1 for v in visites if a(v, E.AVIS_AFFICHE))
    taux_affichage = _part(vues, len(armees))
    taux_reponse = _part(nb_avis, avec_encart)
    return {
        "phrase": _phrase_encart(
            len(armees),
            vues,
            manuelles,
            avec_encart,
            nb_avis,
            taux_affichage,
            taux_reponse,
        ),
        "donnees": bool(avis),
        "entonnoir": [
            _barre(libelle, n, avec_resultat, avec_resultat)
            for libelle, n in (
                ("Visites avec au moins un résultat", avec_resultat),
                ("… où l'encart pouvait s'ouvrir seul", len(armees)),
                ("… où il s'est ouvert", vues),
            )
        ],
        "armees": len(armees),
        "vues": vues,
        "perdues": len(armees) - vues,
        "taux_affichage": taux_affichage,
        "manuelles": manuelles,
        "avec_encart": avec_encart,
        "nb_avis": nb_avis,
        "taux_reponse": taux_reponse,
    }


# --- Assemblage ------------------------------------------------------------


def _delta(a, b):
    d = a - b
    return {
        "ecart": abs(d),
        "signe": "+" if d > 0 else "−" if d < 0 else "±",
        "sens": "up" if d > 0 else "down" if d < 0 else "",
        "avant": b,
    }


def _detail_rafales(rafales, lignes, noms):
    detail = []
    for (visiteur, lundi), jours in rafales.items():
        lot = [
            x
            for x in lignes
            if x["visiteur"] == visiteur and _lundi(_jour(x["quand"])) == lundi
        ]
        res = [x for x in lot if x["evenement"] == E.RESULTAT]
        depts = Counter(x["departement"] for x in res if x["departement"])
        detail.append(
            {
                "visiteur": visiteur[:10],
                "sims": len(_sims(lot)),
                "jours": sorted(jours),
                "communes": len({x["commune"] for x in res if x["commune"]}),
                "navigateurs": len({x["navigateur"] for x in lot}),
                "depts": [(_nom_dept(noms, d), n) for d, n in depts.most_common()],
            }
        )
    return sorted(detail, key=lambda r: -r["sims"])


def rapport(cle=PERIODE_DEFAUT, avec_equipe=False, maintenant=None):
    f = fenetre(cle, maintenant)
    depuis = f.precedente[0] if f.precedente else f.debut
    lignes = list(
        MesureUsage.objects.filter(quand__gte=depuis, quand__lte=f.fin).values(*CHAMPS)
    )
    # Mesures d'encart (#722) a part : elles ne font ni visite ni parcours.
    avis = [x for x in lignes if x["evenement"] in AVIS and x["quand"] >= f.debut]
    lignes = [x for x in lignes if x["evenement"] not in AVIS]
    dans = [x for x in lignes if x["quand"] >= f.debut]
    avant = [x for x in lignes if x["quand"] < f.debut]

    gardees, sorties, rafales = _separer(dans, avec_equipe)
    # memes exclusions (equipe, rafales) pour les mesures d'encart
    avis = [
        x
        for x in avis
        if (avec_equipe or not x["equipe"])
        and (x["visiteur"], _lundi(_jour(x["quand"]))) not in rafales
    ]
    k = _chiffres(gardees)
    deltas = {}
    if f.precedente:
        p = _chiffres(_separer(avant, avec_equipe)[0])
        deltas = {
            n: _delta(k[n], p[n])
            for n in ("visites", "visiteurs", "sims", "ips_sim", "ip_fermes")
        }

    noms = noms_departements()
    visites = _visites(gardees)
    fermes, fermes_regions = _fermes(gardees, noms)
    series, graphe_sims, graphe_visites = _series(gardees, sorties, f)
    categories = (
        ("equipe", "Équipe (compte staff ou IP déclarée)"),
        ("rafale", f"Rafales (au moins {SEUIL_RAFALE} simulations dans la journée)"),
    )
    retours = _retours(f)
    return {
        "fenetre": f,
        "kpi": k,
        "deltas": deltas,
        "sims_par_ip": round(k["sims"] / k["ips_sim"], 1) if k["ips_sim"] else None,
        "entonnoir": _entonnoir(visites),
        "sources": _sources(visites),
        "depts": _depts(gardees, noms, k["sims"]),
        "par_ip": _par_ip(gardees),
        "fermes": fermes,
        "fermes_regions": fermes_regions,
        "series": series,
        "par_jour": f.par_jour,
        "graphe_sims": graphe_sims,
        "graphe_visites": graphe_visites,
        "sorties": [
            {
                "categorie": libelle,
                "ips": len({x["visiteur"] for x in sorties[c]}),
                "sims": len(_sims(sorties[c])),
                "visites": len(_visites(sorties[c])),
            }
            for c, libelle in categories
            if sorties[c]
        ],
        "sims_brutes": len(_sims(dans)),
        "rafales": _detail_rafales(rafales, dans, noms),
        "seuil_rafale": SEUIL_RAFALE,
        "encart": _encart(gardees, avis, retours["notes"]["n"]),
        **retours,
    }


# --- Page stats publique (#674) -------------------------------------------


@dataclass(frozen=True)
class AvisMois:
    debut: date
    libelle: str
    nb: int
    moyenne: float


def avis_publics(date_debut=None):
    """Cumul et moyenne des avis, puis détail par mois (le plus récent
    d'abord). `date_debut` écarte les avis de test d'avant l'ouverture."""
    qs = _avis(RetourUtilisateur.objects.all())
    if date_debut is not None:
        qs = qs.filter(cree_le__date__gte=date_debut)
    agg = qs.aggregate(nb=Count("id"), moyenne=Avg("note"))
    mois = [
        AvisMois(
            debut=ligne["mois"],
            libelle=f"{MOIS[ligne['mois'].month - 1]} {ligne['mois'].year}",
            nb=ligne["nb"],
            moyenne=round(ligne["moyenne"], 1),
        )
        for ligne in qs.annotate(mois=TruncMonth("cree_le"))
        .values("mois")
        .annotate(nb=Count("id"), moyenne=Avg("note"))
        .order_by("-mois")
    ]
    return {
        "nb": agg["nb"],
        "moyenne": round(agg["moyenne"], 1) if agg["moyenne"] is not None else None,
        "mois": mois,
    }

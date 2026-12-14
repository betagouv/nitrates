"""Vue admin cascade (#727) : choisir une culture, une branche culturale, un
fertilisant... dans n'importe quel ordre, et voir au fur et a mesure toutes
les feuilles de tous les arbres qui correspondent. Moteur dans
yaml_admin/vue_cascade.py. Lecture seule.

Par defaut, les arbres actifs. Des brouillons s'ajoutent a la main pour
comparer une version en cours avec l'actif de la meme zone.
"""

from urllib.parse import urlencode

from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.utils.timezone import localtime
from django.views.decorators.http import require_GET

from envergo.nitrates.connexion import staff_member_required
from envergo.nitrates.models import DecisionTree
from envergo.nitrates.models_referentiels import (
    BrancheCulturale,
    CategorieFertilisant,
    Culture,
    Fertilisant,
    GroupeCultureUI,
    TypeFertilisant,
)
from envergo.nitrates.templatetags.nitrates_tags import libelle_region
from envergo.nitrates.yaml_admin.vue_cascade import (
    FILTRES,
    FILTRES_CULTURE,
    FILTRES_FERTILISANT,
    analyser,
    construire_profils,
    profils_compatibles,
    valeurs_possibles,
)
from envergo.nitrates.yaml_tree import load_referentiels

_VUES = ("arbre", "calendrier")

_RANG_COULEUR = {"vert": 0, "gris": 1, "orange": 2, "rouge": 3}

_REGIME_LISIBLE = {
    "interdiction": "Interdit",
    "autorisation_sous_condition": "Autorisé sous conditions",
    "plafonnement": "Plafonné",
    "libre": "Autorisé",
    "non_applicable": "Non applicable",
}


def _depend_des_dates(resultat) -> bool:
    """Feuille dont les bornes lisent une date saisie (calculatrice des
    couverts) : le calendrier statique ne sait pas la dessiner."""
    return resultat.type == "calculatrice" or any(
        str(p.get(cle, "")).startswith("date_")
        or "date_" in str(p.get("condition", ""))
        for p in (resultat.periodes or [])
        if isinstance(p, dict)
        for cle in ("du", "au")
    )


def _calendrier_dynamique(resultat, branches, referentiel_pc) -> dict:
    """Contexte du gabarit calendrier du simulateur pour une feuille a dates
    saisies : regimes jour par jour (moteur de la matrice) avec ses dates
    d'exemple pour la branche de couvert."""
    from envergo.nitrates.matrice import (
        compute_regime_par_jour,
        segments_depuis_regimes,
    )
    from envergo.nitrates.templatetags.nitrates_tags import (
        _MOIS_PAIRES,
        _flags_bord,
        _jour_agricole_to_date,
        regle_uniquement_plafonds,
    )
    from envergo.nitrates.views_admin_matrice import DATES_DEFAUT_COUVERT

    dates = next(
        (DATES_DEFAUT_COUVERT[b] for b in branches if b in DATES_DEFAUT_COUVERT), {}
    )
    regimes = compute_regime_par_jour(
        resultat.type,
        list(resultat.periodes or []),
        dates,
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
            # Comme le simulateur : la date affichee a une frontiere est
            # celle de la zone la plus restrictive (fin d'une interdiction,
            # debut d'une autre).
            avant, fin_avant = precedent
            if _RANG_COULEUR.get(avant["couleur"], 0) > _RANG_COULEUR.get(
                seg["couleur"], 0
            ):
                jour, mois = _jour_agricole_to_date(fin_avant)
            else:
                jour, mois = j1, m1
            bornes.append(
                {
                    "label": f"{jour:02d}/{mois:02d}",
                    "pct": seg["start_pct"],
                    "row": 0,
                    **_flags_bord(seg["start_pct"], 0),
                }
            )
        precedent = (seg, fin)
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
        "dates_exemple": dates,
    }


def _calendriers(resultats, referentiel_pc) -> None:
    """HTML du calendrier de chaque feuille (vue calendrier seulement) : le
    gabarit du simulateur, statique ou jour par jour selon la feuille."""
    from django.template.loader import render_to_string

    from envergo.nitrates.templatetags.nitrates_tags import calendrier_epandage

    for res in resultats:
        for s in res.situations:
            resultat = s["resultat"]
            if _depend_des_dates(resultat):
                branches = []
                for p in s["profils"]:
                    if p.branche and p.branche not in branches:
                        branches.append(p.branche)
                contexte = _calendrier_dynamique(resultat, branches, referentiel_pc)
                s["dates_exemple"] = contexte["dates_exemple"]
            else:
                contexte = calendrier_epandage(resultat, referentiel_pc)
            s["calendrier_html"] = render_to_string(
                "nitrates/fragments/_calendrier.html", contexte
            )


_RANG_SCOPE = {
    DecisionTree.SCOPE_NATIONAL: 0,
    DecisionTree.SCOPE_REGION: 1,
    DecisionTree.SCOPE_ZAR: 2,
}
_MAX_BROUILLONS = 12


def _options():
    """Options de chaque select, dans l'ordre du formulaire du simulateur :
    [(valeur, libelle)] par filtre."""
    return {
        # Libelle de groupe sans sa parenthese explicative (trop long pour
        # un select).
        "groupe": [
            (g.identifiant, g.libelle_public.split(" (")[0])
            for g in GroupeCultureUI.objects.all()
        ],
        "branche": [
            (b.identifiant, b.libelle_court or b.identifiant)
            for b in BrancheCulturale.objects.all()
        ],
        "culture": [(c.identifiant, c.libelle_public) for c in Culture.objects.all()],
        "categorie": [(c.value, c.label) for c in CategorieFertilisant],
        # type_I = regroupement Ia/Ib propre aux arbres, aucun fertilisant ne
        # le porte.
        "type": [(t.value, t.label) for t in TypeFertilisant if t.value != "type_I"],
        "fertilisant": [
            (f.identifiant, f.libelle_public) for f in Fertilisant.objects.all()
        ],
    }


_LIBELLES_FILTRES = {
    "groupe": "Groupe de cultures",
    "branche": "Branche culturale",
    "culture": "Culture",
    "categorie": "Catégorie de fertilisant",
    "type": "Type de fertilisant",
    "fertilisant": "Fertilisant",
}


def _cle_zone(tree):
    return (_RANG_SCOPE.get(tree.scope, 9), tree.region_code or "")


def _libelle_zone(tree) -> str:
    if tree.scope == DecisionTree.SCOPE_NATIONAL:
        return "National"
    region = libelle_region(tree.region_code) if tree.region_code else ""
    if tree.scope == DecisionTree.SCOPE_ZAR:
        return f"ZAR {region}".strip()
    return f"PAR {region}".strip()


def _resume_hors(hors, compatibles) -> list[str]:
    """« Colza (12 fertilisants sur 35) » pour chaque culture dont au moins
    une combinaison ne trouve pas de feuille dans l'arbre."""
    total, sans = {}, {}
    for p in compatibles:
        cle = p.culture or p.groupe
        total.setdefault(cle, [p.libelle_culture, 0])[1] += 1
    for p in hors:
        cle = p.culture or p.groupe
        sans[cle] = sans.get(cle, 0) + 1
    lignes = []
    for cle, (libelle, nb) in total.items():
        n = sans.get(cle, 0)
        if not n:
            continue
        if n == nb:
            lignes.append(f"{libelle} (tous les fertilisants)")
        else:
            lignes.append(f"{libelle} ({n} fertilisant{'s' if n > 1 else ''} sur {nb})")
    return lignes


@staff_member_required
@require_GET
def cascade_index(request):
    profils = construire_profils()
    options = _options()

    # Selection : une valeur inconnue (lien perime, URL forgee) est ignoree.
    selection = {}
    for cle in FILTRES:
        valeur = (request.GET.get(cle) or "").strip()
        connues = {v for v, _ in options[cle]}
        selection[cle] = valeur if valeur in connues else ""

    vue = request.GET.get("vue")
    if vue not in _VUES:
        vue = "arbre"

    actifs = sorted(
        DecisionTree.objects.filter(status=DecisionTree.STATUS_ACTIVE),
        key=lambda t: (*_cle_zone(t), t.pk),
    )
    brouillons_dispo = sorted(
        DecisionTree.objects.filter(status=DecisionTree.STATUS_DRAFT).select_related(
            "created_by"
        ),
        key=lambda t: (*_cle_zone(t), -t.pk),
    )

    # Territoire : tous les arbres, ou le PAN et ceux d'une region.
    regions = sorted(
        {t.region_code for t in actifs + brouillons_dispo if t.region_code}
    )
    territoire = request.GET.get("territoire") or ""
    if territoire not in {"", "national", *regions}:
        territoire = ""

    def dans_territoire(tree):
        if not territoire or tree.scope == DecisionTree.SCOPE_NATIONAL:
            return True
        return territoire != "national" and tree.region_code == territoire

    ids_brouillons = []
    for brut in request.GET.getlist("brouillon")[:_MAX_BROUILLONS]:
        if brut.isdigit() and int(brut) not in ids_brouillons:
            ids_brouillons.append(int(brut))
    brouillons = [t for t in brouillons_dispo if t.pk in ids_brouillons]

    # Un brouillon se range juste apres l'actif de sa zone, pour comparer.
    arbres = sorted(
        [t for t in actifs if dans_territoire(t)] + brouillons,
        key=lambda t: (*_cle_zone(t), t.status != DecisionTree.STATUS_ACTIVE, t.pk),
    )

    compatibles = profils_compatibles(profils, selection)
    possibles = valeurs_possibles(profils, selection)
    resultats = analyser(arbres, compatibles, actifs=actifs) if compatibles else []

    selects = []
    for cle in FILTRES:
        choix = []
        for valeur, libelle in options[cle]:
            choix.append(
                {
                    "valeur": valeur,
                    "libelle": libelle,
                    "possible": valeur in possibles[cle] or valeur == selection[cle],
                }
            )
        # Valeur deduite des autres filtres (une seule possible) : affichee
        # en indice dans l'option vide, sans devenir un filtre.
        deduite = ""
        restantes = [c for c in choix if c["possible"]]
        if not selection[cle] and len(restantes) == 1:
            deduite = restantes[0]["libelle"]
        selects.append(
            {
                "cle": cle,
                "libelle": _LIBELLES_FILTRES[cle],
                "valeur": selection[cle],
                "choix": choix,
                "deduite": deduite,
            }
        )

    for res in resultats:
        res.zone = _libelle_zone(res.tree)
        res.est_brouillon = res.tree.status == DecisionTree.STATUS_DRAFT
        res.feuilles_propres = len(
            {s["regle_id"] for s in res.situations if s["arbre_feuille"] is None}
        )
        res.feuilles_renvoi = len(
            {
                (s["arbre_feuille"].pk, s["regle_id"])
                for s in res.situations
                if s["arbre_feuille"] is not None
            }
        )
        res.hors = _resume_hors(res.profils_hors_arbre, compatibles)

    referentiel_pc = load_referentiels().get("codes_prescription", {})
    if vue == "calendrier":
        _calendriers(resultats, referentiel_pc)

    nb_cultures = len({p.culture or p.groupe for p in compatibles})
    nb_fertilisants = len({p.fertilisant for p in compatibles})
    par_cle = {s["cle"]: s for s in selects}
    contexte = {
        "blocs_selects": [
            ("Culture", [par_cle[c] for c in FILTRES_CULTURE]),
            ("Fertilisant", [par_cle[c] for c in FILTRES_FERTILISANT]),
        ],
        "selection": selection,
        "a_filtre": any(selection.values()),
        "vue": vue,
        "resultats": resultats,
        "nb_combinaisons": len(compatibles),
        "nb_cultures": nb_cultures,
        "nb_fertilisants": nb_fertilisants,
        "nb_feuilles": sum(r.feuilles_propres for r in resultats),
        "nb_arbres_touches": sum(1 for r in resultats if r.situations),
        "territoire": territoire,
        "regions": [(code, libelle_region(code)) for code in regions],
        "brouillons_dispo": [
            {
                "tree": t,
                "zone": _libelle_zone(t),
                "coche": t.pk in ids_brouillons,
                "details": ", ".join(
                    x
                    for x in (
                        _libelle_zone(t),
                        f"#{t.pk}",
                        t.created_by.email if t.created_by else "",
                        "modifié le "
                        + localtime(t.updated_at).strftime("%d/%m/%Y %H:%M"),
                    )
                    if x
                ),
            }
            for t in brouillons_dispo
        ],
        "nb_brouillons": len(brouillons),
        "referentiel_pc": referentiel_pc,
    }
    if not request.headers.get("HX-Request"):
        return render(request, "nitrates_admin/cascade/index.html", contexte)
    reponse = render(request, "nitrates_admin/cascade/_page.html", contexte)
    # URL partageable sans les filtres vides que le formulaire envoie tous.
    params = [(k, v) for k, v in request.GET.items() if k != "brouillon" and v]
    params += [("brouillon", str(pk)) for pk in ids_brouillons]
    if vue == "arbre":
        params = [(k, v) for k, v in params if k != "vue"]
    reponse["HX-Push-Url"] = request.path + ("?" + urlencode(params) if params else "")
    return reponse


@staff_member_required
@require_GET
def cascade_apercu(request):
    """Lien « simulateur » d'une feuille : l'URL d'apercu se calcule a la
    demande (verification du point, ~0,1 s par feuille), pas au rendu de la
    page qui en liste des centaines."""
    from envergo.nitrates.templatetags.yaml_admin_extras import preview_url_regle

    tree = get_object_or_404(DecisionTree, pk=request.GET.get("tree_id") or 0)
    chemin = request.GET.get("chemin") or ""
    valeur = request.GET.get("valeur")
    # Une valeur booleenne transite en texte : on retrouve la vraie.
    valeur = {"True": True, "False": False}.get(valeur, valeur)
    url = preview_url_regle(tree.contenu, chemin, valeur, tree.pk, tree.status)
    return HttpResponseRedirect(url or "/simulateur/")

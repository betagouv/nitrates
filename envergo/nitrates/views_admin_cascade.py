"""Vue admin cascade (#727) : choisir une culture, une branche culturale, un
fertilisant... dans n'importe quel ordre, et voir au fur et a mesure toutes
les feuilles de tous les arbres qui correspondent. Moteur dans
yaml_admin/vue_cascade.py. Lecture seule.

Par defaut, les arbres actifs. Des brouillons s'ajoutent a la main pour
comparer une version en cours avec l'actif de la meme zone.

La page ne se recharge jamais en entier (htmx) : un filtre renvoie les
resultats et les zones du formulaire qui en dependent (maj=resultats), une
date renvoie seulement les calendriers qui la lisent (maj=dates). Le
formulaire, et le champ en cours de saisie, restent en place.
"""

import hashlib
import re
from urllib.parse import urlencode

from django.http import HttpResponse, HttpResponseRedirect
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
from envergo.nitrates.yaml_admin.cascade_calendriers import (
    PREFIXE_DATE,
    barres_datees,
    calendriers,
    date_saisie,
    dates_choisies,
    evenements,
    saisies_invalides,
)
from envergo.nitrates.yaml_admin.vue_cascade import (
    FILTRES,
    FILTRES_CULTURE,
    FILTRES_FERTILISANT,
    Rencontres,
    analyser,
    cle_reponse,
    construire_profils,
    profils_compatibles,
    valeurs_possibles,
)
from envergo.nitrates.yaml_tree import load_referentiels

_VUES = ("arbre", "calendrier")

# Mises a jour partielles demandees par la page (parametre maj, htmx).
_MAJ = ("resultats", "dates")

# Nom d'un input date d'une feuille (cf. cascade_apercu).
_SLUG_DATE = re.compile(r"^[a-z][a-z0-9_]{0,80}$")

# Parametres GET des filtres avances, prefixes comme dans la matrice pour
# qu'un champ d'arbre n'entre pas en collision avec ceux du formulaire.
PREFIXE_QC = "qc_"
PREFIXE_SIG = "sig_"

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


def _volet_avance(rencontres: Rencontres, get) -> tuple[dict, dict, list, list]:
    """Questions complementaires et zonages croises par les feuilles trouvees
    (premiere passe, sans reponse), et les reponses du formulaire qui s'y
    rapportent. Retourne (reponses {cle_question: cle_reponse}, zonages
    {champ: valeur}, questions, zonages a afficher)."""
    reponses, forces = {}, {}
    questions = []
    for entree in rencontres.questions.values():
        champs = sorted(entree["champs"])
        # La reponse arrive sous le nom de l'un des champs de la question.
        brute = next(
            (
                get.get(PREFIXE_QC + c)
                for c in champs
                if (get.get(PREFIXE_QC + c) or "").strip()
            ),
            "",
        )
        choisi = next(
            (c for c in entree["choix"] if cle_reponse(c) == cle_reponse(brute)),
            "",
        )
        if choisi:
            reponses[entree["cle"]] = cle_reponse(choisi)
        questions.append(
            {
                "cle": entree["cle"],
                "nom": PREFIXE_QC + champs[0],
                "id": "cascade-qc-" + champs[0],
                "libelle": entree["texte"],
                "choix": entree["choix"],
                "choisi": choisi,
                "arbres": ", ".join(entree["arbres"]),
                "champs": ", ".join(champs),
            }
        )
    zonages = []
    for entree in rencontres.zonages.values():
        champ = entree["champ"]
        booleen = all(isinstance(v, bool) for v in entree["valeurs"])
        if booleen:
            # « Non » existe meme sans branche : hors de la zone, la cascade
            # passe a l'arbre inferieur.
            options = [(True, "1", "Oui, dans la zone"), (False, "0", "Non, hors zone")]
        else:
            options = [
                (v, str(v), entree["libelles"].get(repr(v)) or str(v))
                for v in entree["valeurs"]
            ]
        brute = (get.get(PREFIXE_SIG + champ) or "").strip()
        choisi = next((o for o in options if o[1] == brute), None)
        if choisi is not None:
            forces[champ] = choisi[0]
        zonages.append(
            {
                "champ": champ,
                "nom": PREFIXE_SIG + champ,
                "id": "cascade-sig-" + champ,
                "libelle": champ.replace("_", " ").capitalize(),
                "options": [{"valeur": o[1], "libelle": o[2]} for o in options],
                "choisi": choisi[1] if choisi else "",
                "arbres": ", ".join(entree["arbres"]),
            }
        )
    return reponses, forces, questions, zonages


def _empreinte(params_etat: list, resultats) -> str:
    """Signature de l'etat affiche (filtres, vue, arbres, reponses, feuilles
    et versions des arbres). Une mise a jour des calendriers porte la
    signature de son etat : la page ne l'applique qu'a des resultats du meme
    etat, sinon elle les recharge."""
    signature = hashlib.blake2s(repr(params_etat).encode(), digest_size=8)
    for res in resultats:
        signature.update(f"|{res.tree.pk}@{res.tree.updated_at}".encode())
        for s in res.situations:
            feuille = s["arbre_feuille"]
            version = f"{feuille.pk}@{feuille.updated_at}" if feuille else ""
            signature.update(f";{s['regle_id']}>{version}".encode())
    return signature.hexdigest()


@staff_member_required
@require_GET
def cascade_index(request):
    htmx = bool(request.headers.get("HX-Request"))
    # Sans maj (premier affichage, Tout effacer, retour arriere de
    # l'historique) : la page entiere.
    maj = request.GET.get("maj") if htmx else None
    if maj not in _MAJ:
        maj = None
    contexte, params = _etat(request, maj)
    if not htmx:
        return render(request, "nitrates_admin/cascade/index.html", contexte)
    # URL partageable reconstruite depuis l'etat retenu : sans les filtres
    # vides que le formulaire envoie tous, ni les reponses devenues sans
    # objet, ni le parametre maj.
    url = request.path + ("?" + urlencode(params) if params else "")
    if maj == "dates":
        if contexte["vue"] != "calendrier":
            return HttpResponse(status=204)
        reponse = render(request, "nitrates_admin/cascade/_maj_dates.html", contexte)
        # Une date reglee au curseur ne remplit pas l'historique.
        reponse["HX-Replace-Url"] = url
        return reponse
    gabarit = "_maj_resultats.html" if maj == "resultats" else "_page.html"
    reponse = render(request, "nitrates_admin/cascade/" + gabarit, contexte)
    reponse["HX-Push-Url"] = url
    return reponse


def _etat(request, maj) -> tuple[dict, list]:
    """Contexte de la page pour les parametres GET, et parametres de son URL
    partageable."""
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

    # Premiere passe, sans reponse : toutes les feuilles de la selection, et
    # les questions complementaires et zonages qu'elles croisent (volet
    # « Avance »). Seconde passe avec les reponses choisies dans ce volet.
    rencontres = Rencontres()
    resultats = (
        analyser(arbres, compatibles, actifs=actifs, rencontres=rencontres)
        if compatibles
        else []
    )
    reponses, forces, questions, zonages = _volet_avance(rencontres, request.GET)
    if reponses or forces:
        apres = Rencontres()
        resultats = analyser(
            arbres,
            compatibles,
            actifs=actifs,
            reponses=reponses,
            zonages=forces,
            rencontres=apres,
        )
        # Une question que les autres reponses ont fait disparaitre reste
        # affichee (sa reponse est toujours dans l'URL), grisee.
        for q in questions:
            q["rencontree"] = q["cle"] in apres.questions
        for z in zonages:
            z["rencontree"] = z["champ"] in apres.zonages
    else:
        for x in questions + zonages:
            x["rencontree"] = True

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
        # Ids stables d'un rendu a l'autre du meme etat : volet replie par
        # l'utilisateur, emplacement du calendrier d'une feuille.
        res.id_panneau = f"cascade-arbre-{res.tree.pk}"
        for i, s in enumerate(res.situations):
            s["id_barre"] = f"cascade-barre-{res.tree.pk}-{i}"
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

    # Dates lues par les feuilles (semis, fin du couvert, brunissement des
    # soies…) : une valeur choisie vaut pour tous les calendriers.
    referentiel_pc = load_referentiels().get("codes_prescription", {})
    choisies = dates_choisies(request.GET)
    dates_panneau = []
    if vue == "calendrier":
        dates_panneau = calendriers(
            resultats, referentiel_pc, choisies, seulement_datees=maj == "dates"
        )
    feuilles_datees = {
        ((s["arbre_feuille"] or res.tree).pk, s["regle_id"])
        for res in resultats
        for s in res.situations
        if evenements(s["resultat"])
    }
    # Dates choisies pour des feuilles qui ne sont plus affichees : gardees
    # dans le formulaire (champs caches) pour le retour a la selection.
    affichees = {slug for d in dates_panneau for slug in d["slugs"]}
    dates_cachees = [
        (PREFIXE_DATE + slug, date)
        for slug, date in sorted(choisies.items())
        if slug not in affichees
    ]
    # Le lien « simulateur » d'une feuille emporte les dates choisies : le
    # calendrier du simulateur lit ?<id de l'input>=JJ/MM.
    dates_simulateur = dict(choisies)
    for d in dates_panneau:
        for slug in d["slugs"]:
            if d["valeur"]:
                dates_simulateur[slug] = d["valeur"]

    nb_cultures = len({p.culture or p.groupe for p in compatibles})
    nb_fertilisants = len({p.fertilisant for p in compatibles})
    par_cle = {s["cle"]: s for s in selects}
    nb_reponses = sum(1 for x in questions + zonages if x["choisi"])

    # Etat retenu, dans l'ordre de l'URL partageable ; les dates viennent a
    # la fin (elles ne changent pas les feuilles affichees).
    params_etat = [(cle, selection[cle]) for cle in FILTRES if selection[cle]]
    if vue != "arbre":
        params_etat.append(("vue", vue))
    if territoire:
        params_etat.append(("territoire", territoire))
    params_etat += [("brouillon", str(pk)) for pk in ids_brouillons]
    params_etat += [(x["nom"], x["choisi"]) for x in questions + zonages if x["choisi"]]
    params_dates = [(d["nom"], d["valeur"]) for d in dates_panneau if d["valeur"]]

    contexte = {
        "blocs_selects": [
            ("Culture", [par_cle[c] for c in FILTRES_CULTURE]),
            ("Fertilisant", [par_cle[c] for c in FILTRES_FERTILISANT]),
        ],
        "selection": selection,
        "a_filtre": any(selection.values()) or nb_reponses > 0,
        # Quelque chose a effacer (lien Tout effacer) : filtre, reponse,
        # brouillon, territoire ou date choisie.
        "a_effacer": any(cle != "vue" for cle, _ in params_etat) or bool(choisies),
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
        "questions": questions,
        "zonages": zonages,
        "nb_reponses": nb_reponses,
        "dates_panneau": dates_panneau,
        "dates_cachees": dates_cachees,
        "dates_invalides": saisies_invalides(request.GET),
        "nb_feuilles_datees": len(feuilles_datees),
        "dates_qs": urlencode(sorted(dates_simulateur.items())),
        "empreinte": _empreinte(params_etat, resultats),
        "blocs_barres": barres_datees(resultats) if maj == "dates" else [],
    }
    return contexte, params_etat + params_dates + dates_cachees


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
    url = url or "/simulateur/"
    # Dates choisies dans la vue cascade (?date_semis_couvert=01/09…) : le
    # calendrier du simulateur les lit sous le nom de son input.
    dates = [
        (cle, date)
        for cle, brute in request.GET.items()
        if cle not in ("tree_id", "chemin", "valeur")
        and _SLUG_DATE.match(cle)
        and (date := date_saisie(brute))
    ]
    if dates:
        url += ("&" if "?" in url else "?") + urlencode(dates)
    return HttpResponseRedirect(url)

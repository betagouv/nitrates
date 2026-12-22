"""Vue admin « cascade » (#727) : les feuilles de tous les arbres qu'atteint
une selection partielle du formulaire, sans point geographique.

On choisit, dans n'importe quel ordre, un groupe de cultures, une branche
culturale, une culture, une categorie de fertilisant, un type de fertilisant
ou un fertilisant precis. Chaque arbre (les actifs, plus les brouillons
ajoutes a la main) est alors elague aux seules branches atteignables.

Un PROFIL = ce que le formulaire du simulateur pose dans le contexte pour une
culture (ou un groupe choisi sans culture, ex sol non cultive) et un
fertilisant : occupation_sol, sous_culture, sous_culture_form,
type_fertilisant, sous_fertilisant, categorie_fertilisant, plus les
champs_prefill des deux. La selection retient les profils compatibles, puis
chaque arbre est descendu avec cet ENSEMBLE de profils, chacun avec son propre
contexte, en reprenant le choix de branche du moteur (parcours.py) :
  - champ connu du contexte (culture, fertilisant, QC pre-remplie, reponse
    deja donnee plus haut) : _choisir_branche, repli type_I compris ;
  - champ inconnu (question complementaire, zonage SIG) : toutes les
    branches restent ouvertes, la reponse est posee dans le contexte de la
    branche ;
  - catalogue parametre : expression evaluee profil par profil, la premiere
    vraie l'emporte. Une expression qui lit une question pas encore posee est
    indecidable : sa branche reste possible, les suivantes aussi.
Les renvoi_vers sont suivis (sous-arbre ou regle cible), les renvoi_arbre
aussi (vers l'arbre actif du scope cible, depuis noeud_cible ou sa racine,
avec remap_contexte et patch). Lecture seule, aucune ecriture.

Filtres avances (volet « Avance » de la vue) : une reponse a une question
complementaire ne garde, a chaque noeud qui la pose, que la branche de meme
libelle (la meme question existe sous plusieurs champs, cf. cle_question) ;
un zonage force entre dans le contexte de tous les profils, comme le ferait
le point sur la carte. Les questions et zonages croises sont releves au
passage (Rencontres) pour construire ce volet.
"""

from __future__ import annotations

import ast
import functools
from dataclasses import dataclass, field

from envergo.nitrates.constants import SCOPE_NATIONAL, SCOPE_ZAR
from envergo.nitrates.matrice import _normaliser_texte, cle_affichage
from envergo.nitrates.yaml_tree.expression import evaluer_expression
from envergo.nitrates.yaml_tree.parcours import (
    ParcoursError,
    _build_id_index,
    _choisir_branche,
    _faire_resultat,
    appliquer_patch,
)

# Toujours vrai ici : l'outil sert a lire les regles en zone vulnerable.
CHAMP_ZV = "en_zone_vulnerable"

FILTRES_CULTURE = ("groupe", "branche", "culture")
FILTRES_FERTILISANT = ("categorie", "type", "fertilisant")
FILTRES = FILTRES_CULTURE + FILTRES_FERTILISANT

# Lien d'apercu d'une feuille (cf. views_admin_cascade.cascade_apercu). En dur
# comme URL_EDITEUR (usages_pc) : le moteur sert aussi hors requete (scripts).
URL_APERCU = "/admin/nitrates/cascade/apercu/"

# Garde-fou contre une chaine de renvois anormalement longue.
_PROFONDEUR_MAX = 60


@dataclass(eq=False)
class Profil:
    """Une culture (ou un groupe sans culture) x un fertilisant, avec le
    contexte que le formulaire du simulateur enverrait pour ce couple."""

    groupe: str
    culture: str  # "" = groupe choisi sans culture (sol non cultive)
    branche: str  # "" sans culture
    categorie: str  # categorie du fertilisant
    type: str  # type reglementaire du fertilisant
    fertilisant: str
    contexte: dict
    libelle_culture: str = ""
    libelle_fertilisant: str = ""


def construire_profils() -> list[Profil]:
    """Tous les profils du referentiel courant, dans l'ordre d'affichage du
    formulaire (groupes, cultures, puis categories et fertilisants)."""
    from envergo.nitrates.models_referentiels import (
        CategorieFertilisant,
        Fertilisant,
        GroupeCultureUI,
    )

    cotes_culture = []
    for groupe in GroupeCultureUI.objects.prefetch_related(
        "cultures__branche_culturale"
    ):
        cultures = sorted(
            groupe.cultures.all(), key=lambda c: (c.ordre_affichage, c.libelle_public)
        )
        if not cultures:
            # Groupe choisi seul (sol non cultive) : ses champs_prefill
            # tiennent lieu de culture, comme dans cascade.js.
            if groupe.champs_prefill:
                cotes_culture.append(
                    (
                        groupe.identifiant,
                        "",
                        "",
                        dict(groupe.champs_prefill),
                        groupe.libelle_public,
                    )
                )
            continue
        for culture in cultures:
            contexte = {
                "occupation_sol": culture.occupation_sol,
                "sous_culture": culture.branche_culturale.identifiant,
                "sous_culture_form": culture.identifiant,
                **(culture.champs_prefill or {}),
            }
            cotes_culture.append(
                (
                    groupe.identifiant,
                    culture.identifiant,
                    culture.branche_culturale.identifiant,
                    contexte,
                    culture.libelle_public,
                )
            )

    rang_categorie = {c.value: i for i, c in enumerate(CategorieFertilisant)}
    fertilisants = sorted(
        Fertilisant.objects.all(),
        key=lambda f: (
            rang_categorie.get(f.categorie, 99),
            f.ordre_affichage,
            f.libelle_public,
        ),
    )
    cotes_fertilisant = []
    for fert in fertilisants:
        contexte = {
            "type_fertilisant": fert.type_reglementaire,
            "sous_fertilisant": fert.identifiant,
            "categorie_fertilisant": fert.categorie,
            **(fert.champs_prefill or {}),
        }
        cotes_fertilisant.append(
            (
                fert.categorie,
                fert.type_reglementaire,
                fert.identifiant,
                contexte,
                fert.libelle_public,
            )
        )

    profils = []
    for groupe, culture, branche, ctx_culture, lib_culture in cotes_culture:
        for categorie, type_, fert, ctx_fert, lib_fert in cotes_fertilisant:
            profils.append(
                Profil(
                    groupe=groupe,
                    culture=culture,
                    branche=branche,
                    categorie=categorie,
                    type=type_,
                    fertilisant=fert,
                    contexte={CHAMP_ZV: True, **ctx_culture, **ctx_fert},
                    libelle_culture=lib_culture,
                    libelle_fertilisant=lib_fert,
                )
            )
    return profils


def profils_compatibles(profils, selection: dict, sauf: str | None = None):
    """Profils qui respectent tous les filtres renseignes de `selection`
    (sauf `sauf`, pour calculer les options d'un select)."""
    actifs = [(k, v) for k, v in selection.items() if v and k in FILTRES and k != sauf]
    return [p for p in profils if all(getattr(p, k) == v for k, v in actifs)]


def valeurs_possibles(profils, selection: dict) -> dict[str, set[str]]:
    """Pour chaque filtre, les valeurs encore compatibles avec les AUTRES
    filtres : un select n'offre que ce qui mene quelque part, dans n'importe
    quel ordre de saisie."""
    return {
        k: {getattr(p, k) for p in profils_compatibles(profils, selection, sauf=k)}
        for k in FILTRES
    }


# ─── Expressions des catalogues parametres ─────────────────────────────────


@functools.lru_cache(maxsize=2048)
def _noms_libres(expression) -> frozenset:
    """Noms lus par une expression (hors `re`). Vide si illisible : le
    moteur la tient alors pour fausse, evaluer_expression aussi."""
    if not isinstance(expression, str):
        return frozenset()
    try:
        corps = ast.parse(expression, mode="eval")
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return frozenset()
    return frozenset(
        n.id for n in ast.walk(corps) if isinstance(n, ast.Name) and n.id != "re"
    )


# ─── Elagage ───────────────────────────────────────────────────────────────


@dataclass
class _Etat:
    """Un profil et son contexte de parcours a ce point de l'arbre. `amont` :
    etapes parcourues dans les arbres superieurs de la cascade, pour un etat
    renvoye a l'arbre suivant (cf. cascade_effective)."""

    profil: Profil
    contexte: dict
    amont: tuple = ()


@dataclass
class ResultatArbre:
    tree: object  # DecisionTree
    racine: dict | None
    situations: list[dict] = field(default_factory=list)
    nb_feuilles: int = 0
    nb_vides: int = 0
    # Profils qui ne trouvent aucune feuille dans cet arbre (branche absente
    # ou feuille vide) : la cascade les envoie a l'arbre inferieur.
    profils_hors_arbre: list[Profil] = field(default_factory=list)


def _booleens_manquants(branches: list[dict]) -> list[bool]:
    """Pour un zonage oui / non : la ou les reponses sans branche."""
    vrai = ("true", "oui", "1")
    faux = ("false", "non", "0")
    presentes = set()
    for b in branches:
        v = _valeur_branche(b)
        if isinstance(v, bool):
            presentes.add(v)
        elif isinstance(v, str) and v.strip().lower() in vrai:
            presentes.add(True)
        elif isinstance(v, str) and v.strip().lower() in faux:
            presentes.add(False)
        else:
            return []
    return [v for v in (True, False) if presentes and v not in presentes]


def _valeur_branche(branche: dict):
    if "valeur" in branche:
        return branche["valeur"]
    valeurs = branche.get("valeurs") or []
    return valeurs[0] if valeurs else None


def libelle_choix(branche: dict) -> str:
    """Reponse telle que l'agriculteur la lit : libelle de la branche, sinon
    Oui / Non pour un booleen, sinon la valeur."""
    if branche.get("libelle"):
        return str(branche["libelle"])
    valeur = _valeur_branche(branche)
    if isinstance(valeur, bool):
        return "Oui" if valeur else "Non"
    return str(valeur)


def cle_question(noeud: dict) -> tuple:
    """Identite d'une question complementaire, la meme que dans la matrice
    (texte normalise + nombre de choix) : la meme question existe sous
    plusieurs noms de champ d'un arbre a l'autre (fertilisant_iaa, icpe_ed…)."""
    branches = [b for b in noeud.get("branches") or [] if isinstance(b, dict)]
    texte = noeud.get("texte") or noeud.get("champ") or ""
    return cle_affichage({"texte": texte, "choix": branches})


def cle_reponse(libelle: str) -> str:
    """Libelle de reponse compare sans casse ni ponctuation."""
    return _normaliser_texte(libelle)


@dataclass
class Rencontres:
    """Questions complementaires et zonages croises pendant l'elagage : de
    quoi proposer leurs reponses en filtres. Ordre = premier passage."""

    questions: dict = field(default_factory=dict)  # cle_question -> entree
    zonages: dict = field(default_factory=dict)  # champ -> entree

    def question(self, noeud: dict, branches: list[dict], tree) -> None:
        cle = cle_question(noeud)
        entree = self.questions.setdefault(
            cle,
            {
                "cle": cle,
                "texte": noeud.get("texte") or noeud.get("champ") or "",
                "champs": [],
                "choix": [],
                "arbres": [],
            },
        )
        champ = noeud.get("champ")
        if champ and champ not in entree["champs"]:
            entree["champs"].append(champ)
        for branche in branches:
            libelle = libelle_choix(branche)
            if libelle not in entree["choix"]:
                entree["choix"].append(libelle)
        nom = getattr(tree, "name", "")
        if nom and nom not in entree["arbres"]:
            entree["arbres"].append(nom)

    def zonage(self, noeud: dict, branches: list[dict], tree) -> None:
        champ = noeud.get("champ")
        entree = self.zonages.setdefault(
            champ, {"champ": champ, "valeurs": [], "libelles": {}, "arbres": []}
        )
        for branche in branches:
            if "valeurs" in branche and "valeur" not in branche:
                valeurs = list(branche.get("valeurs") or [])
            else:
                valeurs = [branche.get("valeur")]
            for valeur in valeurs:
                if valeur is None or valeur in entree["valeurs"]:
                    continue
                entree["valeurs"].append(valeur)
                if len(valeurs) == 1 and branche.get("libelle"):
                    entree["libelles"][repr(valeur)] = str(branche["libelle"])
        nom = getattr(tree, "name", "")
        if nom and nom not in entree["arbres"]:
            entree["arbres"].append(nom)


def _libelle(noeud: dict, branche: dict) -> dict:
    """Etape du chemin : texte lisible de la branche (une reponse Oui/Non
    seule ne dit pas a quelle question elle repond, on la prefixe du champ),
    plus de quoi la reformuler ailleurs (nature du noeud, question, valeur)."""
    valeur = _valeur_branche(branche)
    if isinstance(valeur, bool):
        sujet = noeud.get("champ") or noeud.get("id")
        texte = f"{sujet} : {'Oui' if valeur else 'Non'}"
    elif branche.get("libelle"):
        texte = str(branche["libelle"])
    elif "valeurs" in branche and "valeur" not in branche:
        texte = " / ".join(str(v) for v in branche.get("valeurs") or [])
    else:
        texte = str(valeur)
    return {
        "texte": texte,
        "type_noeud": noeud.get("type_noeud", ""),
        "niveau": noeud.get("niveau", ""),
        "champ": noeud.get("champ", ""),
        "question": noeud.get("texte", ""),
        "valeur": valeur,
        "libelle": branche.get("libelle", ""),
    }


def liens_feuille(tree, chemin: tuple, regle_id, valeur) -> dict:
    """Liens d'une feuille : editeur deplie jusqu'a elle, apercu dans le
    simulateur (URL calculee a la demande, cf. views_admin_cascade)."""
    from urllib.parse import urlencode

    from envergo.nitrates.yaml_admin.usages_pc import url_editeur

    if tree is None or not chemin:
        return {}
    qs = urlencode(
        {
            "tree_id": tree.pk,
            "chemin": "/".join(str(x) for x in chemin),
            "valeur": "" if valeur is None else str(valeur),
        }
    )
    return {
        "editeur": url_editeur(tree.pk, tuple(chemin), regle_id),
        "apercu": f"{URL_APERCU}?{qs}",
    }


def _liste_courte(noms: list[str], maxi: int = 12) -> str:
    if len(noms) <= maxi:
        return ", ".join(noms)
    return ", ".join(noms[:maxi]) + f"… (+{len(noms) - maxi})"


def titre_atteinte(cultures: list[str], fertilisants: list[str]) -> str:
    """Infobulle « atteint par » : cultures et fertilisants, listes coupees."""
    return (
        f"Cultures : {_liste_courte(cultures)}. "
        f"Fertilisants : {_liste_courte(fertilisants)}."
    )


def _resume_profils(etats: list[_Etat]) -> dict:
    """Cultures et fertilisants distincts d'un ensemble d'etats, dans l'ordre
    du referentiel, pour l'etiquette « atteint par » d'une branche."""
    cultures, fertilisants = {}, {}
    for e in etats:
        cultures.setdefault(
            e.profil.culture or e.profil.groupe, e.profil.libelle_culture
        )
        fertilisants.setdefault(e.profil.fertilisant, e.profil.libelle_fertilisant)
    return {
        "cultures": list(cultures.values()),
        "fertilisants": list(fertilisants.values()),
    }


class _Elagueur:
    """Elague un arbre pour un ensemble d'etats. `cibles` : {scope: (tree,
    contenu)} des arbres actifs vises par les renvoi_arbre."""

    def __init__(
        self,
        tree,
        contenu: dict,
        cibles: dict,
        champs_questions: set,
        reponses: dict | None = None,
        forces: frozenset = frozenset(),
        rencontres: Rencontres | None = None,
    ):
        self.tree = tree
        self.contenu = contenu or {}
        self.index = _build_id_index(self.contenu)
        self.cibles = cibles
        self.champs_questions = champs_questions
        # {cle_question: cle_reponse} : reponses aux questions complementaires.
        self.reponses = reponses or {}
        # Zonages forces dans le contexte (a relever quand meme).
        self.forces = forces
        self.rencontres = rencontres
        self.situations: list[dict] = []
        self.nb_vides = 0
        # Etats que le moteur envoie a l'arbre suivant de la cascade : pas de
        # branche pour leur valeur (no-match) ou feuille vide. Le contexte
        # garde les reponses deja donnees, comme dans le simulateur.
        self.repli: list[_Etat] = []
        self._sous_elagueurs: dict = {}
        self._memo_expr: dict = {}
        # Emplacement physique des regles : (chemin des noeuds, valeur de
        # branche), pour les liens vers l'editeur et l'apercu.
        self.emplacements = {}
        racine = (self.contenu.get("arbre") or {}).get("noeud")
        if isinstance(racine, dict):
            self._indexer(racine, ())

    def _indexer(self, noeud: dict, chemin: tuple) -> None:
        ici = chemin + (noeud.get("id"),)
        for branche in noeud.get("branches") or []:
            if not isinstance(branche, dict):
                continue
            if isinstance(branche.get("noeud"), dict):
                self._indexer(branche["noeud"], ici)
            elif isinstance(branche.get("regle"), dict):
                self.emplacements[branche["regle"].get("id")] = (
                    ici,
                    _valeur_branche(branche),
                )

    # Expressions

    def _evaluer(self, expression, contexte: dict):
        """True / False, ou None si l'expression lit une question pas encore
        posee sur ce chemin (indecidable)."""
        noms = _noms_libres(expression)
        if (noms - contexte.keys()) & self.champs_questions:
            return None
        cle = (expression, tuple(sorted((n, repr(contexte.get(n))) for n in noms)))
        if cle not in self._memo_expr:
            self._memo_expr[cle] = evaluer_expression(expression, contexte)
        return self._memo_expr[cle]

    # Descente

    def racine(self, etats: list[_Etat], libelles: tuple = ()) -> dict | None:
        noeud = (self.contenu.get("arbre") or {}).get("noeud")
        if not isinstance(noeud, dict) or not etats:
            return None
        return self.noeud(noeud, etats, (), libelles, (), (), frozenset(), 0)

    def _repartir(self, noeud: dict, etats: list[_Etat]):
        """Etats qui prennent chaque branche de `noeud` (meme ordre que les
        branches), en suivant le moteur. Retourne aussi les etats sans branche
        que la cascade renvoie a l'arbre suivant : [(etat, etape ou None)]."""
        branches = [b for b in (noeud.get("branches") or []) if isinstance(b, dict)]
        par_branche: list[list[_Etat]] = [[] for _ in branches]
        perdus: list[tuple] = []
        champ = noeud.get("champ")

        if noeud.get("type_noeud") == "catalogue_parametre":
            for etat in etats:
                place = False
                for i, branche in enumerate(branches):
                    verdict = self._evaluer(branche.get("expression"), etat.contexte)
                    if verdict is False:
                        continue
                    ctx = dict(etat.contexte)
                    if "valeur" in branche:
                        ctx[champ] = branche["valeur"]
                    par_branche[i].append(_Etat(etat.profil, ctx, etat.amont))
                    place = True
                    if verdict is True:
                        break
                if not place:
                    # Aucune expression vraie : no-match du moteur.
                    perdus.append((etat, None))
            return par_branche, perdus

        complement = noeud.get("niveau") == "complement"
        catalogue = noeud.get("type_noeud") == "catalogue"
        ouverte = any(e.contexte.get(champ) is None for e in etats)
        if self.rencontres is not None and champ != CHAMP_ZV:
            if complement and ouverte:
                self.rencontres.question(noeud, branches, self.tree)
            elif catalogue and (ouverte or champ in self.forces):
                self.rencontres.zonage(noeud, branches, self.tree)
        # Reponse donnee a cette question (volet « Avance ») : seule la
        # branche de meme libelle reste ouverte. Libelle introuvable (question
        # reformulee dans cet arbre) : toutes, plutot que de perdre la feuille.
        ouvertes = range(len(branches))
        voulue = self.reponses.get(cle_question(noeud)) if complement else None
        if voulue is not None:
            retenues = [
                i
                for i, b in enumerate(branches)
                if cle_reponse(libelle_choix(b)) == voulue
            ]
            ouvertes = retenues or ouvertes
        for etat in etats:
            valeur = etat.contexte.get(champ)
            if valeur is not None:
                try:
                    choisie = _choisir_branche(noeud, valeur)
                except ParcoursError:
                    choisie = None
                if choisie is not None:
                    i = next(j for j, b in enumerate(branches) if b is choisie)
                    par_branche[i].append(etat)
                    continue
                if not complement:
                    # Pas de branche pour ce profil : no-match, la cascade
                    # passe a l'arbre inferieur. Pour un zonage force, l'etape
                    # « hors zone » reste dans le chemin.
                    etape = _libelle(noeud, {"valeur": valeur}) if catalogue else None
                    perdus.append((etat, etape))
                    continue
                # QC dont la reponse connue n'existe pas (ou plus) : le
                # moteur repose la question -> toutes les branches.
            elif noeud.get("type_noeud") == "formulaire" and not complement:
                # Champ principal (culture, fertilisant) absent du profil, ex
                # sous_culture pour un sol non cultive : le formulaire ne le
                # pose jamais en question, aucune branche.
                continue
            # Reponse inconnue : question posee ou zonage SIG, chaque branche
            # (ou celle de la reponse donnee) est possible et sa reponse
            # entre dans le contexte.
            for i in ouvertes:
                ctx = dict(etat.contexte)
                ctx[champ] = _valeur_branche(branches[i])
                par_branche[i].append(_Etat(etat.profil, ctx, etat.amont))
            # Zonage oui / non dont une seule reponse a sa branche (ex « en
            # zone 1 » seulement) : hors de la zone, no-match, la parcelle
            # passe a l'arbre inferieur.
            if catalogue:
                for manquante in _booleens_manquants(branches):
                    ctx = dict(etat.contexte)
                    ctx[champ] = manquante
                    perdus.append(
                        (
                            _Etat(etat.profil, ctx, etat.amont),
                            _libelle(noeud, {"valeur": manquante}),
                        )
                    )
        return par_branche, perdus

    def noeud(
        self,
        noeud: dict,
        etats: list[_Etat],
        chemin: tuple,
        libelles: tuple,
        patches: tuple,
        renvois: tuple,
        visites: frozenset,
        profondeur: int,
    ) -> dict | None:
        if profondeur > _PROFONDEUR_MAX or not etats:
            return None
        ici = chemin + (noeud.get("id"),)
        branches = [b for b in (noeud.get("branches") or []) if isinstance(b, dict)]
        repartis, perdus = self._repartir(noeud, etats)
        for etat, etape in perdus:
            self.repli.append(
                _Etat(
                    etat.profil,
                    etat.contexte,
                    etat.amont + libelles + ((etape,) if etape else ()),
                )
            )
        gardees = []
        for branche, sous_etats in zip(branches, repartis, strict=True):
            if not sous_etats:
                continue
            suite = libelles
            if noeud.get("champ") != CHAMP_ZV:
                suite = libelles + (_libelle(noeud, branche),)
            elaguee = self.branche(
                branche,
                noeud,
                sous_etats,
                ici,
                suite,
                patches,
                renvois,
                visites,
                profondeur,
            )
            if elaguee is None:
                continue
            resume = _resume_profils(sous_etats)
            elaguee["cascade_cultures"] = resume["cultures"]
            elaguee["cascade_fertilisants"] = resume["fertilisants"]
            elaguee["cascade_titre"] = titre_atteinte(
                resume["cultures"], resume["fertilisants"]
            )
            elaguee["cascade_restreint"] = len(sous_etats) < len(etats) or (
                noeud.get("type_noeud") == "catalogue_parametre"
            )
            gardees.append(elaguee)
        if not gardees:
            return None
        copie = {k: v for k, v in noeud.items() if k != "branches"}
        copie["branches"] = gardees
        copie["cascade_chemin"] = "/".join(str(x) for x in ici)
        return copie

    def branche(
        self,
        branche: dict,
        parent: dict,
        etats: list[_Etat],
        chemin: tuple,
        libelles: tuple,
        patches: tuple,
        renvois: tuple,
        visites: frozenset,
        profondeur: int,
    ) -> dict | None:
        copie = {k: v for k, v in branche.items() if k != "noeud"}
        copie["cascade_valeurs"] = (
            ", ".join(str(v) for v in branche.get("valeurs") or [])
            if "valeurs" in branche and "valeur" not in branche
            else ""
        )
        if branche.get("feuille_vide"):
            self.nb_vides += 1
            self.repli.extend(
                _Etat(e.profil, e.contexte, e.amont + libelles) for e in etats
            )
            copie["cascade_vide"] = True
            return copie
        if isinstance(branche.get("noeud"), dict):
            enfant = self.noeud(
                branche["noeud"],
                etats,
                chemin,
                libelles,
                patches,
                renvois,
                visites,
                profondeur + 1,
            )
            if enfant is None:
                return None
            copie["noeud"] = enfant
            return copie
        if isinstance(branche.get("regle"), dict):
            valeur = _valeur_branche(branche)
            self._feuille(
                branche["regle"], etats, chemin, valeur, libelles, patches, renvois
            )
            copie["cascade_liens"] = liens_feuille(
                self.tree, chemin, branche["regle"].get("id"), valeur
            )
            return copie
        if branche.get("renvoi_vers"):
            cible_id = branche["renvoi_vers"]
            if cible_id in visites:
                return None
            cible = self.index.get(cible_id)
            if not isinstance(cible, dict):
                return None
            empiles = patches + (branche.get("patch") or {},)
            traverses = renvois + (
                (chemin, parent.get("champ"), _valeur_branche(branche)),
            )
            if cible.get("type_noeud"):
                chemin_cible = self._chemin_noeud(cible_id)
                sous = self.noeud(
                    cible,
                    etats,
                    chemin_cible[:-1],
                    libelles,
                    empiles,
                    traverses,
                    visites | {cible_id},
                    profondeur + 1,
                )
                if sous is None:
                    return None
                copie["cascade_cible_noeud"] = sous
            else:
                chemin_regle, valeur = self.emplacements.get(cible_id, ((), None))
                self._feuille(
                    cible, etats, chemin_regle, valeur, libelles, empiles, traverses
                )
                copie["cascade_cible_regle"] = cible
                copie["cascade_cible_chemin"] = "/".join(str(x) for x in chemin_regle)
                copie["cascade_cible_valeur"] = valeur
                copie["cascade_liens"] = liens_feuille(
                    self.tree, chemin_regle, cible_id, valeur
                )
            return copie
        if branche.get("renvoi_arbre"):
            return self._renvoi_arbre(
                branche, copie, etats, libelles, patches, profondeur
            )
        return None

    def _chemin_noeud(self, noeud_id) -> tuple:
        """Chemin physique (ids) d'un noeud de cet arbre, lui compris."""

        def chercher(noeud, chemin):
            ici = chemin + (noeud.get("id"),)
            if noeud.get("id") == noeud_id:
                return ici
            for b in noeud.get("branches") or []:
                if isinstance(b, dict) and isinstance(b.get("noeud"), dict):
                    trouve = chercher(b["noeud"], ici)
                    if trouve:
                        return trouve
            return None

        racine = (self.contenu.get("arbre") or {}).get("noeud")
        return (chercher(racine, ()) if isinstance(racine, dict) else None) or (
            noeud_id,
        )

    def _renvoi_arbre(self, branche, copie, etats, libelles, patches, profondeur):
        scope = branche.get("renvoi_arbre")
        cible = self.cibles.get(scope)
        copie["cascade_arbre_cible"] = cible[0] if cible else None
        if cible is None or profondeur > _PROFONDEUR_MAX:
            return copie
        tree_cible, contenu_cible = cible
        cle = tree_cible.pk
        if cle not in self._sous_elagueurs:
            self._sous_elagueurs[cle] = _Elagueur(
                tree_cible,
                contenu_cible,
                {},
                self.champs_questions,
                reponses=self.reponses,
                forces=self.forces,
                rencontres=self.rencontres,
            )
        sous = self._sous_elagueurs[cle]
        remap = branche.get("remap_contexte") or {}
        if remap:
            etats = [_Etat(e.profil, {**e.contexte, **remap}, e.amont) for e in etats]
        empiles = patches + (branche.get("patch") or {},)
        noeud_cible = branche.get("noeud_cible")
        if noeud_cible:
            depart = sous.index.get(noeud_cible)
            if not isinstance(depart, dict):
                return copie
            if not depart.get("type_noeud"):
                # Atterrissage direct sur une regle de l'arbre cible (#756).
                chemin_regle, valeur = sous.emplacements.get(noeud_cible, ((), None))
                avant = len(sous.situations)
                sous._feuille(
                    depart, etats, chemin_regle, valeur, libelles, empiles, ()
                )
                for situation in sous.situations[avant:]:
                    situation["arbre_feuille"] = tree_cible
                    self.situations.append(situation)
                copie["cascade_cible_arbre_regle"] = depart
                copie["cascade_cible_chemin"] = "/".join(str(x) for x in chemin_regle)
                copie["cascade_cible_valeur"] = valeur
                copie["cascade_liens"] = liens_feuille(
                    tree_cible, chemin_regle, noeud_cible, valeur
                )
                return copie
            chemin_depart = sous._chemin_noeud(noeud_cible)[:-1]
        else:
            depart = (sous.contenu.get("arbre") or {}).get("noeud")
            chemin_depart = ()
            if not isinstance(depart, dict):
                return copie
        avant = len(sous.situations)
        elague = sous.noeud(
            depart,
            etats,
            chemin_depart,
            libelles,
            empiles,
            (),
            frozenset(),
            profondeur + 1,
        )
        for situation in sous.situations[avant:]:
            situation["arbre_feuille"] = tree_cible
            self.situations.append(situation)
        if elague is not None:
            copie["cascade_cible_arbre_noeud"] = elague
        return copie

    def _feuille(self, regle, etats, chemin, valeur, libelles, patches, renvois):
        resultat = _faire_resultat(regle, list(chemin), self.index)
        for patch in reversed(patches):
            appliquer_patch(resultat, patch)
        resume = _resume_profils(etats)
        self.situations.append(
            {
                "liens": liens_feuille(self.tree, chemin, regle.get("id"), valeur),
                "regle": regle,
                "regle_id": regle.get("id"),
                "resultat": resultat,
                "libelles": libelles,
                "chemin_ids": chemin,
                "valeur": valeur,
                "via_renvoi": bool(renvois),
                "arbre_feuille": None,
                "profils": [e.profil for e in etats],
                "cultures": resume["cultures"],
                "fertilisants": resume["fertilisants"],
                "titre_atteinte": titre_atteinte(
                    resume["cultures"], resume["fertilisants"]
                ),
            }
        )


def champs_questions(contenus) -> set[str]:
    """Champs des noeuds formulaire et ids d'inputs des arbres : un nom de
    ce type absent du contexte est une question pas encore posee, pas un
    « non renseigne »."""
    champs: set[str] = set()

    def visiter(noeud):
        if noeud.get("type_noeud") == "formulaire" and noeud.get("champ"):
            champs.add(noeud["champ"])
        for b in noeud.get("branches") or []:
            if not isinstance(b, dict):
                continue
            if isinstance(b.get("noeud"), dict):
                visiter(b["noeud"])
            elif isinstance(b.get("regle"), dict):
                for inp in b["regle"].get("inputs_requis") or []:
                    if isinstance(inp, dict) and inp.get("id"):
                        champs.add(inp["id"])

    for contenu in contenus:
        racine = ((contenu or {}).get("arbre") or {}).get("noeud")
        if isinstance(racine, dict):
            visiter(racine)
    return champs


def cibles_renvoi(tree, actifs) -> dict:
    """{scope: (tree, contenu)} des arbres qu'un renvoi_arbre de `tree` peut
    viser : le PAN actif, et le PAR actif de sa region pour une ZAR."""
    cibles = {}
    for actif in actifs:
        if actif.pk == tree.pk:
            continue
        if actif.scope == SCOPE_NATIONAL:
            cibles[SCOPE_NATIONAL] = (actif, actif.contenu)
        elif actif.scope != SCOPE_ZAR and actif.region_code == tree.region_code:
            cibles[actif.scope] = (actif, actif.contenu)
    return cibles


def analyser(
    arbres,
    profils,
    actifs=None,
    reponses: dict | None = None,
    zonages: dict | None = None,
    rencontres: Rencontres | None = None,
) -> list[ResultatArbre]:
    """Elague chaque arbre de `arbres` pour `profils`. `actifs` : arbres
    actifs (cibles des renvoi_arbre), par defaut ceux de `arbres`.
    `reponses` : {cle_question: cle_reponse} ; `zonages` : {champ: valeur}
    poses dans le contexte de chaque profil ; `rencontres` : collecteur des
    questions et zonages croises."""
    actifs = list(actifs if actifs is not None else arbres)
    questions = champs_questions([t.contenu for t in list(arbres) + actifs])
    zonages = dict(zonages or {})
    resultats = []
    for tree in arbres:
        elagueur = _Elagueur(
            tree,
            tree.contenu,
            cibles_renvoi(tree, actifs),
            questions,
            reponses=reponses,
            forces=frozenset(zonages),
            rencontres=rencontres,
        )
        etats = [_Etat(p, {**p.contexte, **zonages}) for p in profils]
        racine = elagueur.racine(etats)
        atteints = set()
        for situation in elagueur.situations:
            atteints.update(id(p) for p in situation["profils"])
        resultats.append(
            ResultatArbre(
                tree=tree,
                racine=racine,
                situations=elagueur.situations,
                nb_feuilles=len({s["regle_id"] for s in elagueur.situations}),
                nb_vides=elagueur.nb_vides,
                profils_hors_arbre=[p for p in profils if id(p) not in atteints],
            )
        )
    return resultats


def cascade_effective(
    arbres, profils, actifs=None, reponses=None, zonages=None, rencontres=None
):
    """Feuilles reellement appliquees par la cascade du simulateur pour une
    pile d'arbres d'un meme point (ex ZAR, PAR, PAN) : chaque arbre recoit les
    etats que le precedent lui renvoie (no-match, feuille vide, hors d'un
    zonage), avec les reponses deja donnees ; les etapes deja parcourues
    precedent celles de l'arbre dans le chemin des situations. Retourne
    (resultats par arbre, etats restes sans feuille), arbres par poids
    decroissant. `reponses`, `zonages`, `rencontres` : cf. analyser."""
    arbres = sorted(arbres, key=lambda t: -(t.weight or 0))
    actifs = list(actifs if actifs is not None else arbres)
    questions = champs_questions([t.contenu for t in list(arbres) + actifs])
    zonages = dict(zonages or {})
    # {cle des etapes amont: (etapes amont, etats)}
    groupes = {(): ((), [_Etat(p, {**p.contexte, **zonages}) for p in profils])}
    resultats = []
    for tree in arbres:
        if not groupes:
            break
        cibles = cibles_renvoi(tree, actifs)
        res = ResultatArbre(tree=tree, racine=None)
        suivants: dict = {}
        for amont, etats in groupes.values():
            elagueur = _Elagueur(
                tree,
                tree.contenu,
                cibles,
                questions,
                reponses=reponses,
                forces=frozenset(zonages),
                rencontres=rencontres,
            )
            racine = elagueur.racine(etats, libelles=amont)
            res.racine = res.racine or racine
            res.situations.extend(elagueur.situations)
            res.nb_vides += elagueur.nb_vides
            for e in elagueur.repli:
                cle = tuple(
                    (x["champ"], repr(x["valeur"]), x["texte"]) for x in e.amont
                )
                suivants.setdefault(cle, (e.amont, []))[1].append(
                    _Etat(e.profil, e.contexte)
                )
        res.nb_feuilles = len({s["regle_id"] for s in res.situations})
        resultats.append(res)
        groupes = suivants
    restes = [e for _, etats in groupes.values() for e in etats]
    return resultats, restes

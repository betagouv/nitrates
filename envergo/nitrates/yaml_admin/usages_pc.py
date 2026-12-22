"""Ou une PC s'affiche-t-elle ? Feuilles des arbres actifs par PC.

Une feuille d'arbre cite des codes de BASE (pc1, pc13...). La redaction
affichee depend ensuite de la geo de la parcelle : fusion des composants
presents, puis declinaison regionale / ZAR (cf. yaml_tree/prescriptions.py).
Une PC regionale ou une fusion n'est donc citee par aucun arbre, alors
qu'elle s'affiche bien. Ce module rejoue le meme resolveur sur chaque
feuille des arbres actifs pour repondre, depuis la fiche admin d'une PC :
« sur quelles feuilles cette PC apparait-elle ? ».

Lecture seule, aucune ecriture.
"""

from urllib.parse import urlencode

from django.utils.text import slugify

from envergo.nitrates.constants import SCOPE_NATIONAL, SCOPE_ZAR
from envergo.nitrates.yaml_tree.parcours import (
    codes_prescription_periode,
    normaliser_codes_prescription,
)
from envergo.nitrates.yaml_tree.prescriptions import resoudre_codes_prescription

URL_EDITEUR = "/admin/nitrates/arbre-decision/"


def referentiel_pc() -> dict:
    """Dict {identifiant: data} au format attendu par le resolveur, lu en
    base (pas le cache process-local : la fiche doit refleter une PC que l'on
    vient d'enregistrer)."""
    from envergo.nitrates.models_referentiels import CodePrescription

    ref = {}
    for pc in CodePrescription.objects.select_related("variante_de").prefetch_related(
        "composants_fusion"
    ):
        entry = {}
        if pc.scope != SCOPE_NATIONAL:
            entry["scope"] = pc.scope
            entry["region_code"] = pc.region_code
        if pc.variante_de_id:
            entry["variante_de"] = pc.variante_de.identifiant
        composants = [c.identifiant for c in pc.composants_fusion.all()]
        if composants:
            entry["composants_fusion"] = composants
        ref[pc.identifiant] = entry
    return ref


def _libelle(noeud: dict, branche: dict) -> str:
    """Libelle lisible d'une branche. Une reponse Oui/Non seule ne dit pas
    a quelle question elle repond : on la prefixe du champ du noeud."""
    valeur = branche.get("valeur")
    if isinstance(valeur, bool):
        sujet = noeud.get("champ") or noeud.get("reference") or noeud.get("id")
        return f"{sujet} : {'Oui' if valeur else 'Non'}"
    return str(branche.get("libelle") or valeur)


def _indexer(noeud: dict, chemin: tuple, noeuds: dict, regles: dict) -> None:
    """Emplacement physique de chaque noeud et de chaque regle : sert a
    suivre les renvoi_vers et a construire le lien vers l'editeur."""
    ici = chemin + (noeud.get("id"),)
    noeuds[noeud.get("id")] = (noeud, ici)
    for branche in noeud.get("branches") or []:
        if not isinstance(branche, dict):
            continue
        if isinstance(branche.get("noeud"), dict):
            _indexer(branche["noeud"], ici, noeuds, regles)
        elif isinstance(branche.get("regle"), dict):
            regles[branche["regle"].get("id")] = (branche, noeud, ici)


def _patcher(codes: list[str], patches: tuple) -> list[str]:
    # Meme ordre que le moteur : le renvoi le plus proche de la feuille
    # s'applique en premier.
    for patch in reversed(patches):
        retraits = (patch or {}).get("retirer_code_prescription") or []
        if retraits:
            codes = [c for c in codes if c not in retraits]
        remap = (patch or {}).get("code_prescription") or {}
        if isinstance(remap, dict) and remap:
            codes = [remap.get(c, c) for c in codes]
        for code in (patch or {}).get("ajouter_code_prescription") or []:
            if code and code not in codes:
                codes = [*codes, code]
    return codes


def _codes(regle: dict, patches: tuple) -> list[str]:
    return _patcher(
        normaliser_codes_prescription(regle.get("code_prescription")), patches
    )


def _codes_periodes(regle: dict, patches: tuple) -> list[list[str]]:
    """Prescriptions limitees a une periode (#729) : un groupe de codes par
    periode qui en porte, apres patch."""
    groupes = []
    for periode in regle.get("periodes") or []:
        codes = codes_prescription_periode(periode)
        if codes:
            groupes.append(_patcher(codes, patches))
    return groupes


def situations(contenu: dict, arbres_cibles: dict | None = None):
    """Toutes les situations terminales d'un arbre : une par feuille
    atteinte, renvoi_vers suivis (avec leur patch de codes).

    Chaque situation : libelles (chemin lisible, racine omise), regle
    (dict), codes (apres patch), codes_periodes (prescriptions limitees a une
    periode, un groupe par periode), via_renvoi, chemin_ids (emplacement physique
    de la regle, pour l'editeur), parent (noeud qui porte la branche), valeur
    (de la branche), arbre (None = cet arbre ; sinon le DecisionTree cible
    d'un renvoi_arbre + noeud_cible, ou se trouve la feuille), renvois
    (branches renvoi_vers traversees, de la plus
    proche de la racine a la plus proche de la feuille : (chemin_ids, champ,
    valeur)).
    """
    racine = ((contenu or {}).get("arbre") or {}).get("noeud")
    if not isinstance(racine, dict):
        return
    noeuds, regles = {}, {}
    _indexer(racine, (), noeuds, regles)
    # renvoi_arbre + noeud_cible (ex PAR -> PAN avec patch) : `arbres_cibles`
    # = {scope: DecisionTree actif}. Sans noeud_cible, l'arbre cible serait
    # re-parcouru depuis sa racine avec tout le contexte : non suivi ici.
    cibles = {}
    for scope, tree in (arbres_cibles or {}).items():
        r = ((tree.contenu or {}).get("arbre") or {}).get("noeud")
        if isinstance(r, dict):
            n_c, r_c = {}, {}
            _indexer(r, (), n_c, r_c)
            cibles[scope] = (tree, (n_c, r_c))

    def feuille(branche, parent, chemin_parent, libelles, patches, renvois, arbre=None):
        regle = branche["regle"]
        return {
            "arbre": arbre,
            "libelles": libelles,
            "regle": regle,
            "codes": _codes(regle, patches),
            "codes_periodes": _codes_periodes(regle, patches),
            "via_renvoi": bool(renvois),
            "chemin_ids": chemin_parent,
            "parent": parent,
            "valeur": branche.get("valeur"),
            "renvois": renvois,
        }

    def descendre(
        noeud,
        chemin,
        libelles,
        patches,
        renvois,
        visites,
        arbre=None,
        idx=(noeuds, regles),
    ):
        for branche in noeud.get("branches") or []:
            if not isinstance(branche, dict):
                continue
            suite = libelles
            if noeud is not racine:
                suite = libelles + (_libelle(noeud, branche),)
            if isinstance(branche.get("noeud"), dict):
                enfant = branche["noeud"]
                yield from descendre(
                    enfant,
                    chemin + (enfant.get("id"),),
                    suite,
                    patches,
                    renvois,
                    visites,
                    arbre,
                    idx,
                )
            elif isinstance(branche.get("regle"), dict):
                yield feuille(branche, noeud, chemin, suite, patches, renvois, arbre)
            elif (
                branche.get("renvoi_arbre")
                and branche.get("noeud_cible")
                and arbre is None
            ):
                cible = cibles.get(branche["renvoi_arbre"])
                if cible is None:
                    continue
                tree_cible, idx_cible = cible
                empiles = patches + (branche.get("patch") or {},)
                if branche["noeud_cible"] in idx_cible[1]:
                    # Atterrissage direct sur une regle de l'arbre cible (#756).
                    br, parent, chemin_parent = idx_cible[1][branche["noeud_cible"]]
                    yield feuille(
                        br, parent, chemin_parent, suite, empiles, (), tree_cible
                    )
                    continue
                if branche["noeud_cible"] not in idx_cible[0]:
                    continue
                noeud_cible, chemin_cible = idx_cible[0][branche["noeud_cible"]]
                yield from descendre(
                    noeud_cible,
                    chemin_cible,
                    suite,
                    empiles,
                    (),
                    frozenset(),
                    tree_cible,
                    idx_cible,
                )
            elif branche.get("renvoi_vers"):
                cible = branche["renvoi_vers"]
                if cible in visites:
                    continue
                empiles = patches + (branche.get("patch") or {},)
                traverses = renvois + (
                    (chemin, noeud.get("champ"), branche.get("valeur")),
                )
                if cible in idx[0]:
                    noeud_cible, chemin_cible = idx[0][cible]
                    yield from descendre(
                        noeud_cible,
                        chemin_cible,
                        suite,
                        empiles,
                        traverses,
                        visites | {cible},
                        arbre,
                        idx,
                    )
                elif cible in idx[1]:
                    br, parent, chemin_parent = idx[1][cible]
                    yield feuille(
                        br, parent, chemin_parent, suite, empiles, traverses, arbre
                    )

    yield from descendre(racine, (racine.get("id"),), (), (), (), frozenset())


def url_editeur(tree_pk: int, chemin_ids: tuple, regle_id: str) -> str:
    """Lien vers l'editeur d'arbre, deplie jusqu'a la regle (meme format que
    le lien « chemin parcouru » du simulateur)."""
    qs = [("tree_id", str(tree_pk)), ("mode", "lecture")]
    prefixe = ""
    for ident in tuple(chemin_ids) + (regle_id,):
        prefixe = f"{prefixe}/{ident}" if prefixe else str(ident)
        qs.append(("expand", prefixe))
    return f"{URL_EDITEUR}?{urlencode(qs)}#node-{slugify(prefixe)}"


def _geo(pc, tree):
    """(region_code, en_zar) avec lesquels rejouer le resolveur sur `tree`
    pour `pc`, ou None si l'arbre ne concerne pas la zone de la PC."""
    arbre_zar = tree.scope == SCOPE_ZAR
    if pc.scope == SCOPE_NATIONAL:
        return (tree.region_code or None), arbre_zar
    if tree.scope != SCOPE_NATIONAL and tree.region_code != pc.region_code:
        return None
    return pc.region_code, (pc.scope == SCOPE_ZAR or arbre_zar)


def _url_simulateur(pc, tree, situation):
    """Lien d'apercu vers le simulateur, sur un point de la zone de la PC
    quand elle est regionale (sinon le simulateur afficherait la redaction
    nationale).

    Situation atteinte par renvoi : on calcule les parametres jusqu'a la
    feuille (emplacement physique), puis ceux de chaque branche de renvoi
    traversee les recouvrent, la plus proche de la racine en dernier (c'est
    elle qui fixe par exemple le type de couvert reellement choisi)."""
    from envergo.nitrates.models import DecisionTree
    from envergo.nitrates.yaml_admin.preview import (
        build_preview_url,
        compute_simulator_params,
        point_par_defaut_scope,
    )

    zone = {
        "scope": tree.scope,
        "region_code": tree.region_code or "",
        "activation_map_id": tree.activation_map_id,
    }
    point = point_par_defaut_scope(tree.scope, tree.region_code or "")
    if pc.scope != SCOPE_NATIONAL and tree.scope == SCOPE_NATIONAL:
        activation = None
        if pc.scope == SCOPE_ZAR:
            activation = (
                DecisionTree.objects.filter(
                    status=DecisionTree.STATUS_ACTIVE,
                    scope=SCOPE_ZAR,
                    region_code=pc.region_code,
                )
                .values_list("activation_map_id", flat=True)
                .first()
            )
        zone = {
            "scope": pc.scope,
            "region_code": pc.region_code,
            "activation_map_id": activation,
        }
        point = point_par_defaut_scope(pc.scope, pc.region_code)
    etapes = [
        (
            situation["chemin_ids"],
            (situation["parent"] or {}).get("champ"),
            situation["valeur"],
        )
    ] + list(reversed(situation["renvois"]))
    params = {}
    try:
        for chemin, champ, valeur in etapes:
            leaf_branch = (champ, valeur) if champ and valeur is not None else None
            params.update(
                compute_simulator_params(
                    tree.contenu,
                    tuple(chemin),
                    leaf_branch=leaf_branch,
                    point_override=point,
                    zone_arbre=zone,
                )
            )
    except Exception:  # noqa: BLE001 - un lien d'apercu ne doit pas casser la fiche
        return ""
    return build_preview_url(None, params)


def feuilles_ou_apparait(pc) -> list[dict]:
    """Pour chaque arbre actif concerne, les feuilles sur lesquelles `pc`
    s'affiche. Retourne [{arbre, feuilles: [{libelles, regle_id, type, codes,
    citee, via_renvoi, url_editeur, url_simulateur}]}], arbres sans feuille
    omis."""
    from envergo.nitrates.models import DecisionTree

    ref = referentiel_pc()
    resultat = []
    arbres = DecisionTree.objects.filter(status=DecisionTree.STATUS_ACTIVE).order_by(
        "weight", "region_code", "pk"
    )
    nationaux = {t.scope: t for t in arbres if t.scope == SCOPE_NATIONAL}
    for tree in arbres:
        geo = _geo(pc, tree)
        if geo is None:
            continue
        region, en_zar = geo
        feuilles = []
        cibles = nationaux if tree.scope != SCOPE_NATIONAL else None
        for situation in situations(tree.contenu, cibles):
            # Prescriptions de la regle, puis celles limitees a une periode
            # (#729) : resolues groupe par groupe, comme le moteur.
            groupes = [situation["codes"]] + situation.get("codes_periodes", [])
            codes = []
            affichees = []
            for groupe in groupes:
                codes += [c for c in groupe if c not in codes]
                affichees += resoudre_codes_prescription(groupe, ref, region, en_zar)
            if not codes:
                continue
            if pc.identifiant not in affichees:
                continue
            regle = situation["regle"]
            ou = situation["arbre"] or tree
            feuilles.append(
                {
                    "libelles": situation["libelles"],
                    "regle_id": regle.get("id"),
                    "type": regle.get("type", ""),
                    "codes": codes,
                    "citee": pc.identifiant in codes,
                    "via_renvoi": situation["via_renvoi"],
                    "arbre_feuille": ou if situation["arbre"] else None,
                    "url_editeur": url_editeur(
                        ou.pk, situation["chemin_ids"], regle.get("id")
                    ),
                    "url_simulateur": _url_simulateur(pc, ou, situation),
                }
            )
        if feuilles:
            resultat.append({"arbre": tree, "feuilles": feuilles})
    return resultat

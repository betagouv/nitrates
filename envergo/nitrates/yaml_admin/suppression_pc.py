"""Supprimer une PC sans laisser de référence vide dans les arbres (#715).

Une PC est citée par identifiant dans le contenu des arbres :
  - `code_prescription` d'une règle (chaîne ou liste) ;
  - `parametres.code_prescription` d'une règle (composant calculatrice) ;
  - `code_prescription` d'une période de la règle (#729, #755) ;
  - `patch.code_prescription` d'un renvoi (remplacement `pcX -> pcY`).

Avant la suppression, la page de confirmation liste chaque arbre et chaque
feuille touchés ; à la suppression, la PC est retirée de ces arbres, avec une
révision par arbre (annulable depuis l'historique de l'éditeur).

Arbres concernés : actifs et brouillons. Les archives restent telles quelles
(historique).
"""

from envergo.nitrates.yaml_admin.usages_pc import url_editeur
from envergo.nitrates.yaml_tree.parcours import normaliser_codes_prescription


def _arbres_vivants():
    from envergo.nitrates.models import DecisionTree

    return DecisionTree.objects.exclude(status=DecisionTree.STATUS_ARCHIVE).order_by(
        "status", "weight", "region_code", "pk"
    )


def _retirer_de_codes(valeur, ident):
    """(nouvelle valeur ou None si plus rien, modifie ?)."""
    codes = normaliser_codes_prescription(valeur)
    if ident not in codes:
        return valeur, False
    restants = [c for c in codes if c != ident]
    if not restants:
        return None, True
    if isinstance(valeur, (list, tuple)):
        return restants, True
    return restants[0] if len(restants) == 1 else restants, True


def _parcourir(noeud, chemin, visite):
    """Appelle visite(kind, porteur, chemin, branche, noeud) sur chaque regle
    et chaque branche a patch de l'arbre."""
    if not isinstance(noeud, dict):
        return
    ici = chemin + (noeud.get("id"),)
    for branche in noeud.get("branches") or []:
        if not isinstance(branche, dict):
            continue
        patch = branche.get("patch")
        if isinstance(patch, dict) and (
            isinstance(patch.get("code_prescription"), dict)
            or isinstance(patch.get("ajouter_code_prescription"), list)
            or isinstance(patch.get("retirer_code_prescription"), list)
        ):
            visite("patch", patch, ici, branche, noeud)
        if isinstance(branche.get("regle"), dict):
            visite("regle", branche["regle"], ici, branche, noeud)
        if isinstance(branche.get("noeud"), dict):
            _parcourir(branche["noeud"], ici, visite)


def _racine(contenu):
    return ((contenu or {}).get("arbre") or {}).get("noeud")


def emplacements(contenu, ident) -> list[dict]:
    """Ou `ident` est cite dans un contenu d'arbre. Chaque emplacement :
    {quoi, regle_id, chemin_ids, avant, apres}."""
    trouves = []

    def visite(kind, porteur, chemin, branche, noeud):
        if kind == "regle":
            _, touche = _retirer_de_codes(porteur.get("code_prescription"), ident)
            if touche:
                trouves.append(
                    {
                        "quoi": "codes de la feuille",
                        "regle_id": porteur.get("id"),
                        "chemin_ids": chemin,
                        "avant": normaliser_codes_prescription(
                            porteur.get("code_prescription")
                        ),
                    }
                )
            for i, periode in enumerate(porteur.get("periodes") or [], start=1):
                if not isinstance(periode, dict):
                    continue
                _, touche = _retirer_de_codes(periode.get("code_prescription"), ident)
                if touche:
                    trouves.append(
                        {
                            "quoi": f"prescription de la période #{i}",
                            "regle_id": porteur.get("id"),
                            "chemin_ids": chemin,
                            "avant": normaliser_codes_prescription(
                                periode.get("code_prescription")
                            ),
                        }
                    )
            params = porteur.get("parametres")
            if isinstance(params, dict):
                _, touche = _retirer_de_codes(params.get("code_prescription"), ident)
                if touche:
                    trouves.append(
                        {
                            "quoi": "paramètres de la calculatrice",
                            "regle_id": porteur.get("id"),
                            "chemin_ids": chemin,
                            "avant": normaliser_codes_prescription(
                                params.get("code_prescription")
                            ),
                        }
                    )
        else:
            if ident in (porteur.get("ajouter_code_prescription") or []):
                trouves.append(
                    {
                        "quoi": "ajout d'un renvoi",
                        "regle_id": None,
                        "branche": branche.get("valeur"),
                        "chemin_ids": chemin,
                        "avant": [f"+ {ident}"],
                        "note": "",
                    }
                )
            if ident in (porteur.get("retirer_code_prescription") or []):
                trouves.append(
                    {
                        "quoi": "retrait d'un renvoi",
                        "regle_id": None,
                        "branche": branche.get("valeur"),
                        "chemin_ids": chemin,
                        "avant": [f"- {ident}"],
                        "note": "",
                    }
                )
            remap = porteur.get("code_prescription") or {}
            paires = [(s, d) for s, d in remap.items() if ident in (s, d)]
            if paires:
                trouves.append(
                    {
                        "quoi": "remplacement d'un renvoi",
                        "regle_id": None,
                        "branche": branche.get("valeur"),
                        "chemin_ids": chemin,
                        "avant": [f"{s} → {d}" for s, d in paires],
                        # Remplacement vers la PC supprimee : sans lui, la
                        # feuille atteinte affiche de nouveau le code d'origine.
                        "note": ", ".join(
                            f"la feuille atteinte affichera de nouveau {s}"
                            for s, d in paires
                            if d == ident
                        ),
                    }
                )

    _parcourir(_racine(contenu), (), visite)
    return trouves


def retirer(contenu, ident) -> int:
    """Retire `ident` du contenu (mutation en place). Renvoie le nombre
    d'emplacements modifies."""
    compte = 0

    def visite(kind, porteur, chemin, branche, noeud):
        nonlocal compte
        if kind == "regle":
            nouveau, touche = _retirer_de_codes(porteur.get("code_prescription"), ident)
            if touche:
                compte += 1
                if nouveau is None:
                    porteur.pop("code_prescription", None)
                else:
                    porteur["code_prescription"] = nouveau
            for periode in porteur.get("periodes") or []:
                if not isinstance(periode, dict):
                    continue
                nouveau, touche = _retirer_de_codes(
                    periode.get("code_prescription"), ident
                )
                if touche:
                    compte += 1
                    if nouveau is None:
                        periode.pop("code_prescription", None)
                        # sans prescription, le mode d'affichage n'a plus d'objet
                        periode.pop("affichage_prescription", None)
                    else:
                        periode["code_prescription"] = nouveau
            params = porteur.get("parametres")
            if isinstance(params, dict):
                nouveau, touche = _retirer_de_codes(
                    params.get("code_prescription"), ident
                )
                if touche:
                    compte += 1
                    if nouveau is None:
                        params.pop("code_prescription", None)
                    else:
                        params["code_prescription"] = nouveau
        else:
            ajouts = porteur.get("ajouter_code_prescription") or []
            if ident in ajouts:
                ajouts.remove(ident)
                compte += 1
                if not ajouts:
                    porteur.pop("ajouter_code_prescription", None)
            retraits = porteur.get("retirer_code_prescription") or []
            if ident in retraits:
                retraits.remove(ident)
                compte += 1
                if not retraits:
                    porteur.pop("retirer_code_prescription", None)
            remap = porteur.get("code_prescription") or {}
            for src in [s for s, d in remap.items() if ident in (s, d)]:
                del remap[src]
                compte += 1
            if not remap:
                porteur.pop("code_prescription", None)
            if not porteur:
                branche.pop("patch", None)

    _parcourir(_racine(contenu), (), visite)
    return compte


def arbres_touches(ident) -> list[dict]:
    """Pour la page de confirmation : [{arbre, emplacements}] (avec le lien
    vers l'editeur deplie sur chaque feuille)."""
    from envergo.nitrates.yaml_admin.usages_pc import situations

    resultat = []
    for tree in _arbres_vivants():
        trouves = emplacements(tree.contenu, ident)
        if not trouves:
            continue
        libelles = {}
        for s in situations(tree.contenu):
            libelles.setdefault(s["regle"].get("id"), s["libelles"])
        for e in trouves:
            e["libelles"] = libelles.get(e["regle_id"], ())
            e["url_editeur"] = (
                url_editeur(tree.pk, e["chemin_ids"][:-1], e["chemin_ids"][-1])
                if e["regle_id"] is None and e["chemin_ids"]
                else url_editeur(tree.pk, e["chemin_ids"], e["regle_id"])
            )
        resultat.append({"arbre": tree, "emplacements": trouves})
    return resultat


def nettoyer_arbres(ident, user=None) -> list:
    """Retire `ident` de tous les arbres actifs et brouillons, une revision
    par arbre. A appeler dans la transaction de la suppression."""
    from envergo.nitrates.models import DecisionTreeRevision
    from envergo.nitrates.yaml_admin.editor import _commit_mutation

    modifies = []
    for tree in _arbres_vivants():
        if not emplacements(tree.contenu, ident):
            continue
        _commit_mutation(
            tree,
            user,
            DecisionTreeRevision.ACTION_EDIT,
            target_path="",
            description=f"PC {ident} supprimée : retirée de l'arbre",
            mutate=lambda contenu: retirer(contenu, ident),
            summary="",
        )
        modifies.append(tree)
    return modifies

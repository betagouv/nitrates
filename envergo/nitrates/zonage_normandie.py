"""Zonages du PAR 7 Normandie resolus par code INSEE.

Arrete prefectoral regional n° 25-030 du 21/03/2025 (PAR 7 Normandie, en
vigueur au 01/09/2025). Deux zonages servent a la mesure 1 :

1. Sous-zonage des bassins versants de la Selune et du Couesnon (art. 3-I 1°,
   annexe 2) : allongement des periodes d'interdiction des types II et III sur
   les cultures principales recoltees l'annee suivante et sur colza. L'annexe 2
   liste 56 communes, toutes dans la Manche, marquees (s) Selune et/ou (c)
   Couesnon. Le regime est le meme pour les deux bassins : un seul zonage.

   Source : `assets/zones_selune_couesnon_normandie.csv`
   (code_insee,nom_commune,bassin). Les communes sont celles de l'annexe 2,
   appariees au code officiel geographique (noms de 2025).

2. Territoires des petites regions agricoles « Est » et « Ouest » (art. 2-IV,
   annexe 1) : les mesures propres aux zones d'actions renforcees (art. 4-II 2°
   et 3°) dependent du territoire de la parcelle.

     Est   : Eure et Seine-Maritime en entier ; Calvados : Bessin, Pays d'Auge,
             Plaine de Caen et de Falaise ; Orne : Merlerault, Perche ornais,
             Pays d'Ouche, Pays d'Auge, Plaines d'Alencon et d'Argentan.
     Ouest : Manche en entier ; Calvados : Bocage ; Orne : Bocage ornais.

   Source : `assets/territoires_normandie.csv`
   (territoire,code_departement,code_insee,nom_commune,portee). Une regle
   `portee=departement` vaut pour tout le departement (27, 76, 50) ; une regle
   `portee=commune` vaut pour le code INSEE exact (Calvados et Orne, une ligne
   par commune, les deux territoires listes explicitement). Les communes du
   Calvados et de l'Orne sont rattachees par croisement de leur contour avec la
   couche de la DREAL Normandie « Petite region agricole Est Ouest 7PAR »
   (drealnorm_r_agricole_s_r28, champ cat_7par). Deux communes nouvelles sont a
   cheval sur les deux territoires et rattachees au territoire majoritaire en
   surface : Mortree (61294, 73 % Est) et Cesny-les-Sources (14150, 89 % Est).

Comme `zonage_zones_est` et `zonage_zones_mais_bretagne` : pas de PostGIS, pas
de base. Resolution sur le code INSEE pousse par le front apres geocodage
inverse. Sans code INSEE, la commune n'est dans aucun zonage.

Ces fonctions ne disent rien de la zone vulnerable ni de la ZAR : ces
conditions sont portees en amont par les arbres (activation du PAR en zone
vulnerable, de l'arbre ZAR par sa couche).
"""

import csv
from functools import lru_cache
from pathlib import Path

_ASSETS = Path(__file__).parent / "assets"
_CSV_SELUNE_COUESNON = _ASSETS / "zones_selune_couesnon_normandie.csv"
_CSV_TERRITOIRES = _ASSETS / "territoires_normandie.csv"

TERRITOIRES = ("est", "ouest")


@lru_cache(maxsize=1)
def _communes_selune_couesnon() -> dict[str, str]:
    """{code_insee: bassin}. Vide si le CSV est absent."""
    if not _CSV_SELUNE_COUESNON.exists():
        return {}
    with open(_CSV_SELUNE_COUESNON, encoding="utf-8") as f:
        return {
            row["code_insee"].strip(): (row.get("bassin") or "").strip()
            for row in csv.DictReader(f)
            if (row.get("code_insee") or "").strip()
        }


@lru_cache(maxsize=1)
def _territoires() -> dict[str, dict]:
    """{"communes": {code_insee: territoire}, "departements": {dep: territoire}}.

    Vide si le CSV est absent : aucune commune n'est alors rattachee."""
    out: dict[str, dict] = {"communes": {}, "departements": {}}
    if not _CSV_TERRITOIRES.exists():
        return out
    with open(_CSV_TERRITOIRES, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            territoire = (row.get("territoire") or "").strip()
            if territoire not in TERRITOIRES:
                continue
            if (row.get("portee") or "").strip() == "departement":
                dep = (row.get("code_departement") or "").strip()
                if dep:
                    out["departements"][dep] = territoire
            else:
                code = (row.get("code_insee") or "").strip()
                if code:
                    out["communes"][code] = territoire
    return out


def est_zone_selune_couesnon_normandie(code_insee: str | None) -> bool:
    """True si la commune est dans le sous-zonage Selune / Couesnon (annexe 2).

    False pour un code vide ou inconnu."""
    if not code_insee:
        return False
    return str(code_insee).strip() in _communes_selune_couesnon()


def territoire_normandie(code_insee: str | None) -> str | None:
    """`est` / `ouest` pour une commune normande, None ailleurs (ou sans code).

    La commune listee l'emporte sur la regle de departement."""
    if not code_insee:
        return None
    code = str(code_insee).strip()
    data = _territoires()
    if code in data["communes"]:
        return data["communes"][code]
    return data["departements"].get(code[:2])

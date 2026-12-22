"""Export des cartes SIG (geodata Map / Zone) en GeoPackage.

Sert a recouper dans QGIS la couche servie par le simulateur avec la couche
officielle (ZV, ZAR...). Les geometries sont exportees telles qu'en base, sans
simplification, en WGS 84 (EPSG:4326, comme stockees).

ogr2ogr (GDAL, paquet gdal-bin de l'Aptfile) lit directement PostGIS et ecrit
le GeoPackage : les geometries ne passent pas par Python (une zone ZV peut
compter 2 millions de points).
"""

import os
import re
import shutil
import subprocess
import tempfile

from django.db import connection
from django.utils.text import slugify

# Colonnes ajoutees par l'export : un attribut du meme nom est prefixe.
COLONNES_EXPORT = ("zone_id", "surface_km2", "geom")
TYPES_SQL = {"number": "double precision", "boolean": "boolean"}
DELAI_OGR2OGR = 300  # secondes


class ExportImpossible(Exception):
    pass


def nom_fichier(carte):
    """« ZV nitrates — national » 2026.2 -> zv_nitrates_national_2026_2."""
    texte = f"{carte.name} {carte.version or ''}".replace(".", "_")
    return slugify(texte).replace("-", "_") or f"carte_{carte.pk}"


def nom_couche(carte):
    return f"carte_{carte.pk}_{nom_fichier(carte)}"[:63]


def _litteral(texte):
    return "'" + str(texte).replace("'", "''") + "'"


def _identifiant(texte):
    return '"' + str(texte).replace('"', '""') + '"'


def colonnes_attributs(carte_id):
    """[(cle, type SQL)] des attributs des zones de la carte.

    Une cle dont toutes les valeurs sont des nombres (ou des booleens) garde
    ce type, sinon elle est exportee en texte."""
    with connection.cursor() as cur:
        cur.execute(
            """
            SELECT a.key, array_agg(DISTINCT jsonb_typeof(a.value))
            FROM geodata_zone z,
                 jsonb_each(CASE WHEN jsonb_typeof(z.attributes) = 'object'
                                 THEN z.attributes ELSE '{}'::jsonb END) a
            WHERE z.map_id = %s
            GROUP BY a.key ORDER BY min(z.id), a.key
            """,
            [carte_id],
        )
        lignes = cur.fetchall()
    colonnes = []
    for cle, types in lignes:
        types = set(types) - {"null"}
        type_sql = TYPES_SQL.get(types.pop()) if len(types) == 1 else None
        colonnes.append((cle, type_sql or "text"))
    return colonnes


def requete_carte(carte_id):
    """Requete SQL d'une carte : une ligne par zone, un attribut par colonne."""
    # Surface calculee sur l'ellipsoide (colonne geography) : le champ area
    # n'est pas rempli par tous les imports.
    champs = [
        "z.id AS zone_id",
        "round((ST_Area(z.geometry) / 1e6)::numeric, 3) AS surface_km2",
    ]
    pris = set(COLONNES_EXPORT)
    for cle, type_sql in colonnes_attributs(carte_id):
        nom = cle if cle.lower() not in pris else f"attr_{cle}"
        pris.add(nom.lower())
        valeur = f"(z.attributes ->> {_litteral(cle)})"
        if type_sql != "text":
            valeur = f"{valeur}::{type_sql}"
        champs.append(f"{valeur} AS {_identifiant(nom)}")
    champs.append("z.geometry::geometry AS geom")
    return (
        "SELECT " + ", ".join(champs) + " FROM geodata_zone z "
        f"WHERE z.map_id = {int(carte_id)} ORDER BY z.id"
    )


def _env_postgres():
    """Connexion libpq par variables d'environnement : le mot de passe ne
    passe pas sur la ligne de commande."""
    reglages = connection.settings_dict
    env = dict(os.environ)
    correspondances = {
        "PGHOST": reglages.get("HOST"),
        "PGPORT": reglages.get("PORT"),
        "PGUSER": reglages.get("USER"),
        "PGPASSWORD": reglages.get("PASSWORD"),
        "PGDATABASE": reglages.get("NAME"),
        "PGSSLMODE": (reglages.get("OPTIONS") or {}).get("sslmode"),
    }
    env.update({k: str(v) for k, v in correspondances.items() if v})
    return env


def exporter(cartes, chemin):
    """Ecrit les cartes dans le GeoPackage `chemin`, une couche par carte."""
    ogr2ogr = shutil.which("ogr2ogr")
    if not ogr2ogr:
        raise ExportImpossible("ogr2ogr (GDAL) est introuvable sur le serveur.")
    env = _env_postgres()
    for i, carte in enumerate(cartes):
        description = re.sub(r"\s+", " ", carte.display_name or carte.name)
        commande = [
            ogr2ogr,
            "-f",
            "GPKG",
            chemin,
            "PG:tables=geodata_zone",
            "-sql",
            requete_carte(carte.pk),
            "-nln",
            nom_couche(carte),
            "-nlt",
            "MULTIPOLYGON",
            "-a_srs",
            "EPSG:4326",
            "-lco",
            f"DESCRIPTION={description}",
        ]
        if i:
            commande.insert(1, "-update")
        resultat = subprocess.run(
            commande, env=env, capture_output=True, text=True, timeout=DELAI_OGR2OGR
        )
        if resultat.returncode != 0:
            raise ExportImpossible(
                f"ogr2ogr a échoué sur la carte {carte.pk} : "
                + (resultat.stderr or resultat.stdout).strip()[-500:]
            )


def fichier_gpkg(cartes):
    """Ouvre en lecture un GeoPackage temporaire des cartes.

    Le fichier est supprime du disque des l'ouverture : il disparait quand
    la reponse le referme."""
    dossier = tempfile.mkdtemp(prefix="export_sig_")
    try:
        chemin = os.path.join(dossier, "export.gpkg")
        exporter(cartes, chemin)
        return open(chemin, "rb")
    finally:
        shutil.rmtree(dossier, ignore_errors=True)

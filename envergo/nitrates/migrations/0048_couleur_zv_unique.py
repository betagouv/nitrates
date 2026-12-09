"""Une seule couleur pour toutes les zones vulnérables (carte #707).

Retour métier du 09/12/2026 : une couleur par bassin donne à l'utilisateur
une information dont il n'a pas besoin. Toutes les ZV passent dans l'orange
déjà utilisé pour Adour-Garonne. Il reste distinct du rouge des ZAR, qui
s'affichent au-dessus avec un remplissage bien plus opaque.

Les lignes par bassin sont conservées (et non supprimées au profit de la
seule clé « * ») : on peut toujours redonner une couleur à un bassin dans
l'admin. Le nom du bassin reste dans l'info-bulle de la carte.

Écrase volontairement les couleurs retouchées dans l'admin (le blanc cassé
essayé sur staging, notamment). Le retour arrière remet la palette de la
migration 0038.
"""

from django.db import migrations

ZV = "zv_nitrates"
ORANGE_ZV = "#ff6d00"

# Palette de 0038, pour le retour arrière.
PALETTE_0038 = {
    "FRA": "#00b0ff",
    "FRB2": "#00b0ff",
    "FRB1-FRC": "#7c4dff",
    "FRB1": "#7c4dff",
    "FRC": "#7c4dff",
    "FRH": "#ffd600",
    "FRD": "#00c853",
    "FRG": "#f50057",
    "FRF": "#ff6d00",
    "*": "#a06fc7",
}


def tout_en_orange(apps, schema_editor):
    CouleurZone = apps.get_model("nitrates", "CouleurZone")
    CouleurZone.objects.filter(map_type=ZV).update(couleur=ORANGE_ZV)
    # La clé par défaut couvre un bassin qui n'aurait pas de ligne dédiée.
    CouleurZone.objects.get_or_create(
        map_type=ZV,
        cle="*",
        defaults={"libelle": "Bassin non répertorié", "couleur": ORANGE_ZV},
    )


def palette_par_bassin(apps, schema_editor):
    CouleurZone = apps.get_model("nitrates", "CouleurZone")
    for cle, couleur in PALETTE_0038.items():
        CouleurZone.objects.filter(map_type=ZV, cle=cle).update(couleur=couleur)


class Migration(migrations.Migration):

    dependencies = [
        ("nitrates", "0047_mesure_usage_encart_avis"),
    ]

    operations = [
        migrations.RunPython(tout_en_orange, palette_par_bassin),
    ]

"""Zones vulnérables en rouge clair #f95c5e (carte #725).

Retour de la designeuse du 09/12/2026 sur l'orange de la migration 0048 :
un rouge plus clair, de la même famille que le rouge des ZAR, qui restent
au-dessus avec un remplissage bien plus opaque.

Même principe que 0048 : toutes les lignes ZV prennent la couleur, la clé
« * » couvre un bassin sans ligne dédiée. Le retour arrière remet l'orange.
"""

from django.db import migrations

ZV = "zv_nitrates"
ROUGE_CLAIR_ZV = "#f95c5e"
ORANGE_ZV = "#ff6d00"


def _tout_en(couleur):
    def appliquer(apps, schema_editor):
        CouleurZone = apps.get_model("nitrates", "CouleurZone")
        CouleurZone.objects.filter(map_type=ZV).update(couleur=couleur)
        CouleurZone.objects.get_or_create(
            map_type=ZV,
            cle="*",
            defaults={"libelle": "Bassin non répertorié", "couleur": couleur},
        )

    return appliquer


class Migration(migrations.Migration):

    dependencies = [
        ("nitrates", "0048_couleur_zv_unique"),
    ]

    operations = [
        migrations.RunPython(_tout_en(ROUGE_CLAIR_ZV), _tout_en(ORANGE_ZV)),
    ]

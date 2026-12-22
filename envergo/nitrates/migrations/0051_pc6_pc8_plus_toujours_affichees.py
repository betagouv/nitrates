"""pc6 et pc8 ne sont plus « toujours affichées » (carte #750).

Les deux PC étaient cochées depuis le seed d'origine, sans conséquence : la
case n'était lue nulle part. Maintenant qu'elle rend la PC sous le calendrier,
les laisser cochées sortirait du tiroir, sur une trentaine de feuilles, deux
textes qui décrivent les conditions d'une période (fertirrigation du 1er
juillet au 31 août, effluents peu chargés). On les décoche pour que le
correctif ne change rien à l'affichage existant ; la case se coche ensuite au
cas par cas dans l'admin.

Leurs déclinaisons régionales (pc6_bzh, pc6_hdf...) sont décochées aussi : les
commandes de provisionnement recopiaient le drapeau de la PC de base.

Pas de retour arrière : l'ancien état n'avait aucun effet.
"""

from django.db import migrations

PC_DU_SEED = ("pc6", "pc8")


def decocher(apps, schema_editor):
    CodePrescription = apps.get_model("nitrates", "CodePrescription")
    CodePrescription.objects.filter(
        identifiant__in=PC_DU_SEED, toujours_affiche=True
    ).update(toujours_affiche=False)
    CodePrescription.objects.filter(
        variante_de__identifiant__in=PC_DU_SEED, toujours_affiche=True
    ).update(toujours_affiche=False)


class Migration(migrations.Migration):

    dependencies = [
        ("nitrates", "0050_codeprescription_toujours_affiche_help_text"),
    ]

    operations = [
        migrations.RunPython(decocher, migrations.RunPython.noop),
    ]

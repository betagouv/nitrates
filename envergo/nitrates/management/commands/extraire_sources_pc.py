"""Remplit les sources réglementaires structurées des PC (#700) depuis la
section « Référence » rédigée dans leurs blocs.

Même logique que la migration 0046, rejouable à tout moment : utile pour les
PC créées après la migration par du code qui ne connaît pas encore le champ
(provisionnement d'une autre branche, copie depuis un autre environnement).

Par défaut : simulation (rien n'est écrit). `--appliquer` pour écrire.
Ne touche jamais aux blocs, ni aux PC qui ont déjà des sources.
"""

from django.core.management.base import BaseCommand

from envergo.nitrates.historique import contexte_revision
from envergo.nitrates.models import CodePrescription, RevisionContenu
from envergo.nitrates.sources_pc import citation_texte, extraire_sources_legacy


class Command(BaseCommand):
    help = "Extrait les sources réglementaires des PC depuis leur section Référence"

    def add_arguments(self, parser):
        parser.add_argument("--appliquer", action="store_true")

    def handle(self, *args, appliquer=False, **options):
        n = 0
        with contexte_revision(
            origine=RevisionContenu.ORIGINE_COMMANDE,
            source="extraire_sources_pc",
            motif="#700 : sources réglementaires extraites de la section Référence.",
        ):
            for pc in CodePrescription.objects.order_by("identifiant"):
                if pc.sources_reglementaires:
                    continue
                sources = extraire_sources_legacy(pc.blocs)
                if not sources:
                    continue
                n += 1
                self.stdout.write(f"{pc.identifiant} : {citation_texte(sources)}")
                if appliquer:
                    pc.sources_reglementaires = sources
                    pc.save()
        verbe = "mise(s) à jour" if appliquer else "à mettre à jour (simulation)"
        self.stdout.write(self.style.SUCCESS(f"{n} PC {verbe}."))

"""Purge les mesures d'usage plus vieilles que NITRATES_KPI_RETENTION_JOURS (#640)."""

from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from envergo.nitrates.models_usage import MesureUsage


class Command(BaseCommand):
    help = "Supprime les mesures d'usage au-dela de la duree de conservation."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, dry_run=False, **options):
        limite = timezone.now() - timedelta(days=settings.NITRATES_KPI_RETENTION_JOURS)
        qs = MesureUsage.objects.filter(quand__lt=limite)
        if dry_run:
            self.stdout.write(
                f"{qs.count()} mesures a purger (avant {limite:%Y-%m-%d})"
            )
            return
        nb, _ = qs.delete()
        self.stdout.write(f"{nb} mesures purgees (avant {limite:%Y-%m-%d})")

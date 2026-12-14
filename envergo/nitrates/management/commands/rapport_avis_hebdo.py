"""Rapport hebdo des avis du simulateur (#723) : notes moyennes, commentaires.

Envoye le lundi matin pour la semaine precedente (lundi a dimanche, heure de
Paris), par email et/ou sur Tchap selon DJANGO_NITRATES_NOTIF_HEBDO_EMAIL et
DJANGO_NITRATES_NOTIF_HEBDO_TCHAP.

Le Scheduler Scalingo lance la commande a plusieurs heures UTC et
`--heure-paris 9` ne garde que le passage de 9 h a Paris : l'heure d'envoi ne
bouge pas au changement d'heure.

Usage :
    python manage.py rapport_avis_hebdo --dry-run
    python manage.py rapport_avis_hebdo --semaine 2026-12-07 --dry-run
    python manage.py rapport_avis_hebdo --heure-paris 9
"""

from datetime import date

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from envergo.nitrates.notifications import (
    debut_semaine,
    envoyer_hebdo,
    message_hebdo,
    rapport_hebdo,
    semaine_precedente,
)


class Command(BaseCommand):
    help = "Envoie le rapport hebdo des avis (email et/ou Tchap, selon les flags)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Affiche le rapport sans rien envoyer.",
        )
        parser.add_argument(
            "--semaine",
            metavar="AAAA-MM-JJ",
            help="Lundi de la semaine a rapporter (defaut : semaine precedente).",
        )
        parser.add_argument(
            "--heure-paris",
            type=int,
            metavar="H",
            help="Ne fait rien s'il n'est pas H heures a Paris (cron multi-UTC).",
        )

    def handle(self, *args, dry_run=False, semaine=None, heure_paris=None, **opts):
        if heure_paris is not None and timezone.localtime().hour != heure_paris:
            return

        if semaine:
            try:
                lundi = date.fromisoformat(semaine)
            except ValueError as exc:
                raise CommandError(f"Date invalide : {semaine}") from exc
            if lundi.weekday() != 0:
                raise CommandError(f"{semaine} n'est pas un lundi")
            debut, fin = debut_semaine(lundi)
        else:
            debut, fin = semaine_precedente()

        rapport = rapport_hebdo(debut, fin)
        if dry_run:
            sujet, texte, _ = message_hebdo(rapport)
            self.stdout.write(f"Sujet : {sujet}\n\n{texte}")
            return

        email = settings.NITRATES_NOTIF_HEBDO_EMAIL
        tchap = settings.NITRATES_NOTIF_HEBDO_TCHAP
        if not (email or tchap):
            self.stdout.write("Rapport hebdo coupe (aucun flag actif)")
            return
        resultats = envoyer_hebdo(rapport, email, tchap)
        self.stdout.write(
            "Rapport hebdo : "
            + ", ".join(f"{c} {'ok' if ok else 'echec'}" for c, ok in resultats.items())
        )
        if not all(resultats.values()):
            raise CommandError("Rapport hebdo : au moins un envoi en echec")

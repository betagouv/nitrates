"""Repère et purge les retours utilisateurs issus d'attaques (#645).

Réutilise le détecteur de la vue POST /api/retour/ (retour_validation.py) sur
le type, le commentaire, l'email, le code région et le contexte de chaque
ligne. Un email sur un bug n'est pas suspect en soi (autorisé avec
consentement).

Par défaut : simulation (rien n'est supprimé), liste des lignes repérées.

Usage :
    python manage.py purger_retours_attaque
    python manage.py purger_retours_attaque --export /tmp/retours_attaque.json
    python manage.py purger_retours_attaque --export /tmp/retours_attaque.json --appliquer

`--appliquer` exige `--export` : l'archive est écrite avant la suppression.
"""

import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction

from envergo.nitrates.models_retour import RetourUtilisateur
from envergo.nitrates.retour_validation import detecter_injection

CHAMPS = ("type", "commentaire", "email", "region_code", "contexte")


def motif_attaque(retour):
    """(famille, champ, extrait) si la ligne relève d'une attaque, sinon None."""
    for champ in CHAMPS:
        trouve = detecter_injection(getattr(retour, champ), champ)
        if trouve:
            return trouve
    return None


class Command(BaseCommand):
    help = (
        "Repère les retours utilisateurs d'attaque (XSS, SSTI, SQLi...) ; "
        "simulation par défaut, --appliquer pour supprimer après --export."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Simulation (comportement par défaut, rien n'est supprimé).",
        )
        parser.add_argument(
            "--appliquer",
            action="store_true",
            help="Supprime réellement les lignes repérées (exige --export).",
        )
        parser.add_argument(
            "--export",
            metavar="FICHIER_JSON",
            help="Écrit les lignes repérées (tous champs + motif) dans ce fichier.",
        )

    def handle(self, *args, **options):
        appliquer = options["appliquer"] and not options["dry_run"]
        export = options.get("export")
        if appliquer and not export:
            raise CommandError("--appliquer exige --export (archive avant purge).")

        reperes = []
        total = 0
        for retour in RetourUtilisateur.objects.order_by("cree_le").iterator():
            total += 1
            motif = motif_attaque(retour)
            if motif:
                reperes.append((retour, motif))

        for retour, (famille, champ, extrait) in reperes:
            self.stdout.write(
                f"#{retour.pk} {retour.type} {retour.cree_le:%Y-%m-%d %H:%M} "
                f"{famille} ({champ}) {extrait!r}"
            )
        self.stdout.write(f"{len(reperes)} retour(s) d'attaque sur {total}.")

        if export:
            lignes = [
                {
                    "id": r.pk,
                    "type": r.type,
                    "note": r.note,
                    "commentaire": r.commentaire,
                    "email": r.email,
                    "consentement_email": r.consentement_email,
                    "region_code": r.region_code,
                    "contexte": r.contexte,
                    "cree_le": r.cree_le,
                    "motif": {"famille": f, "champ": c, "extrait": e},
                }
                for r, (f, c, e) in reperes
            ]
            Path(export).write_text(
                json.dumps(lignes, cls=DjangoJSONEncoder, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            self.stdout.write(f"Export : {export} ({len(lignes)} ligne(s)).")

        if not appliquer:
            self.stdout.write("Simulation : rien n'a été supprimé (--appliquer).")
            return

        with transaction.atomic():
            supprimes, _ = RetourUtilisateur.objects.filter(
                pk__in=[r.pk for r, _ in reperes]
            ).delete()
        self.stdout.write(self.style.SUCCESS(f"{supprimes} retour(s) supprimé(s)."))

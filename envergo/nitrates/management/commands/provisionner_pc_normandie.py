"""Provisionne les PC du PAR 7 Normandie (arrêté n° 25-030 du 21/03/2025).

Source : `specs/pc_normandie.json` (un lien de référence + 4 PC, toutes en
scope region / region_code 28) :

  - pc_normandie_reliquats_couvert et pc_normandie_reliquats_luzerne : dispositif
    de surveillance des reliquats (art. 3-I 3° et 4°), PC autonomes que l'arbre
    région 28 AJOUTE par patch aux feuilles du PAN des 4 couverts d'interculture
    longue et de la luzerne ;
  - pc11_normandie : déclinaison de pc11 (colza, art. 2-VI et 3-I 5°) ;
  - pc_normandie_fractionnement (art. 3-II 2°, mesure 3) : fournie prête, mais
    aucun arbre ne la référence.

`pc_retirees` : PC d'une version précédente, supprimées si présentes.

Sans effet hors Normandie. Avec l'import des arbres en revue
`specs/arbres_en_revue/region_28.yaml` et `zar_28.yaml`, c'est ce qui allume
le PAR et le ZAR Normandie sur un environnement :

    python manage.py import_nitrates_zar --region normandie
    python manage.py provisionner_pc_normandie
    python manage.py import_decision_tree \
        envergo/nitrates/specs/arbres_en_revue/region_28.yaml \
        --scope region --region-code 28 --mode force-active --name "PAR Normandie"
    python manage.py import_decision_tree \
        envergo/nitrates/specs/arbres_en_revue/zar_28.yaml \
        --scope zar --region-code 28 --activation-map zar_par7_normandie \
        --mode force-active --name "ZAR Normandie"

Ni le déploiement de code, ni seed_referentiels, ni load_arbres_actifs (CI,
e2e) ne le font : le PAR Normandie ne pèse sur aucun autre environnement tant
qu'il est en revue.

Idempotent : une PC ou un lien existant n'est pas retouché (les juristes
peuvent les réécrire dans l'admin), sauf avec --maj.

Usage :
    python manage.py provisionner_pc_normandie --dry-run
    python manage.py provisionner_pc_normandie
    python manage.py provisionner_pc_normandie --maj

Idempotent sur les retraits aussi : une PC de `pc_retirees` absente est ignorée.
"""

import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from envergo.nitrates.models_referentiels import (
    CodePrescription,
    LienReference,
    NoteReglementaire,
)

SOURCE = "pc_normandie.json"
CHAMPS = (
    "scope",
    "region_code",
    "plafond",
    "mots_cles",
    "ordre_affichage",
    "sources_reglementaires",
    "blocs",
)


class Command(BaseCommand):
    help = "Crée les PC du PAR 7 Normandie (scope region 28)."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true")
        parser.add_argument(
            "--maj",
            action="store_true",
            help="Met aussi à jour les PC déjà présentes (écrase les retouches admin).",
        )

    def _pc(self, identifiant, pour):
        pc = CodePrescription.objects.filter(identifiant=identifiant).first()
        if pc is None:
            raise CommandError(f"{pour} : PC {identifiant} absente.")
        return pc

    @transaction.atomic
    def handle(self, *args, **options):
        chemin = Path(settings.NITRATES_SPECS_DIR) / SOURCE
        if not chemin.exists():
            raise CommandError(f"Source introuvable : {chemin}")
        data = json.loads(chemin.read_text(encoding="utf-8"))
        dry_run, maj = options["dry_run"], options["maj"]

        for lien in data.get("liens", []):
            existant = LienReference.objects.filter(
                identifiant=lien["identifiant"]
            ).first()
            if existant and not maj:
                self.stdout.write(f"  = lien {lien['identifiant']} (déjà présent)")
                continue
            if dry_run:
                self.stdout.write(
                    f"  {'~' if existant else '+'} lien {lien['identifiant']} (dry-run)"
                )
                continue
            LienReference.objects.update_or_create(
                identifiant=lien["identifiant"],
                defaults={k: lien[k] for k in ("url", "libelle", "description")},
            )
            self.stdout.write(
                f"  {'~' if existant else '+'} lien {lien['identifiant']}"
            )

        crees = mises_a_jour = inchangees = 0
        for pc in data["pc"]:
            identifiant = pc["identifiant"]
            existante = CodePrescription.objects.filter(identifiant=identifiant).first()
            if existante and not maj:
                inchangees += 1
                self.stdout.write(f"  = {identifiant} (déjà présente)")
                continue
            if dry_run:
                self.stdout.write(
                    f"  {'~' if existante else '+'} {identifiant} (dry-run)"
                )
                continue

            valeurs = {k: pc[k] for k in CHAMPS}
            valeurs["variante_de"] = (
                self._pc(pc["variante_de"], identifiant) if pc["variante_de"] else None
            )
            note = pc.get("note_reglementaire")
            valeurs["note_reglementaire"] = (
                NoteReglementaire.objects.filter(identifiant=note).first()
                if note
                else None
            )
            objet, _ = CodePrescription.objects.update_or_create(
                identifiant=identifiant, defaults=valeurs
            )
            objet.composants_fusion.set(
                [self._pc(c, identifiant) for c in pc.get("composants_fusion", [])]
            )
            if existante:
                mises_a_jour += 1
                self.stdout.write(f"  ~ {identifiant} mise à jour")
            else:
                crees += 1
                self.stdout.write(f"  + {identifiant} créée")

        retirees = 0
        for identifiant in data.get("pc_retirees", []):
            pc = CodePrescription.objects.filter(identifiant=identifiant).first()
            if pc is None:
                continue
            if dry_run:
                self.stdout.write(f"  - {identifiant} (dry-run)")
                continue
            pc.composants_fusion.clear()
            pc.delete()
            retirees += 1
            self.stdout.write(f"  - {identifiant} retirée")

        self.stdout.write(
            self.style.SUCCESS(
                f"PC Normandie : {crees} créée(s), {mises_a_jour} mise(s) à jour, "
                f"{retirees} retirée(s), "
                f"{inchangees} inchangée(s). Redémarrer le web (cache référentiels)."
            )
        )

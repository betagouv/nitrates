#!/bin/bash
# This script is ran by scalingo to start the application

# Interrupt the script on error
set -e

echo ">>> Starting the post_deploy hook"

python manage.py migrate

# Historique des PC et contenus riches : consigne les écritures passées sans
# trace depuis le dernier déploiement (update ciblé, SQL direct). Non bloquant.
python manage.py constater_historique_contenus || echo ">>> constater_historique_contenus en échec (non bloquant)"

if [ "$IS_REVIEW_APP" == "True" ]
then
  python manage.py deploy_environment $APP.$REGION_NAME.scalingo.io
else
  # Import idempotent des zones vulnerables nitrates (millesime courant,
  # archive DREAL sur le bucket SIG). Bloquant si le telechargement echoue.
  # Coupe sur dev, staging et prod (SKIP_NITRATES_ZV_IMPORT=1 dans l'IaC) :
  # un changement de millesime se joue a la main, avec controle avant
  # bascule (cf. runbook nitrates-iac, section ZV).
  if [ "$SKIP_NITRATES_ZV_IMPORT" == "1" ]; then
    echo ">>> SKIP_NITRATES_ZV_IMPORT=1, ZV import skipped (manual run required)"
  else
    echo ">>> Importing nitrates ZV (current vintage)"
    python manage.py import_nitrates_zv
  fi

  # Import idempotent des departements ADMIN EXPRESS.
  # Default : URL stable IGN (data.geopf.fr, .7z 250 Mo metropole).
  # Pour debloquer ponctuellement (IGN down, mirror prive) :
  # SKIP_NITRATES_DEPARTMENTS_IMPORT=1 (puis import manuel via --file).
  if [ "$SKIP_NITRATES_DEPARTMENTS_IMPORT" == "1" ]; then
    echo ">>> SKIP_NITRATES_DEPARTMENTS_IMPORT=1, departments import skipped (manual run required)"
  else
    echo ">>> Importing nitrates departments from IGN ADMIN EXPRESS"
    if [ -n "$DJANGO_NITRATES_DEPARTMENTS_URL" ]; then
      python manage.py import_nitrates_departments --url "$DJANGO_NITRATES_DEPARTMENTS_URL"
    else
      python manage.py import_nitrates_departments
    fi
  fi
fi


echo ">>> Leaving the post_deploy hook"

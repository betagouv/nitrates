#!/usr/bin/env bash
# Construit la roue de django-rempart (carte #641) dans vendor/.
#
# Rempart vit dans un dépôt PRIVÉ (betagouv/django-rempart) : pip ne peut pas
# l'installer depuis GitHub sur Scalingo ni dans la CI de ce dépôt public. On
# construit donc la roue à partir du commit épinglé dans
# requirements/rempart.ref, et requirements/rempart.txt l'installe depuis
# vendor/ (ignoré par git). Les scripts de déploiement ajoutent la roue à
# l'archive envoyée à Scalingo.
#
# Usage : bin/rempart_wheel.sh [SHA_NITRATES]
#   Sans argument : lit rempart.ref et rempart.txt dans l'arbre de travail.
#   Avec un SHA   : les lit à ce commit (déploiement ou rollback d'une ref).
#   Ne fait rien si ce commit n'embarque pas Rempart (rollback ancien).
#
# Source du dépôt Rempart, par ordre de priorité :
#   - REMPART_SRC : un checkout déjà au bon commit (vérifié) ;
#   - REMPART_DEPLOY_KEY : clé SSH en lecture seule (secret GitHub Actions,
#     clé de déploiement du dépôt Rempart) ;
#   - ../django-rempart s'il existe (poste de dev) ;
#   - sinon https://github.com/betagouv/django-rempart.git (identifiants git
#     du poste, gh auth par exemple).
#
# Affiche sur la dernière ligne le chemin de la roue (vide si pas de Rempart).

set -euo pipefail
cd "$(dirname "$0")/.."

SHA="${1:-}"
lire() {
  if [ -n "$SHA" ]; then
    git show "${SHA}:$1" 2>/dev/null || true
  else
    cat "$1" 2>/dev/null || true
  fi
}

REF="$(lire requirements/rempart.ref | tr -d '[:space:]')"
if [ -z "$REF" ]; then
  echo "Pas de Rempart à ce commit (requirements/rempart.ref absent)." >&2
  echo ""
  exit 0
fi
WHEEL="$(lire requirements/rempart.txt | grep -E '^\./vendor/django_rempart-.*\.whl$' | sed 's#^\./##')"
if [ -z "$WHEEL" ]; then
  echo "ERREUR : aucune ligne ./vendor/django_rempart-*.whl dans requirements/rempart.txt" >&2
  exit 1
fi

if [ -f "$WHEEL" ] && [ "$(cat vendor/.rempart_ref 2>/dev/null)" = "$REF" ]; then
  echo "Roue déjà construite pour ${REF} : ${WHEEL}" >&2
  echo "$WHEEL"
  exit 0
fi

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

SRC="${REMPART_SRC:-}"
if [ -z "$SRC" ]; then
  if [ -n "${REMPART_DEPLOY_KEY:-}" ]; then
    URL="git@github.com:betagouv/django-rempart.git"
    (umask 077 && printf '%s\n' "$REMPART_DEPLOY_KEY" > "$TMP/cle")
    # Clé d'hôte publiée par GitHub (api.github.com/meta), épinglée.
    echo "github.com ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl" > "$TMP/known_hosts"
    export GIT_SSH_COMMAND="ssh -i $TMP/cle -o IdentitiesOnly=yes -o UserKnownHostsFile=$TMP/known_hosts -o StrictHostKeyChecking=yes"
  elif [ -d ../django-rempart/.git ]; then
    URL="$(cd ../django-rempart && pwd)"
  else
    URL="https://github.com/betagouv/django-rempart.git"
  fi
  echo "Récupération de django-rempart@${REF} depuis ${URL}" >&2
  git init --quiet "$TMP/src"
  git -C "$TMP/src" fetch --quiet --depth 1 "$URL" "$REF"
  git -C "$TMP/src" checkout --quiet FETCH_HEAD
  SRC="$TMP/src"
fi

ACTUEL="$(git -C "$SRC" rev-parse HEAD)"
if [ "$ACTUEL" != "$REF" ]; then
  echo "ERREUR : le dépôt Rempart est à ${ACTUEL}, attendu ${REF}" >&2
  exit 1
fi

mkdir -p vendor
rm -f vendor/django_rempart-*.whl vendor/.rempart_ref
"${PYTHON:-python3}" -m pip wheel --quiet --no-deps --ignore-requires-python --wheel-dir vendor "$SRC" >&2
if [ ! -f "$WHEEL" ]; then
  echo "ERREUR : roue attendue ${WHEEL}, obtenue : $(ls vendor)" >&2
  echo "Mettre à jour requirements/rempart.txt avec la version du commit épinglé." >&2
  exit 1
fi
echo "$REF" > vendor/.rempart_ref
echo "Roue construite : ${WHEEL}" >&2
echo "$WHEEL"

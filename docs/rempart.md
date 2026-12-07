# Rempart dans nitrates (carte #641)

[django-rempart](https://github.com/betagouv/django-rempart) (dépôt privé) est
l'app de défense active du simulateur. Elle s'occupe de la limitation de débit
partagée entre conteneurs, du score et du bannissement d'IP, et de
l'inspection des requêtes (packs maison et OWASP CRS). Elle gère aussi la
réputation d'IP, le blocage par pays et les bots vérifiés. Postgres suffit,
sans Redis ni proxy.

## Réglages

`config/settings/base.py`, section REMPART :

- **Tout est en observation.** Rempart journalise ce qu'il aurait bloqué et ne
  bloque rien. Le test `test_tout_est_en_observation` sert de garde-fou de
  release.
- Le passage en blocage se fait module par module, depuis l'admin (page
  « Protection »). Chaque changement est journalisé et annulable.
- Les règles de débit propres à nitrates portent sur `/api/retour/` (10/min),
  `/oidc/` (30/min) et `/geojson/` (120/min). Deux règles générales
  s'ajoutent : 300/min par IP et 1 500/min par /24.
- La vue `/api/retour/` déclare son contrat (`RETOUR_SCHEMA` dans
  `views_retour.py`). Une clé inconnue, un type inattendu ou un texte trop
  long est noté comme écart de schéma.
- En production, l'IP vient du routeur Scalingo (`trusted_proxies = {"hops":
  1}` dans `production.py`).
- Les sources externes (OWASP CRS, DB-IP, Spamhaus, FireHOL, Tor, plages des
  robots) sont mises à jour par `cron.json` (`rempart_update_sources`), dans un
  conteneur à part. Le planificateur interne est coupé : la mise à jour de
  DB-IP monte à ~560 Mo et saturait le conteneur web de 512 Mo de dev
  (502 le 30/11/2026). Premier chargement à la main après un déploiement
  neuf : `python manage.py rempart_update_sources --source all --force` en
  one-off de taille L.
- Une purge quotidienne tourne par `cron.json` (`rempart_purge`) : événements
  gardés 30 jours, ledger 7 jours, compteurs 8 jours.

## Couper Rempart en urgence

`DJANGO_REMPART_ENABLED=False` dans l'environnement Scalingo, puis
redémarrage. Le middleware est retiré, les tables et l'admin restent.

## Installation : un dépôt privé dans un dépôt public

Rempart n'est pas sur PyPI. `bin/rempart_wheel.sh` construit la roue dans
`vendor/` (ignoré par git), au commit épinglé dans `requirements/rempart.ref`.
`requirements/rempart.txt` l'installe ensuite. `google-re2`, son moteur
d'expressions régulières, est installé par le socle (`requirements/base.in`).

- **Poste de dev** : `bin/rempart_wheel.sh`, puis redémarrer le conteneur
  django (`compose/django/start` installe la roue). Le script prend
  `../django-rempart` s'il existe, sinon GitHub avec les identifiants git du
  poste.
- **CI et déploiements** : le secret `REMPART_DEPLOY_KEY` est la clé privée
  d'une clé de déploiement en lecture seule du dépôt Rempart.
  - `ci.yml` et `e2e.yml` construisent la roue avant `pip install`.
  - `deploy_dev_code.sh` et `deploy_release_code.sh` l'ajoutent à l'archive
    envoyée à Scalingo, au commit déployé. Un rollback vers une version sans
    Rempart n'ajoute rien.

## Monter de version

1. Changer le commit dans `requirements/rempart.ref`.
2. Si le numéro de version du paquet change, mettre à jour le nom de la roue
   dans `requirements/rempart.txt`. Le script échoue s'ils ne concordent pas.
3. `bin/rempart_wheel.sh`, redémarrer le conteneur, lancer les tests
   (`envergo/nitrates/tests/test_rempart.py`).

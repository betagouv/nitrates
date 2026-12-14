# Tâches planifiées (`cron.json`)

REVERT_AT_MERGE_TIME_FOR_UPSTREAM_ENVERGO

Ce fichier documente pourquoi `cron.json` ne porte plus les tâches d'Envergo
amont dans le fork nitrates, et quelles tâches nitrates y figurent.
L'explication vit ici et non dans `cron.json` : le format attendu par le
Scalingo Scheduler ne prévoit que la clé `jobs`, et JSON n'accepte pas de
commentaires.

## Pourquoi les tâches ont été retirées

Le fork ne sert que le simulateur nitrates. Les 5 tâches planifiées héritées
d'Envergo amont opèrent toutes sur des modèles **hors périmètre**
(`Event`, `Request`, `petitions`, `moulinette`) et n'ont aucun effet utile ici.

Elles tournaient chaque nuit et échouaient en silence. En particulier
`obsolete_moulinette_template_admin_alert` (lundi 02:00 UTC, soit 04:00 à
Paris) plantait systématiquement sur `Site.DoesNotExist` :

```python
# envergo/moulinette/management/commands/obsolete_moulinette_template_admin_alert.py:20
current_site = Site.objects.get(domain=settings.ENVERGO_AMENAGEMENT_DOMAIN)
```

`ENVERGO_AMENAGEMENT_DOMAIN` vaut `envergo.beta.gouv.fr` par défaut et n'est
surchargé dans aucun environnement du fork, alors que la base ne porte que
`envergo.local`, `haie.local` et la Site nitrates. Aucun match → crash,
exit code 1.

Le crash n'affectait **que ce one-off nocturne**, jamais une requête web : le
serveur et le simulateur n'ont jamais été impactés. C'était du bruit, pas une
panne — mais du bruit récurrent qui masquait de vraies erreurs dans les logs.

Deux de ces tâches envoyaient de surcroît des **emails à des utilisateurs
Aménagement** (`new_files_user_alert`, `admin_notifications` qui délègue à
`new_files_admin_alert` et `dossier_submission_admin_alert`) : les laisser
tourner sur un environnement nitrates n'était pas souhaitable.

## Ce qu'il faut restaurer au remerge upstream

```json
{
  "jobs": [
    { "command": "42 2 * * * python manage.py populate_log_communes", "size": "M" },
    { "command": "21 */2 * * * python manage.py delete_test_evalreqs", "size": "M" },
    { "command": "10 * * * * python manage.py admin_notifications", "size": "M" },
    { "command": "*/15 * * * * python manage.py new_files_user_alert", "size": "M" },
    { "command": "0 2 * * 1 python manage.py obsolete_moulinette_template_admin_alert", "size": "M" }
  ]
}
```

## Ajouter une tâche planifiée nitrates

Les futures tâches propres à nitrates viennent dans `cron.json`, format :

```json
{
  "jobs": [
    { "command": "0 3 * * * python manage.py ma_commande", "size": "M" }
  ]
}
```

Le Scheduler est activé automatiquement dès qu'un `cron.json` valide est
présent à la racine ; un fichier avec `jobs: []` n'en planifie aucune.

## Tâches nitrates en place

| Tâche | Quand (UTC) | Rôle |
|---|---|---|
| `rempart_purge` | tous les jours à 03:17 | Rempart (#641) : supprime les événements de plus de 30 jours et le ledger des scores de plus de 7 jours (`REMPART["retention"]` dans `config/settings/base.py`). |
| `rempart_update_sources --source all` | tous les jours à 03:41 | Rempart (#641) : rafraîchit les sources dues selon leur fréquence (listes et plages de bots chaque jour, OWASP CRS chaque semaine, DB-IP chaque mois). Taille L : la base DB-IP monte à ~560 Mo, hors de portée d'un worker web. |
| `rapport_avis_hebdo --heure-paris 9` | le lundi à 07:30, 08:30 et 09:30 | Avis (#723) : rapport de la semaine précédente (notes moyennes, répartition, régions, commentaires) par email et/ou sur Tchap selon `DJANGO_NITRATES_NOTIF_HEBDO_EMAIL` et `DJANGO_NITRATES_NOTIF_HEBDO_TCHAP`. Trois passages, un seul envoie : celui de 9 h à Paris (9 h 30), en heure d'hiver comme d'été. Sans flag actif, la commande ne fait rien. |

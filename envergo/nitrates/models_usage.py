"""Mesure d'usage interne du simulateur public (cartes #640 / #674).

Une ligne par événement vu côté serveur sur le simulateur public (`/`) :
visite, point placé sur la carte (département ouvert ou fermé), page de
résultat, et (#722) armement / affichage de l'encart « Donnez votre avis »
(posté par le navigateur, cf. views_mesure_avis). Sert au tableau de bord KPI de l'admin, à la place des exports
Matomo et des logs router (Matomo ne voit qu'une partie des simulations).

Pas d'IP en clair : `visiteur` est un HMAC-SHA256 de l'IP (IPv6 ramenée à son
/64), tronqué à 64 bits, avec une clé serveur. Il permet de compter les
interlocuteurs distincts et de dédoublonner, sans pouvoir retrouver l'IP sans
la clé. Les lignes sont purgées au-delà de 13 mois (`purger_mesures_usage`).
Aucune donnée de simulation n'est rattachée à un e-mail ou à un retour.
"""

from django.db import models


class MesureUsage(models.Model):
    class Evenement(models.TextChoices):
        VISITE = "visite", "Visite du simulateur"
        LOCALISATION = "localisation", "Point placé sur la carte"
        RESULTAT = "resultat", "Page de résultat"
        # #722 : encart d'avis. ARME = le visiteur pouvait recevoir l'encart
        # automatique sur cette page de résultat (pas déjà sollicité dans les
        # 6 h) ; AFFICHE = l'encart s'est réellement affiché (`source` vaut
        # "auto" ou "manuel"). ARME sans AFFICHE dans une visite = parti
        # avant le déclenchement.
        AVIS_ARME = "avis_arme", "Encart d'avis armé"
        AVIS_AFFICHE = "avis_affiche", "Encart d'avis affiché"

    evenement = models.CharField(max_length=20, choices=Evenement.choices)
    quand = models.DateTimeField(auto_now_add=True, db_index=True)
    visiteur = models.CharField(
        max_length=16,
        db_index=True,
        help_text="HMAC de l'IP (tronqué), jamais l'IP elle-même.",
    )
    # Empreinte courte du user-agent : avec `visiteur`, decoupe les visites
    # (meme IP + meme navigateur, coupure apres 30 min sans activite).
    navigateur = models.CharField(max_length=8, blank=True)
    commune = models.CharField(max_length=5, blank=True, help_text="Code INSEE.")
    departement = models.CharField(max_length=3, blank=True)
    region_code = models.CharField(max_length=2, blank=True)
    # Localisation : le simulateur était-il ouvert pour ce département ?
    # (False = message « pas encore ouvert » affiché, compteur #640.)
    ouvert = models.BooleanField(null=True)
    # Résultat : empreinte du point + culture + fertilisant, sans les
    # réponses aux questions complémentaires. Les étapes de QC d'une même
    # simulation partagent l'empreinte : distinct(visiteur, empreinte) donne
    # le nombre de simulations lancées.
    simulation = models.CharField(max_length=16, blank=True)
    qc_en_attente = models.BooleanField(null=True)
    # Visite : d'ou vient le visiteur (utm_source, sinon site referent).
    # Encart d'avis (#722) : mode d'ouverture, "auto" ou "manuel".
    source = models.CharField(max_length=100, blank=True)
    # Équipe (compte staff connecté ou IP de test configurée) : gardé pour
    # contrôle, exclu des chiffres par défaut.
    equipe = models.BooleanField(default=False)

    class Meta:
        ordering = ("-quand",)
        verbose_name = "Mesure d'usage"
        verbose_name_plural = "Mesures d'usage"
        indexes = [models.Index(fields=["evenement", "quand"])]

    def __str__(self):
        return f"{self.get_evenement_display()} {self.quand:%Y-%m-%d %H:%M}"

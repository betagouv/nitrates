"""Retours utilisateurs du simulateur nitrates (cartes #284, #287 et #285).

Un seul modèle générique `RetourUtilisateur` couvre trois intentions distinctes,
discriminées par le champ `type` :

- **feedback** (#284) : en fin de simulation, « De 0 à 5, cet outil vous a-t-il
  été utile ? » + commentaire libre + email optionnel (devenir alpha-testeur).
- **interet_region** (#287) : au clic sur une zone hors périmètre, capture d'un
  email « prévenez-moi à l'ouverture de ma région » + le code région tenté.
- **bug** (#285) : bouton flottant discret présent sur toutes les pages. L'utilisateur
  signale un bug ou un ressenti ; on capture en plus, dans `contexte`, le maximum
  d'infos techniques (URL, user-agent, logs console, requêtes réseau) pour reproduire.

RGPD (exigence forte des trois cartes, règle précisée par #645) :
- **bug** : le `contexte` est technique et complet (URL de la page avec sa
  query string, referrer, logs console, URLs des dernières requêtes réseau) ;
  il peut donc porter des coordonnées, donc localiser une parcelle. Un email
  peut y être joint, seulement avec consentement, pour recontacter la
  personne qui signale le problème.
- **feedback** (avis) : email + note + commentaire. Jamais rien qui permette
  de retrouver la simulation : le `contexte` se limite à la source et au
  chemin de la page (sans query string), et dès qu'un email est présent
  (création directe ou ajout via `retour_id`), il est réduit à la seule
  source. Le `region_code` (région, non localisant) est gardé.
- **interet_region** : email + code région, contexte limité à la source.
- Une case de consentement (`consentement_email`) doit être cochée pour qu'un
  email soit collecté ; sans elle, l'email est ignoré.
- Aucune transmission à des organismes régionaux / externes / de contrôle.
- Le contenu est validé côté serveur (views_retour.py, retour_validation.py) :
  clés et types attendus, contexte borné par type, email au format strict,
  charges d'injection rejetées.
"""

from django.db import models

from envergo.nitrates.regions import libelle_region


class RetourUtilisateur(models.Model):
    """Un retour utilisateur : feedback, intérêt région ou signalement de bug.

    Modèle append-only (audit) : on n'édite pas les lignes, on les lit en
    admin (seule exception : l'email ajouté après coup à un feedback, qui
    réduit son contexte à la source). Aucune FK vers une simulation. Le
    contexte d'un bug peut localiser une parcelle (URL avec coordonnées) et
    porter un email consenti ; un avis avec email ne dit rien de la simulation.
    """

    class Type(models.TextChoices):
        FEEDBACK = "feedback", "Feedback fin de simulation"
        INTERET_REGION = "interet_region", "Intérêt région non ouverte"
        BUG = "bug", "Signalement bug / retour (bouton flottant)"

    type = models.CharField(
        max_length=20,
        choices=Type.choices,
        db_index=True,
        help_text="Nature du retour : feedback simulation (#284), intérêt "
        "région (#287) ou signalement bug (#285).",
    )

    # #284 : note d'utilité 0-5 (null pour un intérêt région).
    note = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        help_text="Note d'utilité de 0 à 5 (feedback uniquement).",
    )
    commentaire = models.TextField(
        blank=True,
        help_text="Commentaire libre de l'utilisateur (feedback).",
    )

    # Email optionnel (avis, bug, interet region), UNIQUEMENT avec consentement.
    email = models.EmailField(
        blank=True,
        help_text="Email optionnel (alpha-testeur / alerte ouverture région). "
        "Stocké seul, jamais associé aux données de simulation.",
    )
    consentement_email = models.BooleanField(
        default=False,
        help_text="La case de consentement RGPD a été cochée pour cet email.",
    )

    # Code région concernée : région tentée (#287) ou région de la simulation
    # notée (#284). Donnée grossière (région), non localisante.
    region_code = models.CharField(
        max_length=2,
        blank=True,
        help_text="Code région INSEE concernée (ex : '44'). Non localisant.",
    )

    # Bug : URL complete, referrer, console et reseau (coordonnees possibles).
    # Feedback : source + chemin, source seule des qu'il y a un email.
    contexte = models.JSONField(
        default=dict,
        blank=True,
        help_text="Métadonnées anonymes (aucune donnée personnelle ni parcellaire).",
    )

    cree_le = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ("-cree_le",)
        verbose_name = "Retour utilisateur"
        verbose_name_plural = "Retours utilisateurs"
        indexes = [
            models.Index(fields=["type", "-cree_le"]),
        ]

    def __str__(self):
        if self.type == self.Type.FEEDBACK:
            note = self.note if self.note is not None else "?"
            return f"Feedback {note}/5 - {self.cree_le:%Y-%m-%d %H:%M}"
        if self.type == self.Type.BUG:
            apercu = (self.commentaire or "").strip()[:40]
            return f"Bug/retour « {apercu or '(sans texte)'} » - {self.cree_le:%Y-%m-%d %H:%M}"
        region = libelle_region(self.region_code) or "?"
        return f"Intérêt région {region} - {self.cree_le:%Y-%m-%d %H:%M}"

    @property
    def a_email(self) -> bool:
        return bool(self.email)

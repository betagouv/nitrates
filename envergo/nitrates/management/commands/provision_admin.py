"""Provisionne un admin par email seul, pour login ProConnect.

Cree (ou met a jour) un User avec is_staff=True, sans password utilisable
(set_unusable_password). Le user pourra se connecter via ProConnect des
que ProConnect renverra le meme email.

Usage :
    python manage.py provision_admin --email max@example.com --name "Max"
    python manage.py provision_admin --email foo@bar.fr --superuser
    python manage.py provision_admin --email obs@x.fr --group external_observator
    python manage.py provision_admin --email a@b.fr --revoke

Idempotent : rejouer N fois = etat final stable.

`--revoke` coupe tout acces : compte desactive (is_active=False), droits
staff/superuser et groupes retires, sessions ouvertes supprimees. Le lien
ProConnect (`proconnect_sub`) est conserve ; un re-provisionnement reactive
le compte. Les comptes sont cherches par email sans tenir compte de la casse,
et la commande echoue si aucun ne correspond : elle ne cree jamais de compte
(refs #705).
"""

from django.contrib.auth.models import Group
from django.contrib.sessions.models import Session
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from envergo.users.models import User


class Command(BaseCommand):
    help = "Provisionne un admin par email pour login ProConnect."

    def add_arguments(self, parser):
        parser.add_argument(
            "--email",
            required=True,
            help="Email de l'admin (sera utilise pour matcher la session ProConnect).",
        )
        parser.add_argument(
            "--name",
            default="",
            help="Nom affiche (sinon rempli a la 1ere connexion ProConnect).",
        )
        parser.add_argument(
            "--superuser",
            action="store_true",
            help="Donne le statut superuser (acces a tout l'admin Django).",
        )
        parser.add_argument(
            "--group",
            default="",
            help="Ajoute l'utilisateur au groupe Django nomme (ex: "
            "external_observator). Le groupe doit exister (cree par "
            "migration data). Cumulable avec --superuser ou non.",
        )
        parser.add_argument(
            "--revoke",
            action="store_true",
            help="Coupe tout acces au lieu de provisionner : desactive le "
            "compte (is_active=False), retire is_staff/is_superuser et tous "
            "les groupes, supprime ses sessions ouvertes. Le compte est "
            "conserve ; le re-provisionner le reactive. Email compare sans "
            "tenir compte de la casse ; echoue si aucun compte ne correspond.",
        )

    def handle(self, *args, **options):
        email = options["email"].strip().lower()
        name = options["name"].strip()
        superuser = options["superuser"]
        group_name = options["group"].strip()
        revoke = options["revoke"]

        if not email:
            raise CommandError("--email vide")

        # La revocation passe avant le controle du groupe (--group est ignore
        # dans ce mode) et ne cree jamais de compte.
        if revoke:
            self._revoquer(email)
            return

        # Verifie l'existence du groupe avant toute creation User pour
        # eviter de creer un user a moitie provisionne en cas d'erreur.
        group = None
        if group_name:
            try:
                group = Group.objects.get(name=group_name)
            except Group.DoesNotExist:
                raise CommandError(
                    f"Groupe '{group_name}' introuvable. Verifie qu'il a "
                    f"ete cree par migration (cf. nitrates/migrations/0010_*)."
                )

        user, created = User.objects.get_or_create(
            email=email,
            defaults={
                "name": name,
                "is_active": True,
            },
        )

        if name and not user.name:
            user.name = name

        user.is_staff = True
        if superuser:
            user.is_superuser = True
        user.is_active = True

        # Pas de password utilisable : la connexion passe FORCEMENT par
        # ProConnect. On neutralise INCONDITIONNELLEMENT le password (faille
        # pentest F2, 2026-06-18) : l'ancienne exception « preserve un acces
        # emergency » laissait un compte re-provisionne garder un mot de passe
        # utilisable -> vecteur de login qui contourne ProConnect (cf. F1). Un
        # admin provisionne ici ne doit JAMAIS avoir de mot de passe.
        user.set_unusable_password()

        user.save()

        if group is not None:
            user.groups.add(group)

        verb = "cree" if created else "mis a jour"
        flags = ["is_staff"]
        if superuser:
            flags.append("is_superuser")
        if group is not None:
            flags.append(f"group={group.name}")
        self.stdout.write(
            self.style.SUCCESS(
                f"Admin {verb} : {email} ({', '.join(flags)}). "
                f"Connexion via ProConnect uniquement."
            )
        )

    def _revoquer(self, email):
        """Coupe l'acces de tous les comptes de cet email (casse ignoree).

        Ne cree jamais de compte : une faute de frappe dans l'email doit
        echouer bruyamment, pas creer un compte inactif en laissant le vrai
        compte intact (refs #705).
        """
        users = list(User.objects.filter(email__iexact=email))
        if not users:
            raise CommandError(
                f"Aucun compte pour l'email {email} : rien n'a ete revoque."
            )
        nb_sessions = 0
        for user in users:
            user.is_active = False
            user.is_staff = False
            user.is_superuser = False
            user.groups.clear()
            user.save(update_fields=["is_active", "is_staff", "is_superuser"])
            nb_sessions += _supprimer_sessions(user)
        self.stdout.write(
            self.style.WARNING(
                f"Acces retire pour {email} : {len(users)} compte(s) "
                f"desactive(s), {nb_sessions} session(s) supprimee(s)."
            )
        )


def _supprimer_sessions(user):
    """Supprime les sessions ouvertes de cet utilisateur, retourne leur nombre.

    Sessions en base (moteur par defaut, SESSION_ENGINE non surcharge) : on
    decode chaque session non expiree et on supprime celles rattachees a cet
    utilisateur. Sans cela, un navigateur deja connecte garderait sa session
    jusqu'a expiration.
    """
    a_supprimer = []
    for session in Session.objects.filter(expire_date__gte=timezone.now()).iterator():
        if session.get_decoded().get("_auth_user_id") == str(user.pk):
            a_supprimer.append(session.pk)
    if a_supprimer:
        Session.objects.filter(pk__in=a_supprimer).delete()
    return len(a_supprimer)

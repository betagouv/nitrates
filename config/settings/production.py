import logging
import os

import sentry_sdk
from sentry_sdk.integrations.django import DjangoIntegration
from sentry_sdk.integrations.logging import LoggingIntegration
from sentry_sdk.integrations.redis import RedisIntegration

from envergo.utils.csp import CSP

from .base import *  # noqa
from .base import env

# GENERAL
# ------------------------------------------------------------------------------
# https://docs.djangoproject.com/en/dev/ref/settings/#secret-key
SECRET_KEY = env("DJANGO_SECRET_KEY")
# https://docs.djangoproject.com/en/dev/ref/settings/#allowed-hosts
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=["envergo.beta.gouv.fr"])

# DATABASES
# ------------------------------------------------------------------------------
DATABASES["default"]["CONN_MAX_AGE"] = env.int("CONN_MAX_AGE", default=60)  # noqa F405

# CACHES
# ------------------------------------------------------------------------------
CACHES = {
    "default": {
        "BACKEND": env("DJANGO_CACHE_BACKEND"),
        "LOCATION": env("DJANGO_CACHE_LOCATION"),
        "OPTIONS": {
            # Mimicing memcache behavior.
            # https://github.com/jazzband/django-redis#memcached-exceptions-behavior
            "IGNORE_EXCEPTIONS": True,
        },
    }
}

# SECURITY
# ------------------------------------------------------------------------------
# https://docs.djangoproject.com/en/dev/ref/settings/#secure-proxy-ssl-header
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
# https://docs.djangoproject.com/en/dev/ref/settings/#secure-ssl-redirect
SECURE_SSL_REDIRECT = env.bool("DJANGO_SECURE_SSL_REDIRECT", default=True)
# https://docs.djangoproject.com/en/dev/ref/settings/#session-cookie-secure
SESSION_COOKIE_SECURE = True
# https://docs.djangoproject.com/en/dev/ref/settings/#csrf-cookie-secure
CSRF_COOKIE_SECURE = True
# nitrates(securite): SameSite explicite pour le flow OIDC ProConnect (F4, refs #150).
# "Lax" : le callback ProConnect est une navigation top-level GET, donc compatible ;
# "Strict" casserait le retour d'authentification. REVERT_AT_MERGE_TIME_FOR_UPSTREAM_ENVERGO
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
# nitrates(securite): origines de confiance CSRF figées sur les hôtes autorisés,
# en https (F4, refs #150). REVERT_AT_MERGE_TIME_FOR_UPSTREAM_ENVERGO
CSRF_TRUSTED_ORIGINS = [f"https://{host}" for host in ALLOWED_HOSTS]
# https://docs.djangoproject.com/en/dev/topics/security/#ssl-https
# https://docs.djangoproject.com/en/dev/ref/settings/#secure-hsts-seconds
# TODO: set this to 60 seconds first and then to 518400 once you prove the former works
SECURE_HSTS_SECONDS = 60
# https://docs.djangoproject.com/en/dev/ref/settings/#secure-hsts-include-subdomains
SECURE_HSTS_INCLUDE_SUBDOMAINS = env.bool(
    "DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS", default=True
)
# https://docs.djangoproject.com/en/dev/ref/settings/#secure-hsts-preload
SECURE_HSTS_PRELOAD = env.bool("DJANGO_SECURE_HSTS_PRELOAD", default=True)
# https://docs.djangoproject.com/en/dev/ref/middleware/#x-content-type-options-nosniff
SECURE_CONTENT_TYPE_NOSNIFF = env.bool(
    "DJANGO_SECURE_CONTENT_TYPE_NOSNIFF", default=True
)

# STORAGES
# ------------------------------------------------------------------------------
# https://django-storages.readthedocs.io/en/latest/#installation
INSTALLED_APPS += ["storages"]  # noqa F405
AWS_S3_ENDPOINT_URL = env("DJANGO_AWS_S3_ENDPOINT_URL")
AWS_ACCESS_KEY_ID = env("DJANGO_AWS_ACCESS_KEY_ID")
AWS_SECRET_ACCESS_KEY = env("DJANGO_AWS_SECRET_ACCESS_KEY")
AWS_STORAGE_BUCKET_NAME = env("DJANGO_AWS_STORAGE_BUCKET_NAME")
AWS_UPLOAD_BUCKET_NAME = env("DJANGO_AWS_UPLOAD_BUCKET_NAME")
AWS_S3_REGION_NAME = env("DJANGO_AWS_S3_REGION_NAME")
AWS_DEFAULT_ACL = "public-read"
AWS_QUERYSTRING_AUTH = False
AWS_S3_FILE_OVERWRITE = False

# REVERT_AT_MERGE_TIME_FOR_UPSTREAM_ENVERGO : boto3 >= 1.36 envoie
# Content-Encoding: aws-chunked + checksum SHA256 par defaut, ce que Cellar
# (Clever Cloud) ne supporte pas -> MissingContentLength sur PutObject.
# On force le mode legacy via env vars boto3 (lues au moment de la creation
# du client S3). Pas d'impact sur AWS officiel.
os.environ.setdefault("AWS_REQUEST_CHECKSUM_CALCULATION", "WHEN_REQUIRED")
os.environ.setdefault("AWS_RESPONSE_CHECKSUM_VALIDATION", "WHEN_REQUIRED")

# DO NOT change these unless you know what you're doing.
_AWS_EXPIRY = 60 * 60 * 24 * 7
AWS_S3_OBJECT_PARAMETERS = {
    "CacheControl": f"max-age={_AWS_EXPIRY}, s-maxage={_AWS_EXPIRY}, must-revalidate"
}
AWS_S3_CUSTOM_DOMAIN = env("DJANGO_AWS_S3_CUSTOM_DOMAIN", default=None)
# REVERT_AT_MERGE_TIME_FOR_UPSTREAM_ENVERGO : Cellar fournit l'endpoint avec
# scheme (boto3 l'exige), MEDIA_URL ne doit pas re-prefixer https://.
aws_s3_domain = AWS_S3_ENDPOINT_URL
if aws_s3_domain.startswith(("https://", "http://")):
    aws_s3_domain = aws_s3_domain.split("://", 1)[1]

MEDIA_URL = f"https://{aws_s3_domain}/media/"

STORAGES = {
    "default": {"BACKEND": "envergo.utils.storages.MediaRootS3Boto3Storage"},
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"
    },
    "upload": {"BACKEND": "envergo.utils.storages.UploadS3Boto3Storage"},
}

# REVERT_AT_MERGE_TIME_FOR_UPSTREAM_ENVERGO
# ZAP DashLord #265 : WhiteNoise ajoute par defaut `Access-Control-Allow-Origin: *`
# sur tous les statiques (utile pour servir des fonts depuis un CDN cross-origin).
# Nitrates sert tout en same-origin (pas de CDN), donc ce CORS ouvert est inutile
# et remonte comme finding. On le desactive : plus d'en-tete ACAO sur les statiques.
WHITENOISE_ALLOW_ALL_ORIGINS = False


# TEMPLATES
# ------------------------------------------------------------------------------
# https://docs.djangoproject.com/en/dev/ref/settings/#templates
TEMPLATES[-1]["OPTIONS"]["loaders"] = [  # type: ignore[index] # noqa F405
    (
        "django.template.loaders.cached.Loader",
        [
            "django.template.loaders.filesystem.Loader",
            "django.template.loaders.app_directories.Loader",
        ],
    )
]

# https://docs.djangoproject.com/en/dev/ref/settings/#server-email
# https://docs.djangoproject.com/en/dev/ref/settings/#email-subject-prefix
EMAIL_SUBJECT_PREFIX = env(
    "DJANGO_EMAIL_SUBJECT_PREFIX",
    default="[Envergo]",
)

# ADMIN
# ------------------------------------------------------------------------------
# Django Admin URL regex.
ADMIN_URL = env("DJANGO_ADMIN_URL")

# ProConnect : recalculer LOGIN_REDIRECT_URL avec le vrai ADMIN_URL prod.
# Cf. base.py section ProConnect/ADMIN.
if PROCONNECT_ENABLED:  # noqa F405
    LOGIN_REDIRECT_URL = "/" + ADMIN_URL.lstrip("/")

# REVERT_AT_MERGE_TIME_FOR_UPSTREAM_ENVERGO : durcissement auth admin nitrates.
# Faille pentest F1 (2026-06-18) : le form user/pass de /admin/login/ contourne
# ProConnect si l'IdP tombe. En prod/staging nitrates, ProConnect est la SEULE
# voie d'auth admin autorisee. On (1) interdit le fallback mot de passe (403 sur
# /admin/login/, applique cote serveur par EnvergoAdminSite), et (2) on refuse
# de demarrer si ProConnect n'est pas reellement configure -- sinon l'admin
# serait soit inaccessible, soit ouvert au seul form mot de passe (le risque
# qu'on ferme). Override possible via env pour un environnement non-nitrates.
ADMIN_PASSWORD_LOGIN_DISABLED = env.bool(
    "DJANGO_ADMIN_PASSWORD_LOGIN_DISABLED", default=True
)
if ADMIN_PASSWORD_LOGIN_DISABLED and not PROCONNECT_ENABLED:  # noqa F405
    from django.core.exceptions import ImproperlyConfigured

    raise ImproperlyConfigured(
        "Auth admin nitrates : ADMIN_PASSWORD_LOGIN_DISABLED=True exige "
        "PROCONNECT_ENABLED (PROCONNECT_CLIENT_ID + PROCONNECT_CLIENT_SECRET "
        "definis et DJANGO_PROCONNECT_DISABLED non a True). Sans ProConnect "
        "actif, l'admin n'aurait aucune voie d'authentification autorisee. "
        "Configurez ProConnect, ou posez DJANGO_ADMIN_PASSWORD_LOGIN_DISABLED="
        "false en connaissance de cause (rouvre le fallback mot de passe, "
        "faille F1)."
    )

# Anymail
# ------------------------------------------------------------------------------
# https://anymail.readthedocs.io/en/stable/installation/#installing-anymail
INSTALLED_APPS += ["anymail"]  # noqa F405
# https://docs.djangoproject.com/en/dev/ref/settings/#email-backend
# https://anymail.readthedocs.io/en/stable/installation/#anymail-settings-reference
# https://anymail.readthedocs.io/en/stable/esps/sendinblue/

ENV_NAME = env("ENV_NAME")
IS_REVIEW_APP = env.bool("IS_REVIEW_APP", default=False)

# Different settings between scalingo prod and review apps
EMAIL_BACKEND = env(
    "DJANGO_EMAIL_BACKEND", default="django.core.mail.backends.console.EmailBackend"
)

ANYMAIL = {
    "SENDINBLUE_API_KEY": env("SENDINBLUE_API_KEY"),
    "SENDINBLUE_API_URL": env(
        "SENDINBLUE_API_URL", default="https://api.sendinblue.com/v3/"
    ),
    "WEBHOOK_SECRET": env("SENDINBLUE_WEBHOOK_SECRET"),
}

# django-compressor
# ------------------------------------------------------------------------------
# https://django-compressor.readthedocs.io/en/latest/settings/#django.conf.settings.COMPRESS_ENABLED
COMPRESS_ENABLED = env.bool("COMPRESS_ENABLED", default=True)
# https://django-compressor.readthedocs.io/en/latest/settings/#django.conf.settings.COMPRESS_URL
COMPRESS_URL = STATIC_URL  # noqa F405
# https://django-compressor.readthedocs.io/en/latest/settings/#django.conf.settings.COMPRESS_OFFLINE
COMPRESS_OFFLINE = True  # Offline compression is required when using Whitenoise
# https://django-compressor.readthedocs.io/en/latest/settings/#django.conf.settings.COMPRESS_FILTERS
COMPRESS_FILTERS = {
    "css": [
        "compressor.filters.css_default.CssAbsoluteFilter",
        "compressor.filters.cssmin.rCSSMinFilter",
    ],
    "js": ["compressor.filters.jsmin.JSMinFilter"],
}

# LOGGING
# ------------------------------------------------------------------------------
# https://docs.djangoproject.com/en/dev/ref/settings/#logging
# See https://docs.djangoproject.com/en/dev/topics/logging for
# more details on how to customize your logging configuration.

LOGGING = {
    "version": 1,
    "disable_existing_loggers": True,
    "formatters": {
        "verbose": {
            "format": "%(levelname)s %(asctime)s %(module)s "
            "%(process)d %(thread)d %(message)s"
        }
    },
    "handlers": {
        "console": {
            "level": "DEBUG",
            "class": "logging.StreamHandler",
            "formatter": "verbose",
        }
    },
    "root": {"level": "INFO", "handlers": ["console"]},
    "loggers": {
        "django.db.backends": {
            "level": "ERROR",
            "handlers": ["console"],
            "propagate": False,
        },
        # Errors logged by the SDK itself
        "sentry_sdk": {"level": "ERROR", "handlers": ["console"], "propagate": False},
        "django.security.DisallowedHost": {
            "level": "ERROR",
            "handlers": ["console"],
            "propagate": False,
        },
    },
}

# Sentry
# ------------------------------------------------------------------------------
SENTRY_DSN = env("SENTRY_DSN")
SENTRY_KEY = env("SENTRY_KEY")
SENTRY_LOG_LEVEL = env.int("DJANGO_SENTRY_LOG_LEVEL", logging.INFO)

sentry_logging = LoggingIntegration(
    level=SENTRY_LOG_LEVEL,  # Capture info and above as breadcrumbs
    event_level=logging.ERROR,  # Send errors as events
)
integrations = [sentry_logging, DjangoIntegration(), RedisIntegration()]


def filter_sentry_events(event, hint):
    """Drop known non-actionable events before they are sent to Sentry."""

    # GDAL warns about newer GeoPackage versions it only partially supports.
    # This happens everytime a gpk file is opened by an admin.
    # The imports still succeed — this is not actionable until GDAL is upgraded.
    # Sentry turns the warning into an error that we must safely ignore.
    log_entry = event.get("logentry", {})
    raw_and_formatted = (
        log_entry.get("message", "") + " " + log_entry.get("formatted", "")
    )
    if "GeoPackage user_version" in raw_and_formatted:
        return None

    return event


sentry_sdk.init(
    dsn=SENTRY_DSN,
    integrations=integrations,
    environment=env("ENV_NAME", default="production"),
    traces_sample_rate=env.float("SENTRY_TRACES_SAMPLE_RATE", default=0.0),
    # Profiling continu (carte #111) : quand une requete met plusieurs
    # secondes, la trace dit QUELLE requete, le profil dit OU le temps est
    # passe. C'est ce qui permet de distinguer "notre code est lent" de
    # "le process attendait une page memoire". Necessite traces_sample_rate
    # > 0 en mode "trace". Defaut 0 = desactive, on l'active par env var
    # le temps de l'investigation.
    profile_session_sample_rate=env.float(
        "SENTRY_PROFILE_SESSION_SAMPLE_RATE", default=0.0
    ),
    profile_lifecycle=env("SENTRY_PROFILE_LIFECYCLE", default="trace"),
    before_send=filter_sentry_events,
)

# CELERY
CELERY_BROKER_URL = env("DJANGO_CELERY_BROKER_URL")
CELERY_RESULT_BACKEND = env("DJANGO_CELERY_BROKER_URL")
CELERY_CACHE_BACKEND = "django-cache"


# Your stuff...
# ------------------------------------------------------------------------------

SELF_DECLARATION_FORM_ID = env("DJANGO_SELF_DECLARATION_FORM_ID", default="")

TRANSFER_EVAL_EMAIL_FORM_ID = env("DJANGO_TRANSFER_EVAL_EMAIL_FORM_ID", default="")

# nitrates(securite): OTP admin (F4, refs #150). Défaut True (sécurisé), mais
# pilotable par env pour les environnements de test/UAT où les comptes n'ont pas
# encore de device TOTP provisionné (sinon boucle de login post-ProConnect).
# En prod : ne PAS positionner la var (reste True). REVERT_AT_MERGE_TIME_FOR_UPSTREAM_ENVERGO
ADMIN_OTP_REQUIRED = env.bool("DJANGO_ADMIN_OTP_REQUIRED", default=True)

# This should never be used, it's better to use the more specific `FROM_EMAIL` setting below
# However, in we were to forget to manually set the `from` header in an outgoing email,
# this would be the default value used by Django.
# So it's best to make sure this value stays valid.
DEFAULT_FROM_EMAIL = env(
    "DJANGO_DEFAULT_FROM_EMAIL", default="Envergo <contact@envergo.beta.gouv.fr>"
)

FROM_EMAIL = {
    "amenagement": {
        "default": "Envergo <contact@envergo.beta.gouv.fr>",
        "admin": "Admin Envergo <admin@envergo.beta.gouv.fr>",
        "accounts": "Envergo <comptes@envergo.beta.gouv.fr>",
        "evaluations": "Avis Envergo <avis@envergo.beta.gouv.fr>",
    },
    "haie": {
        "default": "Guichet unique de la haie <contact@haie.beta.gouv.fr>",
        "accounts": "Guichet unique de la haie <comptes@haie.beta.gouv.fr>",
    },
}

SERVER_EMAIL = env("DJANGO_SERVER_EMAIL", default=FROM_EMAIL["amenagement"]["admin"])

# Politique CSP resserrée au périmètre réel de nitrates (#261).
#
# On N'hérite PAS des origines Envergo (crisp.chat, sentry-cdn,
# demarches-simplifiees...) : le fork nitrates n'utilise aucun de ces services.
# On n'autorise que ce que le simulateur appelle réellement, pour ne pas
# élargir la surface d'attaque par défaut.
#
# Surface réseau externe réelle (audit des templates + JS du simulateur) :
#   - data.geopf.fr        : tuiles carto IGN/Géoplateforme (WMTS) + géocodage
#   - api-adresse.data.gouv.fr, geo.api.gouv.fr : autocomplétion / commune (BAN)
#   - Cellar S3            : médias (captures de validation)
#   - sentry.incubateur.net : monitoring erreurs
#   - Matomo beta.gouv     : stats (à implémenter prochainement, autorisé en amont)
# Tout le reste (scripts, styles, fonts) est servi en propre ('self').
#
# Scripts inline : PAS de 'unsafe-inline' dans script-src. Chaque <script>
# inline des gabarits porte nonce="{{ csp_nonce }}" (context processor
# envergo.utils.context_processors.csp), et CSP.NONCE est remplacé par le
# nonce de la requête dans l'en-tête. Un <script> inline sans nonce est
# bloqué : en ajouter un sans l'attribut casse la page en production (le test
# test_csp_nonce_pages le détecte sur les pages publiques).
# Côté styles, 'unsafe-inline' reste dans style-src (attributs style= et
# <style> des gabarits, feuille d'indicateurs htmx) : chantier séparé.
#
# L'admin (éditeur YAML CodeMirror via cdnjs) élargit cette politique
# au cas par cas via csp_update, pas ici — cf. views_admin_yaml.
_GEOPF = "https://data.geopf.fr"  # IGN / Géoplateforme (carto + géocodage)
_BAN = "https://api-adresse.data.gouv.fr"  # Base Adresse Nationale
_GEO_API = "https://geo.api.gouv.fr"  # Reverse commune
# Médias de l'app de validation (captures Miro / YAML viewer / Playwright).
# DEUX formes nécessaires : Cellar adresse le bucket EN CHEMIN
# (`cellar-c2.services.clever-cloud.com/bucket-nitrates/...`), pas en
# sous-domaine. Or en CSP `*.domaine` ne couvre PAS `domaine` lui-même.
# Ne pas "simplifier" en retirant l'une des deux : la forme nue seule
# casserait un futur bucket en sous-domaine, le wildcard seul bloque tout
# aujourd'hui.
_CELLAR_S3 = "https://cellar-c2.services.clever-cloud.com"
_CELLAR_S3_SUB = "https://*.cellar-c2.services.clever-cloud.com"
_SENTRY = "https://sentry.incubateur.net"  # Monitoring erreurs (loader JS + envoi)
_MATOMO = "https://*.beta.gouv.fr"  # Stats Matomo (à venir)

_CSP_POLICY = {
    "default-src": [CSP.SELF],
    "script-src": [CSP.SELF, CSP.NONCE, _SENTRY, _MATOMO],
    "connect-src": [CSP.SELF, _GEOPF, _BAN, _GEO_API, _SENTRY, _MATOMO],
    "style-src": [CSP.SELF, CSP.UNSAFE_INLINE],
    "img-src": [CSP.SELF, _GEOPF, _CELLAR_S3, _CELLAR_S3_SUB, "data:", _MATOMO],
    "font-src": [CSP.SELF],
    "media-src": [CSP.SELF, _CELLAR_S3, _CELLAR_S3_SUB],
    "frame-src": [CSP.SELF, _MATOMO],  # iframe opt-out CNIL Matomo
    "worker-src": [CSP.SELF, "blob:"],
    "object-src": [CSP.NONE],
    "base-uri": [CSP.SELF],
    "form-action": [CSP.SELF],
    "report-uri": "/csp/reports/",
}

# Enforce la politique (header Content-Security-Policy). Peut être basculé en
# report-only seul via DJANGO_SECURE_CSP_ENFORCE=false en cas de régression.
if env.bool("DJANGO_SECURE_CSP_ENFORCE", default=True):
    SECURE_CSP = _CSP_POLICY
else:
    SECURE_CSP = {}

SECURE_CSP_REPORT_ONLY = _CSP_POLICY

RATELIMIT_IP_META_KEY = "HTTP_X_REAL_IP"

# Rempart (#641) : le routeur Scalingo est le seul proxy devant Django, il
# ajoute l'IP du client en dernière position de X-Forwarded-For. Une valeur
# posée par le client lui-même reste en tête et n'est jamais prise en compte.
REMPART["trusted_proxies"] = {"hops": 1}  # noqa: F405

HASH_SALT_KEY = env.str("DJANGO_HASH_SALT_KEY")

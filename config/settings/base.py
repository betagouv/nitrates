"""
Base settings to build other settings files upon.
"""

from pathlib import Path

import environ

ROOT_DIR = Path(__file__).resolve(strict=True).parent.parent.parent
# envergo/
APPS_DIR = ROOT_DIR / "envergo"
env = environ.Env()

READ_DOT_ENV_FILE = env.bool("DJANGO_READ_DOT_ENV_FILE", default=False)
if READ_DOT_ENV_FILE:
    # OS environment variables take precedence over variables from .env
    env.read_env(str(ROOT_DIR / ".env"))

# GENERAL
# ------------------------------------------------------------------------------
# https://docs.djangoproject.com/en/dev/ref/settings/#debug
DEBUG = env.bool("DJANGO_DEBUG", default=False)
# Local time zone. Choices are
# http://en.wikipedia.org/wiki/List_of_tz_zones_by_name
# though not all of them may be available with every OS.
# In Windows, this must be set to your system time zone.
TIME_ZONE = "Europe/Paris"
# https://docs.djangoproject.com/en/dev/ref/settings/#language-code
LANGUAGE_CODE = "fr-fr"
# https://docs.djangoproject.com/en/dev/ref/settings/#use-i18n
USE_I18N = True
# https://docs.djangoproject.com/en/dev/ref/settings/#use-tz
USE_TZ = True
# https://docs.djangoproject.com/en/dev/ref/settings/#locale-paths
LOCALE_PATHS = [str(ROOT_DIR / "locale")]

# DATABASES
# ------------------------------------------------------------------------------
# https://docs.djangoproject.com/en/dev/ref/settings/#databases
DATABASES = {"default": env.db("DATABASE_URL")}
DATABASES["default"]["ATOMIC_REQUESTS"] = True
DATABASES["default"]["ENGINE"] = "django.contrib.gis.db.backends.postgis"

# URLS
# ------------------------------------------------------------------------------
# https://docs.djangoproject.com/en/dev/ref/settings/#root-urlconf
# SetUrlConfBasedOnSite middleware will override the urlConf based on the site for a request context
ROOT_URLCONF = "config.urls_amenagement"
# https://docs.djangoproject.com/en/dev/ref/settings/#wsgi-application
WSGI_APPLICATION = "config.wsgi.application"

# APPS
# ------------------------------------------------------------------------------
DJANGO_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.sites",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    # "django.contrib.admin",  # it's overriden below
    "django.forms",
    "django.contrib.gis",
    "django.contrib.sitemaps",
]
THIRD_PARTY_APPS = [
    "phonenumber_field",
    "leaflet",
    "localflavor",
    "django_otp",
    "django_otp.plugins.otp_totp",
]

LOCAL_APPS = [
    "envergo.contrib",
    "envergo.users.apps.UsersConfig",
    "envergo.pages",
    "envergo.evaluations",
    "envergo.geodata",
    "envergo.stats",
    "envergo.moulinette",
    "envergo.analytics",
    "envergo.confs.apps.ConfsConfig",
    "envergo.admin.config.EnvergoAdminConfig",
    "envergo.urlmappings",
    "envergo.hedges",
    "envergo.petitions",
    "envergo.demos",
    "envergo.nitrates",
]
# https://docs.djangoproject.com/en/dev/ref/settings/#installed-apps
INSTALLED_APPS = DJANGO_APPS + THIRD_PARTY_APPS + LOCAL_APPS

# MIGRATIONS
# ------------------------------------------------------------------------------
# https://docs.djangoproject.com/en/dev/ref/settings/#migration-modules
MIGRATION_MODULES = {"sites": "envergo.contrib.sites.migrations"}

# AUTHENTICATION
# ------------------------------------------------------------------------------
# https://docs.djangoproject.com/en/dev/ref/settings/#authentication-backends
AUTHENTICATION_BACKENDS = [
    "envergo.users.backends.AuthBackend",
]
# https://docs.djangoproject.com/en/dev/ref/settings/#auth-user-model
AUTH_USER_MODEL = "users.User"
# https://docs.djangoproject.com/en/dev/ref/settings/#login-redirect-url
LOGIN_REDIRECT_URL = "home"
AMENAGEMENT_LOGIN_REDIRECT_URL = "home"
HAIE_LOGIN_REDIRECT_URL = "petition_project_list"
# https://docs.djangoproject.com/en/dev/ref/settings/#login-url
LOGIN_URL = "login"

# PROCONNECT (SSO admin nitrates)
# ------------------------------------------------------------------------------
# Active si :
#   - PROCONNECT_CLIENT_ID + PROCONNECT_CLIENT_SECRET sont definis, ET
#   - DJANGO_PROCONNECT_DISABLED n'est pas a True.
# Sinon no-op total : la lib n'est meme pas installee dans INSTALLED_APPS,
# et la connexion admin retombe sur le form user/pass Django classique.
# Le toggle DJANGO_PROCONNECT_DISABLED permet de bypasser ProConnect en
# local meme si on a accidentellement charge des credentials staging.
# Cf. https://partenaires.proconnect.gouv.fr/
PROCONNECT_CLIENT_ID = env("PROCONNECT_CLIENT_ID", default="")
PROCONNECT_CLIENT_SECRET = env("PROCONNECT_CLIENT_SECRET", default="")
PROCONNECT_DOMAIN = env("PROCONNECT_DOMAIN", default="fca.integ01.dev-agentconnect.fr")
PROCONNECT_ENABLED = bool(
    PROCONNECT_CLIENT_ID and PROCONNECT_CLIENT_SECRET
) and not env.bool("DJANGO_PROCONNECT_DISABLED", default=False)

if PROCONNECT_ENABLED:
    INSTALLED_APPS += ["mozilla_django_oidc"]
    AUTHENTICATION_BACKENDS = [
        "envergo.nitrates.auth.ProConnectBackend",
    ] + AUTHENTICATION_BACKENDS

    # mozilla-django-oidc settings derives de PROCONNECT_DOMAIN.
    # Endpoints ProConnect : voir
    # https://{PROCONNECT_DOMAIN}/api/v2/.well-known/openid-configuration
    OIDC_RP_CLIENT_ID = PROCONNECT_CLIENT_ID
    OIDC_RP_CLIENT_SECRET = PROCONNECT_CLIENT_SECRET
    OIDC_RP_SIGN_ALGO = "RS256"
    OIDC_RP_SCOPES = "openid given_name usual_name email"
    OIDC_OP_AUTHORIZATION_ENDPOINT = f"https://{PROCONNECT_DOMAIN}/api/v2/authorize"
    OIDC_OP_TOKEN_ENDPOINT = f"https://{PROCONNECT_DOMAIN}/api/v2/token"
    OIDC_OP_USER_ENDPOINT = f"https://{PROCONNECT_DOMAIN}/api/v2/userinfo"
    OIDC_OP_JWKS_ENDPOINT = f"https://{PROCONNECT_DOMAIN}/api/v2/jwks"
    OIDC_OP_LOGOUT_ENDPOINT = f"https://{PROCONNECT_DOMAIN}/api/v2/session/end"
    # Apres login OIDC reussi, on retombe sur l'admin Django. Le chemin
    # exact (incluant le prefixe secret en prod) est calcule plus bas une
    # fois ADMIN_URL connu, cf. section ADMIN.

# Faille pentest F1 (2026-06-18) : le formulaire user/pass de /admin/login/
# reste un fallback qui CONTOURNE ProConnect si l'IdP tombe. Quand cette option
# est True, l'AdminSite refuse explicitement (403) le login par mot de passe :
# seul ProConnect (via /oidc/) peut authentifier.
#
# DEFAUT = True (secure-by-default) : on FERME le fallback partout, et chaque
# environnement qui a besoin du form mot de passe (dev/local, test, ci) le
# REOUVRE explicitement en posant le flag a False. Pilotable par la variable
# d'env DJANGO_ADMIN_PASSWORD_LOGIN_DISABLED. En prod, un garde-fou
# (production.py) exige en plus PROCONNECT_ENABLED quand le flag est True.
ADMIN_PASSWORD_LOGIN_DISABLED = env.bool(
    "DJANGO_ADMIN_PASSWORD_LOGIN_DISABLED", default=True
)

# PASSWORDS
# ------------------------------------------------------------------------------
# https://docs.djangoproject.com/en/dev/ref/settings/#password-hashers
PASSWORD_HASHERS = [
    # https://docs.djangoproject.com/en/dev/topics/auth/passwords/#using-argon2-with-django
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher",
    "django.contrib.auth.hashers.BCryptSHA256PasswordHasher",
]
# https://docs.djangoproject.com/en/dev/ref/settings/#auth-password-validators
AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"
    },
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# MIDDLEWARE
# ------------------------------------------------------------------------------
# https://docs.djangoproject.com/en/dev/ref/settings/#middleware
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "envergo.middleware.csp.ContentSecurityPolicyMiddleware",
    # REVERT_AT_MERGE_TIME_FOR_UPSTREAM_ENVERGO
    # Headers de securite complementaires (Permissions-Policy, CORP) non geres
    # nativement par Django 4.2. Findings ZAP DashLord #265.
    "envergo.nitrates.middleware.SecurityHeadersMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "envergo.contrib.middleware.SetUrlConfBasedOnSite",
    "envergo.middleware.rate_limiting.RateLimitingMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # REVERT_AT_MERGE_TIME_FOR_UPSTREAM_ENVERGO
    # Staging nitrates ferme : tant qu'on n'ouvre pas le simulateur au
    # public, lockdown derriere auth Django admin. A retirer le jour de
    # la mise en ligne publique.
    "envergo.contrib.middleware.RequireLoginEverywhere",
    "django_otp.middleware.OTPMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    # "django.middleware.common.BrokenLinkEmailsMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "envergo.analytics.middleware.SetVisitorIdCookie",
    "envergo.analytics.middleware.HandleMtmValues",
    "envergo.petitions.middleware.HandleInvitationTokenMiddleware",
]

# REMPART (carte #641)
# ------------------------------------------------------------------------------
# Défense active (betagouv/django-rempart) : limitation de débit partagée,
# score et bannissement d'IP, inspection des requêtes (packs maison et OWASP
# CRS), réputation d'IP, pays, bots vérifiés. Tout part en OBSERVATION
# (« shadow ») : Rempart journalise ce qu'il aurait bloqué, ne bloque rien.
# Le passage en blocage se fait module par module depuis l'admin (page
# Protection), une fois les faux positifs vérifiés sur le trafic réel.
#
# L'app reste installée dans tous les cas (tables, admin). Le middleware est
# retiré si DJANGO_REMPART_ENABLED=False : coupe-circuit sans redéploiement de
# code, il suffit de changer la variable et de redémarrer.
REMPART_ENABLED = env.bool("DJANGO_REMPART_ENABLED", default=True)
INSTALLED_APPS += ["django_rempart"]
if REMPART_ENABLED:
    # Après AuthenticationMiddleware : Rempart reconnaît l'équipe connectée
    # (staff), dont le trafic est journalisé sans remplir la file « À
    # examiner ». Avant RequireLoginEverywhere : les requêtes anonymes
    # redirigées par le verrou sont inspectées elles aussi. WhiteNoise sert
    # les statiques plus haut, Rempart ne les voit pas.
    MIDDLEWARE.insert(
        MIDDLEWARE.index("django.contrib.auth.middleware.AuthenticationMiddleware") + 1,
        "django_rempart.middleware.RempartMiddleware",
    )

REMPART = {
    # Sans proxy devant Django (local), seule REMOTE_ADDR fait foi. Sur
    # Scalingo, production.py déclare le routeur comme proxy de confiance.
    "trusted_proxies": {},
    # Base indisponible : on laisse passer, on journalise.
    "fail_mode": "open",
    "modules": {
        "ratelimit": {
            "mode": "shadow",
            # Nombre total de workers gunicorn de la flotte, qui borne le
            # dépassement des seuils entre workers. Prod et staging : 2
            # conteneurs de 2 workers, et l'autoscaler de la prod peut en
            # ajouter. Surestimer ne coûte que quelques requêtes SQL de plus
            # près du seuil ; sous-estimer laisse fuir la limite.
            "workers": 8,
            "rules": [
                # Formulaire de retour : seul POST public du simulateur.
                {"path": "/api/retour/", "method": "POST", "key": "ip", "rate": "10/m"},
                # Mesure de l'encart d'avis (#722) : 2 POST au plus par page.
                {
                    "path": "/api/mesure-avis/",
                    "method": "POST",
                    "key": "ip",
                    "rate": "30/m",
                },
                # Connexion ProConnect (admin).
                {"path": "/oidc/", "key": "ip", "rate": "30/m"},
                # Couches cartographiques, les plus coûteuses côté Postgres.
                {"path": "/geojson/", "key": "ip", "rate": "120/m"},
                {"path": "*", "key": "ip", "rate": "300/m"},
                {"path": "*", "key": "subnet24", "rate": "1500/m"},
            ],
        },
        "ban": {
            "mode": "shadow",
            "threshold": 100,
            "half_life_seconds": 3600,
            # Une erreur serveur vient d'abord de nous : à 50 (défaut de
            # Rempart), deux 5xx suffisaient à bannir un agriculteur.
            "response_weights": {"5xx": 10},
        },
        "regex": {
            "mode": "shadow",
            "paranoia": 1,
            # Packs maison et OWASP CRS : tous en observation.
            "packs": {
                pack: "shadow"
                for pack in (
                    "sqli",
                    "xss",
                    "ssti",
                    "cmdi",
                    "traversal",
                    "ssrf_oast",
                    "log4shell",
                    "sensitive_probe",
                    "tool_signature",
                    "http_method",
                    # Sondes visant d'autres piles que la nôtre (Rempart
                    # 0.2.0rc2) : PHP, Java, ASP, archives et sauvegardes,
                    # fichiers de configuration, /.well-known/ hors liste,
                    # API de LLM, outils d'infrastructure, méthodes hors liste.
                    "foreign_stack",
                    "backup_file",
                    "config_file",
                    "well_known",
                    "llm_probe",
                    "infra_probe",
                    "method_allowlist",
                )
            },
            # Le serveur MCP (flag NITRATES_MCP) accepte DELETE pour clore une
            # session. Le reste du site : GET, HEAD, POST, OPTIONS.
            "allowed_methods_by_path": {"/mcp": ["DELETE"]},
            "crs_paranoia": 1,
            "crs_default_mode": "shadow",
            "crs_version": "v4.30.0",
        },
        # Couche positive : contrats déclarés sur /api/retour/ (views_retour)
        # et /api/mesure-avis/ (views_mesure_avis).
        "meurtriere": {"mode": "shadow", "schema_mode": "shadow"},
        "reputation": {
            "mode": "shadow",
            "lists": {
                "spamhaus_drop": "ban",
                "firehol_l1": {"signal": 40},
                "tor_exits": "shadow",
            },
        },
        # Aucun pays bloqué tant que le trafic réel n'a pas été observé.
        "pays": {"mode": "shadow", "blocked_countries": [], "action": "ban"},
        # Robots d'indexation et assistants IA : le simulateur leur est ouvert
        # (robots.txt, llms.txt), Rempart vérifie qu'ils sont authentiques.
        "saufconduit": {
            "mode": "shadow",
            "operators": ["google", "bing", "openai", "perplexity", "mistral"],
        },
        # Pas de mise à jour des sources dans les workers web : celle de DB-IP
        # monte à ~560 Mo et a saturé le conteneur de 512 Mo de dev (502,
        # 30/11/2026). Les sources (CRS hebdo, DB-IP mensuel, listes et plages
        # de bots quotidiennes) sont rafraîchies par cron.json, dans un
        # conteneur à part (rempart_update_sources).
        "planificateur": {"mode": "off"},
    },
    # Purge quotidienne par cron.json (rempart_purge).
    "retention": {"events": "30d", "ledger": "7d"},
}

# STATIC
# ------------------------------------------------------------------------------
# https://docs.djangoproject.com/en/dev/ref/settings/#static-root
STATIC_ROOT = str(ROOT_DIR / "staticfiles")
# https://docs.djangoproject.com/en/dev/ref/settings/#static-url
STATIC_URL = "/static/"
# https://docs.djangoproject.com/en/dev/ref/contrib/staticfiles/#std:setting-STATICFILES_DIRS
STATICFILES_DIRS = [str(APPS_DIR / "static"), str(ROOT_DIR / "node_modules")]
# https://docs.djangoproject.com/en/dev/ref/contrib/staticfiles/#staticfiles-finders
STATICFILES_FINDERS = [
    "django.contrib.staticfiles.finders.FileSystemFinder",
    "django.contrib.staticfiles.finders.AppDirectoriesFinder",
]

# MEDIA
# ------------------------------------------------------------------------------
# https://docs.djangoproject.com/en/dev/ref/settings/#media-root
MEDIA_ROOT = str(APPS_DIR / "media")
# https://docs.djangoproject.com/en/dev/ref/settings/#media-url
MEDIA_URL = "/media/"

# TEMPLATES
# ------------------------------------------------------------------------------
# https://docs.djangoproject.com/en/dev/ref/settings/#templates
TEMPLATES = [
    {
        # https://docs.djangoproject.com/en/dev/ref/settings/#std:setting-TEMPLATES-BACKEND
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        # https://docs.djangoproject.com/en/dev/ref/settings/#template-dirs
        "DIRS": [str(APPS_DIR / "templates")],
        "OPTIONS": {
            # https://docs.djangoproject.com/en/dev/ref/settings/#template-loaders
            # https://docs.djangoproject.com/en/dev/ref/templates/api/#loader-types
            "loaders": [
                "django.template.loaders.filesystem.Loader",
                "django.template.loaders.app_directories.Loader",
            ],
            # https://docs.djangoproject.com/en/dev/ref/settings/#template-context-processors
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.template.context_processors.i18n",
                "django.template.context_processors.media",
                "django.template.context_processors.static",
                "django.template.context_processors.tz",
                "django.contrib.messages.context_processors.messages",
                # Nonce CSP des <script> inline (backport Django 6.0).
                # REVERT_AT_MERGE_TIME_FOR_UPSTREAM_ENVERGO
                "envergo.utils.context_processors.csp",
                "envergo.utils.context_processors.settings_context",
                "envergo.utils.context_processors.multi_sites_context",
                "envergo.utils.context_processors.newsletter_context",
                "envergo.analytics.context_processors.analytics",
                "envergo.analytics.context_processors.visitor_id",
                "envergo.evaluations.context_processors.request_eval_context",
            ],
        },
    }
]
# https://github.com/jazzband/django-debug-toolbar/issues/1550
SILENCED_SYSTEM_CHECKS = ["debug_toolbar.W006"]

# https://docs.djangoproject.com/en/dev/ref/settings/#form-renderer
FORM_RENDERER = "django.forms.renderers.TemplatesSetting"

# http://django-crispy-forms.readthedocs.io/en/latest/install.html#template-packs
CRISPY_TEMPLATE_PACK = "bootstrap4"

# FIXTURES
# ------------------------------------------------------------------------------
# https://docs.djangoproject.com/en/dev/ref/settings/#fixture-dirs
FIXTURE_DIRS = (str(APPS_DIR / "fixtures"),)

# SECURITY
# ------------------------------------------------------------------------------
# https://docs.djangoproject.com/en/dev/ref/settings/#session-cookie-httponly
SESSION_COOKIE_HTTPONLY = True
# https://docs.djangoproject.com/en/dev/ref/settings/#csrf-cookie-httponly
CSRF_COOKIE_HTTPONLY = True
# https://docs.djangoproject.com/en/dev/ref/settings/#secure-browser-xss-filter
SECURE_BROWSER_XSS_FILTER = True
# https://docs.djangoproject.com/en/dev/ref/settings/#x-frame-options
X_FRAME_OPTIONS = "DENY"

# EMAIL
# ------------------------------------------------------------------------------
# https://docs.djangoproject.com/en/dev/ref/settings/#email-backend
EMAIL_BACKEND = env(
    "DJANGO_EMAIL_BACKEND",
    default="django.core.mail.backends.smtp.EmailBackend",
)
# https://docs.djangoproject.com/en/dev/ref/settings/#email-timeout
EMAIL_TIMEOUT = 5

# ADMIN
# ------------------------------------------------------------------------------
# Django Admin URL.
ADMIN_URL = "admin/"

# ProConnect : redirige sur l'admin (chemin secret en prod) apres login OIDC.
# Doit etre defini APRES ADMIN_URL (override eventuel par production.py).
if PROCONNECT_ENABLED:
    LOGIN_REDIRECT_URL = "/" + ADMIN_URL.lstrip("/")
# https://docs.djangoproject.com/en/dev/ref/settings/#admins
ADMINS = [x.split(":") for x in env.list("DJANGO_ADMINS", default=[])]
# https://docs.djangoproject.com/en/dev/ref/settings/#managers
MANAGERS = ADMINS

# LOGGING
# ------------------------------------------------------------------------------
# https://docs.djangoproject.com/en/dev/ref/settings/#logging
# See https://docs.djangoproject.com/en/dev/topics/logging for
# more details on how to customize your logging configuration.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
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
}


# django-compressor
# ------------------------------------------------------------------------------
# https://django-compressor.readthedocs.io/en/latest/quickstart/#installation
INSTALLED_APPS += ["compressor"]
STATICFILES_FINDERS += ["compressor.finders.CompressorFinder"]

# Handle file uploads
STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
    },
    "upload": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
}

# CELERY
if USE_TZ:
    CELERY_TIMEZONE = TIME_ZONE
CELERY_BROKER_URL = env("DJANGO_CELERY_BROKER_URL", default="memory://localhost/")
CELERY_RESULT_BACKEND = "cache"
CELERY_CACHE_BACKEND = "memory"
CELERY_TASK_ALWAYS_EAGER = False
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_TASK_TRACK_STARTED = True


SENTRY_DSN = env("SENTRY_DSN", default="")
SENTRY_KEY = env("SENTRY_KEY", default="")


# Your stuff...
# ------------------------------------------------------------------------------

ANALYTICS = {
    "AMENAGEMENT": {
        "TRACKER_ENABLED": env("DJANGO_AMENAGEMENT_TRACKER_ENABLED", default=False),
        "TRACKER_URL": env("DJANGO_AMENAGEMENT_TRACKER_URL", default=""),
        "SITE_ID": env("DJANGO_AMENAGEMENT_SITE_ID", default=""),
        "SECURITY_TOKEN": env("DJANGO_AMENAGEMENT_MATOMO_SECURITY_TOKEN", default=""),
    },
    "HAIE": {
        "TRACKER_ENABLED": env("DJANGO_HAIE_TRACKER_ENABLED", default=False),
        "TRACKER_URL": env("DJANGO_HAIE_TRACKER_URL", default=""),
        "SITE_ID": env("DJANGO_HAIE_SITE_ID", default=""),
        "SECURITY_TOKEN": env("DJANGO_HAIE_MATOMO_SECURITY_TOKEN", default=""),
    },
    "NITRATES": {
        "TRACKER_ENABLED": env("DJANGO_NITRATES_TRACKER_ENABLED", default=False),
        "TRACKER_URL": env("DJANGO_NITRATES_TRACKER_URL", default=""),
        "SITE_ID": env("DJANGO_NITRATES_SITE_ID", default=""),
        "SECURITY_TOKEN": env("DJANGO_NITRATES_MATOMO_SECURITY_TOKEN", default=""),
    },
}

DEFAULT_AUTO_FIELD = "django.db.models.AutoField"

PHONENUMBER_DEFAULT_REGION = "FR"

LEAFLET_CONFIG = {
    "TILES": "http://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png",
    "DEFAULT_CENTER": (47, 1.7),
    "DEFAULT_ZOOM": 6,
    "MIN_ZOOM": 5,
    "MAX_ZOOM": 19,
    # Attribution sans le drapeau ajoute par defaut par Leaflet 1.9.
    "ATTRIBUTION_PREFIX": '<a href="https://leafletjs.com">Leaflet</a>',
}

ENVERGO_REFERENCE_LENGTH = 6

URLMAPPING_KEY_LENGTH = 6

VISITOR_COOKIE_NAME = "visitorid"

# The max number of files that can be uploaded with a single evaluation request
MAX_EVALREQ_FILES = 25
MAX_EVALREQ_FILESIZE = 50

TEST_EMAIL = "test@test.fr"


# Third party integration settings

MATTERMOST_ENDPOINT_AMENAGEMENT = env("DJANGO_MATTERMOST_ENDPOINT", default=None)
MATTERMOST_ENDPOINT_HAIE = env("DJANGO_MATTERMOST_ENDPOINT_HAIE", default=None)

NOTION_SECRET = env("DJANGO_NOTION_SECRET", default=None)
NOTION_DATABASE_ID = env("DJANGO_NOTION_DATABASE_ID", default=None)

MATOMO_EVALREQ_DIMENSION_ID = 1
MATOMO_SIMULATION_DIMENSION_ID = 2

CRISP = {
    "AMENAGEMENT": {
        "CHATBOX_ENABLED": env("DJANGO_CRISP_CHATBOX_ENABLED", default=False),
        "WEBSITE_ID": env("DJANGO_CRISP_WEBSITE_ID", default=None),
        "EVALUATION_SCENARIO_ID": env(
            "DJANGO_CRISP_EVALUATION_SCENARIO_ID", default=None
        ),
    },
    "HAIE": {
        "CHATBOX_ENABLED": env("DJANGO_CRISP_HAIE_CHATBOX_ENABLED", default=False),
        "WEBSITE_ID": env("DJANGO_CRISP_HAIE_WEBSITE_ID", default=None),
    },
}

SELF_DECLARATION_FORM_ID = "mDzXgX"

TRANSFER_EVAL_EMAIL_FORM_ID = "mDzXgX"

ADMIN_OTP_REQUIRED = False

GEOMETRICIAN_WEBINAR_FORM_URL = env(
    "DJANGO_GEOMETRICIAN_WEBINAR_FORM_URL",
    default="https://app.livestorm.co/p/3e2db81a-a8eb-4684-83e9-9ba999f8bb37/form",
)

# Make.com integration settings
MAKE_COM_WEBHOOK = env(
    "DJANGO_MAKE_COM_WEBHOOK", default=None
)  # webhook for new evaluation requests

MAKE_COM_EVALUATION_EDITION_WEBHOOK = env(
    "DJANGO_MAKE_COM_EVALUATION_EDITION_WEBHOOK",
    default=None,  # webhook for edited evaluations
)


ENVERGO_AMENAGEMENT_DOMAIN = env(
    "DJANGO_ENVERGO_AMENAGEMENT_DOMAIN", default="envergo.beta.gouv.fr"
)
ENVERGO_HAIE_DOMAIN = env("DJANGO_ENVERGO_HAIE_DOMAIN", default="haie.beta.gouv.fr")
ENVERGO_NITRATES_DOMAIN = env(
    "DJANGO_ENVERGO_NITRATES_DOMAIN", default="nitrates.beta.gouv.fr"
)

# REVERT_AT_MERGE_TIME_FOR_UPSTREAM_ENVERGO
# Lockdown staging : si True, RequireLoginEverywhere middleware redirige
# toute requete anonyme vers /admin/login/. A retirer (avec le middleware)
# le jour de l'ouverture publique.
LOCKDOWN_BEHIND_LOGIN = env.bool("DJANGO_LOCKDOWN_BEHIND_LOGIN", default=False)
# Repertoire des specs YAML de l'arbre nitrates (grammaire, referentiels, arbres
# PAN/PAR). En dev local on monte les specs externes via docker-compose.override
# avec NITRATES_SPECS_DIR=/specs. Quand les specs seront stables et committees
# elles vivront dans envergo/nitrates/specs/ (default ci-dessous).
NITRATES_SPECS_DIR = env(
    "NITRATES_SPECS_DIR",
    default=str(ROOT_DIR / "envergo" / "nitrates" / "specs"),
)
# Active les panneaux debug du simulateur (resolution catalogue, chemin
# parcouru, result_code, etc.) independamment de DEBUG. Utile en staging
# pour que les intras valident sans avoir DEBUG=True.
NITRATES_FORM_DEBUG_PANELS = env.bool(
    "DJANGO_NITRATES_FORM_DEBUG_PANELS", default=False
)
# REVERT_AT_MERGE_TIME_FOR_UPSTREAM_ENVERGO
# Ouvre le endpoint racine `/` en acces libre aux alpha-testeurs (sans
# ProConnect), avec le bandeau "site en construction" et sans les panneaux
# debug. `/simulateur/` et l'admin restent derriere le lockdown ProConnect.
# Pilote par env var pour pouvoir ouvrir/refermer le root sans redeploy.
NITRATES_ROOT_OUVERT = env.bool("DJANGO_NITRATES_ROOT_OUVERT", default=False)

# POC calculette APLSH + POC Meteo (pages admin exploratoires). Actives sur
# dev seulement : hors flag, les pages repondent 404, leurs liens et
# l'admin des referentiels APLSH disparaissent (la table reste en base).
NITRATES_POC_APLSH = env.bool("DJANGO_NITRATES_POC_APLSH", default=False)

# POC serveur MCP (/mcp/) : expose le simulateur aux assistants
# conversationnels (ChatGPT, Le Chat...). Lecture seule, sans authentification.
# Hors flag, /mcp/ repond 404 et reste sous le lockdown.
NITRATES_MCP = env.bool("DJANGO_NITRATES_MCP", default=False)
# Cartes et calendriers aussi en images PNG dans les reponses MCP, en plus de
# la vue interactive (doublon dans ChatGPT et Claude, utile ailleurs).
NITRATES_MCP_IMAGES_PNG = env.bool("DJANGO_NITRATES_MCP_IMAGES_PNG", default=False)

# Id du board Miro juriste (arbre réglementaire). Sert à construire les
# deeplinks `?moveToWidget=<id>` du dashboard de validation. Snapshot des
# widget_id dans envergo/nitrates/specs/snapshot_miro/arbre_complet/<date>/.
# Configurable car le board peut être dupliqué/refactoré (cf. carte #140).
NITRATES_MIRO_BOARD_ID = env("DJANGO_NITRATES_MIRO_BOARD_ID", default="uXjVG_mixZA=")

# Page statistiques (#517) : date (AAAA-MM-JJ) à partir de laquelle on compte
# les simulations dans Matomo, pour écarter les tests faits avant l'ouverture.
# Vide = les 12 dernières semaines / 12 derniers mois.
NITRATES_STATS_DATE_DEBUT = env("DJANGO_NITRATES_STATS_DATE_DEBUT", default="")

# Mesure d'usage interne du simulateur public (#640, tableau de bord KPI admin).
# L'IP n'est jamais stockee : HMAC avec NITRATES_KPI_CLE_IP (vide = cle derivee
# de SECRET_KEY, les visiteurs ne se recoupent plus si SECRET_KEY change).
NITRATES_KPI_ACTIF = env.bool("DJANGO_NITRATES_KPI_ACTIF", default=True)
NITRATES_KPI_CLE_IP = env("DJANGO_NITRATES_KPI_CLE_IP", default="")
# IP ou reseaux (CIDR) de l'equipe, marques « equipe » et exclus des chiffres.
NITRATES_KPI_IPS_EQUIPE = env.list("DJANGO_NITRATES_KPI_IPS_EQUIPE", default=[])
# Conservation des mesures, en jours (13 mois, recommandation CNIL audience).
NITRATES_KPI_RETENTION_JOURS = env.int(
    "DJANGO_NITRATES_KPI_RETENTION_JOURS", default=395
)

# Sonde d'observabilite infrastructure (carte #111). Vide = routes non montees.
# Les metriques Scalingo ne suffisent pas a diagnostiquer les ralentissements
# intermittents ; cette sonde lit cgroup v2 + PSI dans le container.
NITRATES_PROBE_TOKEN = env("DJANGO_NITRATES_PROBE_TOKEN", default="")

# Echantillonnage continu des metriques infra vers Sentry, en secondes.
# 0 = desactive (defaut). 30 s donne un historique exploitable sans noyer
# le quota Sentry : ~2 points/minute/worker.
NITRATES_TELEMETRY_INTERVAL = env.int("DJANGO_NITRATES_TELEMETRY_INTERVAL", default=0)

# Notifications des avis utilisateurs (#723). Quatre flags independants, tous
# coupes par defaut : un avis recu (note et/ou commentaire) et le rapport
# hebdo du lundi, chacun par email et/ou par Tchap.
NITRATES_NOTIF_AVIS_EMAIL = env.bool("DJANGO_NITRATES_NOTIF_AVIS_EMAIL", default=False)
NITRATES_NOTIF_AVIS_TCHAP = env.bool("DJANGO_NITRATES_NOTIF_AVIS_TCHAP", default=False)
NITRATES_NOTIF_HEBDO_EMAIL = env.bool(
    "DJANGO_NITRATES_NOTIF_HEBDO_EMAIL", default=False
)
NITRATES_NOTIF_HEBDO_TCHAP = env.bool(
    "DJANGO_NITRATES_NOTIF_HEBDO_TCHAP", default=False
)
# Tchap : ne poster que les avis avec un commentaire (salon d'equipe, pas de
# spam), les notes seules restent dans le mail et le rapport hebdo.
NITRATES_NOTIF_AVIS_TCHAP_COMMENTES_SEULEMENT = env.bool(
    "DJANGO_NITRATES_NOTIF_AVIS_TCHAP_COMMENTES_SEULEMENT", default=False
)
# Plafond d'avis notifies par heure, contre un remplissage en masse du
# formulaire. Au dela on ne notifie plus, le rapport hebdo les reprend.
# Compteur dans le cache, donc par process avec LocMemCache (x workers).
NITRATES_NOTIF_AVIS_MAX_PAR_HEURE = env.int(
    "DJANGO_NITRATES_NOTIF_AVIS_MAX_PAR_HEURE", default=30
)
# Email : connexion Brevo dediee a ces notifications, le reste de l'app garde
# son EMAIL_BACKEND. Sans cle, rien ne part.
NITRATES_NOTIF_EMAIL_BACKEND = env(
    "DJANGO_NITRATES_NOTIF_EMAIL_BACKEND",
    default="anymail.backends.brevo.EmailBackend",
)
NITRATES_BREVO_API_KEY = env("DJANGO_NITRATES_BREVO_API_KEY", default="")
NITRATES_NOTIF_EMAIL_DESTINATAIRES = env.list(
    "DJANGO_NITRATES_NOTIF_EMAIL_DESTINATAIRES", default=["nitrates@beta.gouv.fr"]
)
NITRATES_NOTIF_EMAIL_EXPEDITEUR = env(
    "DJANGO_NITRATES_NOTIF_EMAIL_EXPEDITEUR",
    default="Nitrabot <bot-nitrates@beta.gouv.fr>",  # expediteur verifie sur Brevo
)
# Tchap : bot a nous (compte Tchap ordinaire), qui poste dans le salon par
# l'API Matrix. Sans jeton ou sans salon, rien ne part. Salon des notifs
# fonctionnelles (avis), en prod celui de l'equipe ; les notifs techniques
# iront plus tard dans un autre salon.
NITRATES_TCHAP_HOMESERVER = env(
    "DJANGO_NITRATES_TCHAP_HOMESERVER",
    default="https://matrix.agent.dinum.tchap.gouv.fr",
)
NITRATES_TCHAP_SALON = env("DJANGO_NITRATES_TCHAP_SALON", default="")
NITRATES_TCHAP_JETON = env("DJANGO_NITRATES_TCHAP_JETON", default="")

CONTACT_TEAM_ANCHOR = "#contact-accordion-2-equipe"
CONTACT_DOSSIER_ANCHOR = "#contact-accordion-3-dossier"

MAX_HEDGES_DRAWING_TO_REMOVE_TOTAL_LENGTH = env.int(
    "MAX_HEDGES_DRAWING_TO_REMOVE_TOTAL_LENGTH", default=10000
)  # meters

DEMARCHES_SIMPLIFIEES = {
    # Documentation API de pré-remplissage :
    # https://doc.demarches-simplifiees.fr/pour-aller-plus-loin/api-de-preremplissage
    "ENABLED": env("DJANGO_DEMARCHES_SIMPLIFIEES_ENABLED", default=False),
    "DOSSIER_BASE_URL": "https://www.demarches-simplifiees.fr",
    "PRE_FILL_API_URL": env(
        "DJANGO_DEMARCHE_SIMPLIFIE_PRE_FILL_API_URL",
        default="https://www.demarches-simplifiees.fr/api/public/v1/",
    ),
    "GRAPHQL_API_URL": env(
        "DJANGO_DEMARCHE_SIMPLIFIE_GRAPHQL_API_URL",
        default="https://www.demarches-simplifiees.fr/api/v2/graphql",
    ),
    "GRAPHQL_API_BEARER_TOKEN": env("DJANGO_DEMARCHE_SIMPLIFIEE_TOKEN", default=None),
    "DOSSIER_DOMAIN_BLACK_LIST": env.list(
        "DJANGO_DOSSIER_DOMAIN_BLACK_LIST", default=[]
    ),
    "INSTRUCTEUR_ID": env("DJANGO_DEMARCHE_SIMPLIFIEE_INSTRUCTEUR_ID", default=None),
    "AUTOMATIC_SENDER_EMAIL": "contact@demarche.numerique.gouv.fr",
}

OPS_MATTERMOST_HANDLERS = env.list("DJANGO_OPS_MATTERMOST_HANDLERS", default=[])
CONFIG_MATTERMOST_HANDLERS = env.list("DJANGO_CONFIG_MATTERMOST_HANDLERS", default=[])

BREVO = {
    "API_URL": env("BREVO_API_URL", default="https://api.brevo.com/v3/"),
    "API_KEY": env("BREVO_API_KEY", default=None),
    "NEWSLETTER_LISTS": {
        "instructeur": env("BREVO_NEWSLETTER_LIST_INSTRUCTEUR", default=None),
        "amenageur": env("BREVO_NEWSLETTER_LIST_AMENAGEUR", default=None),
        "geometre": env("BREVO_NEWSLETTER_LIST_GEOMETRE", default=None),
        "bureau": env("BREVO_NEWSLETTER_LIST_BUREAU", default=None),
        "architecte": env("BREVO_NEWSLETTER_LIST_ARCHITECTE", default=None),
        "particulier": env("BREVO_NEWSLETTER_LIST_PARTICULIER", default=None),
        "autre": env("BREVO_NEWSLETTER_LIST_AUTRE", default=None),
    },
    "NEWSLETTER_DOUBLE_OPT_IN_TEMPLATE_ID": env(
        "BREVO_NEWSLETTER_DOUBLE_OPT_IN_TEMPLATE_ID", default=None
    ),
}

GUH_DATA_EXPORT_TEMPLATE = APPS_DIR.joinpath(
    "static/gpkg/hedge_data_export_template.gpkg"
)

FROM_EMAIL = {
    "amenagement": {
        "default": "contact@amenagement.local",
        "admin": "admin@amenagement.local",
        "accounts": "comptes@amenagement.local",
        "evaluations": "avis@amenagement.local",
    },
    "haie": {
        "default": "contact@haie.local",
        "accounts": "comptes@haie.local",
    },
}

HAIE_FAQ_URLS = {
    "SERVICE_USERS": "https://aide.haie.beta.gouv.fr",  # noqa: E501
    "INSTRUCTORS": "https://equatorial-red-4c6.notion.site/Guichet-unique-de-la-haie-Ressources-pour-les-services-instructeurs-17afe5fe476680aebd08f47929bb0718",  # noqa: E501
    "BEST_ENVIRONMENTAL_LOCATION_ORGANIZATIONS_LIST": "https://aide.haie.beta.gouv.fr/comprendre-la-reglementation/organismes-agrees-pour-delivrer-une-attestation-de-meilleur-emplacement-environnemental",  # noqa: E501
    "TREE_SPECIES_COPPICING_CAPACITY": "https://aide.haie.beta.gouv.fr/haies-types-et-bonnes-pratiques/liste-des-essences-et-leur-capacite-a-receper",  # noqa: E501
    "DC_HEDGES_TYPES": "https://aide.haie.beta.gouv.fr/haies-types-et-bonnes-pratiques/les-cinq-types-de-haies",  # noqa: E501
    "RU_HEDGES_TYPES": "https://aide.haie.beta.gouv.fr/haies-types-et-bonnes-pratiques/les-differents-types-de-haies",  # noqa: E501
    "NORMANDIE_HEDGES_FOR_COMPENSATION_REDUCTION": "https://aide.haie.beta.gouv.fr/comprendre-la-reglementation/normandie-prise-en-compte-des-especes-protegees-pour-les-demandes-de-travaux-sur-les-haies/normandie-quels-types-de-haie-permettent-une-reduction-de-la-compensation-attendue",  # noqa: E501
    "NORMANDIE_EP_FOR_WORKS": "https://aide.haie.beta.gouv.fr/comprendre-la-reglementation/normandie-prise-en-compte-des-especes-protegees-pour-les-demandes-de-travaux-sur-les-haies",  # noqa: E501
    "IDENTIFY_NATURAL_AREA_MANAGER": "https://aide.haie.beta.gouv.fr/comprendre-la-reglementation/comment-identifier-une-reserve-naturelle-et-son-gestionnaire",  # noqa: E501
    "GUIDE_FORM_HEDGE_DESTRUCTION": "https://aide.haie.beta.gouv.fr/comprendre-la-reglementation/formulaire-de-declaration-prealable-pour-une-destruction-de-haie-ou-alignement-darbres",  # noqa: E501
    "IDENTIFY_PROTECTIONS_HEDGES_AA_IN_GEOPORTAIL": "https://aide.haie.beta.gouv.fr/comprendre-la-reglementation/comment-identifier-les-protections-sur-les-haies-dans-le-geoportail-de-lurbanisme#methode-preferentielle",  # noqa: E501
}

# Temporary deactivate the InMemoryUploadFileHandler because it crashes the map upload
FILE_UPLOAD_HANDLERS = [
    "django.core.files.uploadhandler.TemporaryFileUploadHandler",
]

SECURE_CSP = {}

SECURE_CSP_REPORT_ONLY = {}

RATELIMIT_HARD_RATE = "100/m"
RATELIMIT_SOFT_RATE = "5000/m"

INVITATION_TOKEN_COOKIE_NAME = "invitation_token"

DISPLAY_TEACHING_TOPBAR = env.bool("DJANGO_DISPLAY_TEACHING_TOPBAR", default=False)

HASH_SALT_KEY = "123abc"

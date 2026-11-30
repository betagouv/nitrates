from .base import *  # noqa
from .base import env

# GENERAL
# ------------------------------------------------------------------------------
# https://docs.djangoproject.com/en/dev/ref/settings/#debug
DEBUG = True
# Panneaux debug du simulateur nitrates : actifs par defaut en local
# (override l'env var, qui sert plutot pour staging/prod).
NITRATES_FORM_DEBUG_PANELS = True
NITRATES_POC_APLSH = True
NITRATES_MCP = True
# https://docs.djangoproject.com/en/dev/ref/settings/#secret-key
SECRET_KEY = env(
    "DJANGO_SECRET_KEY",
    default="xa7B39ApH5wH2VZS28Hk1CfLs7Hta6iPAkModtOEft8iGv3jppqDeGSCvpW1AX4p",
)


ENVERGO_AMENAGEMENT_DOMAIN = "envergo.local"
ENVERGO_HAIE_DOMAIN = "haie.local"
# ENVERGO_NITRATES_DOMAIN n'est plus hardcode ici : on le pilote via
# l'env var DJANGO_ENVERGO_NITRATES_DOMAIN (cf. docker-compose.override.yml)
# pour pouvoir taper le simulateur sur 127.0.0.1:8042 sans se manger la
# redirection vers nitrates.local imposee par SetUrlConfBasedOnSite.
# Le default lu dans base.py reste "nitrates.beta.gouv.fr".

# https://docs.djangoproject.com/en/dev/ref/settings/#allowed-hosts
ALLOWED_HOSTS = [
    "localhost",
    "0.0.0.0",
    "127.0.0.1",
    "envergo.local",
    "haie.local",
    "nitrates.local",
    "django",  # nom de service docker compose, acces depuis container node
    "envergo_django",
    ENVERGO_AMENAGEMENT_DOMAIN,
    ENVERGO_HAIE_DOMAIN,
    ENVERGO_NITRATES_DOMAIN,  # noqa F405
]

# CACHES
# ------------------------------------------------------------------------------
# https://docs.djangoproject.com/en/dev/ref/settings/#caches
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "ratelimit-test",
    }
}

# EMAIL
# ------------------------------------------------------------------------------
# https://docs.djangoproject.com/en/dev/ref/settings/#email-backend
EMAIL_BACKEND = env(
    "DJANGO_EMAIL_BACKEND", default="django.core.mail.backends.console.EmailBackend"
)

# WhiteNoise
# ------------------------------------------------------------------------------
# http://whitenoise.evans.io/en/latest/django.html#using-whitenoise-in-development
#
# `whitenoise.runserver_nostatic` desactive le serveur de statics de Django
# en dev pour que WhiteNoise prenne le relais et "simule" la production.
# Probleme : WhiteNoise sert UN seul fichier a la fois (serveur Werkzeug
# single-threaded), donc 14 assets de la page admin = ~7s de queueing.
# On laisse Django servir les statics en dev (django.contrib.staticfiles)
# qui supporte le multi-thread + parallelisme connexion.
# REVERT_AT_MERGE_TIME_FOR_UPSTREAM_ENVERGO : remettre la ligne ci-dessous
# si on bench la prod fidelement.
# INSTALLED_APPS = ["whitenoise.runserver_nostatic"] + INSTALLED_APPS


# django-debug-toolbar
# ------------------------------------------------------------------------------
# https://django-debug-toolbar.readthedocs.io/en/latest/installation.html#prerequisites

if env("USE_DEBUG_TOOLBAR", default="yes") == "yes":
    INSTALLED_APPS += ["debug_toolbar"]  # noqa F405
    MIDDLEWARE = [
        "debug_toolbar.middleware.DebugToolbarMiddleware",
        *MIDDLEWARE,  # noqa F405
    ]

    def _show_debug_toolbar(request):
        # Masque la toolbar sur le simulateur public (sinon elle empeche
        # de voir la moitie gauche du resultat sur les screenshots Playwright
        # de validation et sur les demos juriste).
        if request.path.startswith("/simulateur/"):
            return False
        # Comportement classique : visible uniquement depuis INTERNAL_IPS.
        from debug_toolbar.middleware import show_toolbar

        return show_toolbar(request)

    DEBUG_TOOLBAR_CONFIG = {
        "DISABLE_PANELS": [
            "debug_toolbar.panels.redirects.RedirectsPanel",
            # Disable profiling panel due to an issue with Python 3.12:
            # https://github.com/jazzband/django-debug-toolbar/issues/1875
            "debug_toolbar.panels.profiling.ProfilingPanel",
            # We have too many static files, which makes this panel really slow
            "debug_toolbar.panels.staticfiles.StaticFilesPanel",
        ],
        "SHOW_TEMPLATE_CONTEXT": True,
        "RESULTS_CACHE_SIZE": 50,
        "SHOW_TOOLBAR_CALLBACK": _show_debug_toolbar,
    }
# https://django-debug-toolbar.readthedocs.io/en/latest/installation.html#internal-ips
INTERNAL_IPS = ["127.0.0.1", "10.0.2.2"]
if env("USE_DOCKER") == "yes":
    import socket

    hostname, _, ips = socket.gethostbyname_ex(socket.gethostname())
    INTERNAL_IPS += [".".join(ip.split(".")[:-1] + ["1"]) for ip in ips]
    try:
        _, _, ips = socket.gethostbyname_ex("node")
        INTERNAL_IPS.extend(ips)
    except socket.gaierror:
        # The node container isn't started (yet?)
        pass

# django-extensions
# ------------------------------------------------------------------------------
# https://django-extensions.readthedocs.io/en/latest/installation_instructions.html#configuration
INSTALLED_APPS += ["django_extensions"]  # noqa F405

# CELERY
CELERY_TASK_ALWAYS_EAGER = True
CELERY_TASK_EAGER_PROPAGATES = True

RUNSERVER_PLUS_EXCLUDE_PATTERNS = [
    "node_modules",
    ".git",
    "staticfiles",
    ".venv",
]

# Your stuff...
# ------------------------------------------------------------------------------

ENV_NAME = "local"

# F1 : en local, pas de ProConnect -> on REOUVRE le form mot de passe de
# /admin/login/ (le defaut secure-by-default de base.py est True). Sinon
# l'admin local serait inaccessible. Surchargeable par env si besoin.
ADMIN_PASSWORD_LOGIN_DISABLED = env.bool(
    "DJANGO_ADMIN_PASSWORD_LOGIN_DISABLED", default=False
)

# Rempart (#641) : pas de proxy devant Django ici, REMOTE_ADDR est la bonne IP.
SILENCED_SYSTEM_CHECKS = [*SILENCED_SYSTEM_CHECKS, "django_rempart.W001"]  # noqa: F405

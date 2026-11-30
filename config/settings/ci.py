"""
With these settings, tests run faster.
"""

from .base import *  # noqa
from .base import env

# GENERAL
# ------------------------------------------------------------------------------
# https://docs.djangoproject.com/en/dev/ref/settings/#debug
DEBUG = True
# https://docs.djangoproject.com/en/dev/ref/settings/#secret-key
SECRET_KEY = env(
    "DJANGO_SECRET_KEY",
    default="xa7B39ApH5wH2VZS28Hk1CfLs7Hta6iPAkModtOEft8iGv3jppqDeGSCvpW1AX4p",
)

# https://docs.djangoproject.com/en/dev/ref/settings/#allowed-hosts
# 127.0.0.1 fait partie du defaut : les specs Playwright ciblent cette adresse
# (cf. playwright.config.nitrates.ts) et un ALLOWED_HOSTS limite a « localhost »
# renvoyait un DisallowedHost sur chaque page. Surchargeable par
# DJANGO_ALLOWED_HOSTS, que le workflow e2e positionne deja.
ALLOWED_HOSTS = env.list(
    "DJANGO_ALLOWED_HOSTS",
    default=["localhost", "127.0.0.1"],
)

# Rempart (#641) reste actif pendant les e2e (en observation, il ne bloque
# rien), mais sans planificateur : aucun téléchargement de sources en CI.
REMPART = {  # noqa: F405
    **REMPART,  # noqa: F405
    "modules": {**REMPART["modules"], "planificateur": {"mode": "off"}},  # noqa: F405
}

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

# TEMPLATES
# ------------------------------------------------------------------------------
TEMPLATES[-1]["OPTIONS"]["loaders"] = [  # type: ignore[index] # noqa F405
    (
        "django.template.loaders.cached.Loader",
        [
            "django.template.loaders.filesystem.Loader",
            "django.template.loaders.app_directories.Loader",
        ],
    )
]

# EMAIL
# ------------------------------------------------------------------------------
# https://docs.djangoproject.com/en/dev/ref/settings/#email-backend
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"


# django-extensions
# ------------------------------------------------------------------------------
# https://django-extensions.readthedocs.io/en/latest/installation_instructions.html#configuration
INSTALLED_APPS += ["django_extensions"]  # noqa F405

# CELERY
CELERY_TASK_ALWAYS_EAGER = True
CELERY_TASK_EAGER_PROPAGATES = True


# Your stuff...
# ------------------------------------------------------------------------------

ENV_NAME = "test"
LANGUAGE_CODE = "en-us"  # TODO: I force it in english because I can't achieve to run it in french in the github CI

# F1 : base.py ferme le form mot de passe par defaut. En CI on le REOUVRE
# (les tests ciblant le 403 posent le flag a True explicitement).
ADMIN_PASSWORD_LOGIN_DISABLED = False

# Rempart (#641) : pas de proxy devant Django ici, REMOTE_ADDR est la bonne IP.
SILENCED_SYSTEM_CHECKS = [*SILENCED_SYSTEM_CHECKS, "django_rempart.W001"]  # noqa: F405

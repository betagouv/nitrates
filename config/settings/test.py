"""
With these settings, tests run faster.
"""

from .base import *  # noqa
from .base import env

# Disable warning for non-existing settings
# (They are imported from .base)
# flake8: noqa F405

# Rempart (#641) : middleware retiré de la suite de tests (ses threads de fond
# et son journal écriraient en base pendant les tests). Son intégration est
# testée à part, dans envergo/nitrates/tests/test_rempart.py.
# Nouvelles listes plutôt que des mutations : base.MIDDLEWARE et base.REMPART
# restent ceux de la production, que ces tests relisent.
MIDDLEWARE = [
    m for m in MIDDLEWARE if m != "django_rempart.middleware.RempartMiddleware"
]
REMPART = {
    **REMPART,
    "modules": {**REMPART["modules"], "planificateur": {"mode": "off"}},
}

# GENERAL
# ------------------------------------------------------------------------------
# https://docs.djangoproject.com/en/dev/ref/settings/#secret-key
SECRET_KEY = env(
    "DJANGO_SECRET_KEY",
    default="uKL3rIJDB6AmNzHbz48fQlrt3AekIsCMsXT7bQflC3TtfFRVElRrDVL6MuEJCuCY",
)
# https://docs.djangoproject.com/en/dev/ref/settings/#test-runner
TEST_RUNNER = "django.test.runner.DiscoverRunner"

# PASSWORDS
# ------------------------------------------------------------------------------
# https://docs.djangoproject.com/en/dev/ref/settings/#password-hashers
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

# TEMPLATES
# ------------------------------------------------------------------------------
TEMPLATES[-1]["OPTIONS"]["loaders"] = [  # type: ignore[index]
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

CELERY_TASK_ALWAYS_EAGER = True

MESSAGE_STORAGE = "django.contrib.messages.storage.cookie.CookieStorage"


# Your stuff...
# ------------------------------------------------------------------------------

ENV_NAME = "test"
ENVERGO_AMENAGEMENT_DOMAIN = "testserver"

RATELIMIT_ENABLE = False

# F1 : base.py ferme le form mot de passe par defaut (secure-by-default). En
# test on le REOUVRE : les tests qui valident le 403 posent explicitement le
# flag a True via la fixture `settings` (cf. test_admin_login_proconnect_only).
ADMIN_PASSWORD_LOGIN_DISABLED = False

# LOGGING
# ------------------------------------------------------------------------------
# Silence the noisiest loggers during tests (DS API calls, GraphQL transport)
# while keeping other log output visible for debugging.
LOGGING.setdefault("loggers", {})
LOGGING["loggers"]["envergo.petitions.demarches_simplifiees"] = {"level": "WARNING"}
LOGGING["loggers"]["gql"] = {"level": "WARNING"}

# Rempart (#641) : pas de proxy devant Django ici, REMOTE_ADDR est la bonne IP.
SILENCED_SYSTEM_CHECKS = [*SILENCED_SYSTEM_CHECKS, "django_rempart.W001"]  # noqa: F405

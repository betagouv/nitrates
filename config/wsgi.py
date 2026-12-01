"""
WSGI config for Envergo project.

This module contains the WSGI application used by Django's development server
and any production WSGI deployments. It should expose a module-level variable
named ``application``. Django's ``runserver`` and ``runfcgi`` commands discover
this application via the ``WSGI_APPLICATION`` setting.

Usually you will have the standard Django WSGI application here, but it also
might make sense to replace the whole Django WSGI application with a custom one
that later delegates to the Django one. For example, you could introduce WSGI
middleware here, or combine a Django application with an application of another
framework.

"""

import os
import sys
from pathlib import Path

from django.core.wsgi import get_wsgi_application

# This allows easy placement of apps within the interior
# envergo directory.
ROOT_DIR = Path(__file__).resolve(strict=True).parent.parent
sys.path.append(str(ROOT_DIR / "envergo"))
# We defer to a DJANGO_SETTINGS_MODULE already in the environment. This breaks
# if running multiple sites in the same mod_wsgi process. To fix this, use
# mod_wsgi daemon mode with each site in its own daemon process, or use
# os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings.production"
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.production")

# This application object is used by any WSGI server configured to use this
# file. This includes Django's development server, if the WSGI_APPLICATION
# setting points here.
application = get_wsgi_application()

# Rempart (carte #641) : gunicorn tourne avec --preload (bin/start_web.sh). On
# charge les gros caches de Rempart (règles OWASP CRS, base pays DB-IP, listes)
# dans le processus maître, avant le fork : les workers partagent ces pages au
# lieu d'en garder chacun une copie (~70 Mo par worker sinon). Ne lève jamais
# d'exception : base indisponible au démarrage = chargement paresseux habituel.
from django.conf import settings  # noqa: E402

if getattr(settings, "REMPART_ENABLED", False):
    import django_rempart  # noqa: E402

    django_rempart.preload()
# Apply WSGI middleware here.
# from helloworld.wsgi import HelloWorldApplication
# application = HelloWorldApplication(application)

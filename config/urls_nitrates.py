from django.http import Http404
from django.urls import URLPattern, URLResolver, include, path
from django.views.generic import RedirectView

from config.urls import handler500  # noqa
from config.urls import urlpatterns as common_urlpatterns


def _est_lien_court(entree):
    """Liens courts Envergo : création anonyme (`urlmappings/`) et redirection
    (`simulation/<key>/`). nitrates ne s'en sert pas, et ils permettraient de
    fabriquer des redirections depuis le domaine officiel (refs #705).

    REVERT_AT_MERGE_TIME_FOR_UPSTREAM_ENVERGO
    """
    if isinstance(entree, URLPattern):
        return entree.name == "urlmapping_redirect"
    if isinstance(entree, URLResolver):
        # include() importe le module : on compare son nom.
        module = entree.urlconf_name
        return getattr(module, "__name__", module) == "envergo.urlmappings.urls"
    return False


def _introuvable(request, *args, **kwargs):
    raise Http404


urlpatterns = [
    # Nom 'login' attendu par @login_required (settings.LOGIN_URL = "login").
    # On redirige vers le flow OIDC ProConnect (cf. mozilla_django_oidc).
    path(
        "login/",
        RedirectView.as_view(
            pattern_name="oidc_authentication_init",
            query_string=True,
            permanent=False,
        ),
        name="login",
    ),
    path("", include("envergo.nitrates.urls")),
    # REVERT_AT_MERGE_TIME_FOR_UPSTREAM_ENVERGO
    # multisite_base.html fait {% url 'urlmapping_create' %} : le nom reste
    # résoluble, mais la route répond toujours 404.
    path("urlmappings/create/", _introuvable, name="urlmapping_create"),
] + [entree for entree in common_urlpatterns if not _est_lien_court(entree)]

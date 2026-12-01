"""Les rapports CSP des navigateurs arrivent sans session : le lockdown ne
doit pas les rediriger vers la connexion (rapport ops prod du 30/11/2026)."""

import json

import pytest

from envergo.analytics.models import CSPReport

pytestmark = [pytest.mark.django_db, pytest.mark.urls("config.urls_nitrates")]

RAPPORT = {
    "csp-report": {
        "document-uri": "https://nitrates.beta.gouv.fr/",
        "violated-directive": "script-src-elem",
        "blocked-uri": "inline",
    }
}


def test_rapport_csp_anonyme_enregistre_en_lockdown(client, settings):
    settings.LOCKDOWN_BEHIND_LOGIN = True
    response = client.post(
        "/csp/reports/",
        data=json.dumps(RAPPORT),
        content_type="application/csp-report",
    )
    assert response.status_code == 200
    assert CSPReport.objects.count() == 1


def test_seul_le_chemin_exact_est_ouvert(client, settings):
    settings.LOCKDOWN_BEHIND_LOGIN = True
    response = client.post(
        "/csp/reports/autre/", data="{}", content_type="application/json"
    )
    assert response.status_code == 302

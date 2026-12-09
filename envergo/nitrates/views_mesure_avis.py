"""Mesure de l'encart « Donnez votre avis » (#722).

Le navigateur signale ici, sans rien d'autre que l'événement et le mode :
- `arme` : une page de résultat où l'encart automatique PEUT s'afficher
  (le visiteur n'a pas déjà été sollicité dans les 6 dernières heures) ;
- `affiche` : l'encart s'est réellement affiché, en `auto` (déclenché par le
  site) ou en `manuel` (clic sur le bouton flottant).

Rapporté aux visites du tableau de bord KPI (même empreinte IP + navigateur
que les mesures serveur, cf. usage.enregistrer), cela donne la part des
visiteurs sollicitables qui partent avant l'affichage. Aucune donnée de
simulation, aucun lien avec un avis.
"""

import json

from django.http import HttpResponse, JsonResponse
from django.utils.decorators import method_decorator
from django.views.decorators.http import require_POST
from django.views.generic import View
from django_ratelimit.decorators import ratelimit
from django_rempart.meurtriere.schema import FieldSpec, ViewSchema

from envergo.nitrates import usage
from envergo.nitrates.models_usage import MesureUsage

EVENEMENTS = {
    "arme": MesureUsage.Evenement.AVIS_ARME,
    "affiche": MesureUsage.Evenement.AVIS_AFFICHE,
}
MODES = ("auto", "manuel")

MESURE_AVIS_SCHEMA = ViewSchema(
    methods=("POST",),
    content_type="application/json",
    fields={
        "evenement": FieldSpec(type=str, pattern=r"^(arme|affiche)$", required=True),
        "mode": FieldSpec(type=str, pattern=r"^(auto|manuel)$", required=True),
    },
)


@method_decorator(
    ratelimit(key="ip", rate="30/m", method="POST", block=True), name="dispatch"
)
@method_decorator(require_POST, name="dispatch")
class MesureAvisView(View):
    """POST /api/mesure-avis/ {"evenement": "arme"|"affiche", "mode": "auto"|"manuel"}.

    204 si enregistré (ou ignoré : robot, mesure coupée), 400 sinon.
    Protégé par CSRF (en-tête X-CSRFToken), comme /api/retour/.
    """

    @classmethod
    def as_view(cls, **initkwargs):
        view = super().as_view(**initkwargs)
        view.rempart_schema = MESURE_AVIS_SCHEMA
        return view

    def post(self, request, *args, **kwargs):
        content_type = (request.content_type or "").split(";")[0].strip()
        if content_type != "application/json":
            return JsonResponse({"ok": False}, status=415)
        try:
            payload = json.loads(request.body.decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError, RecursionError):
            return JsonResponse({"ok": False}, status=400)
        if not isinstance(payload, dict) or set(payload) != {"evenement", "mode"}:
            return JsonResponse({"ok": False}, status=400)
        evenement = EVENEMENTS.get(payload.get("evenement"))
        mode = payload.get("mode")
        if evenement is None or mode not in MODES:
            return JsonResponse({"ok": False}, status=400)
        # Armement : seulement l'ouverture automatique a un sens.
        if evenement == MesureUsage.Evenement.AVIS_ARME and mode != "auto":
            return JsonResponse({"ok": False}, status=400)
        usage.enregistrer(request, evenement, source=mode)
        return HttpResponse(status=204)

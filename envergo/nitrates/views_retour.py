"""Endpoint de collecte des retours utilisateurs (#284/#287/#285, #645).

Premier endpoint POST du simulateur nitrates (tout le reste est en GET
stateless). Le front (encart d'avis, signalement de bug, capture email région
fermée) poste ici en JSON avec le token CSRF. Rate-limité par IP.

Règle produit (#645) :
- bug : contexte technique complet (URL avec sa query string, console,
  réseau) ET email possible, seulement avec consentement : on peut recontacter
  la personne qui nous signale un problème ;
- feedback (avis) : email + note + commentaire, mais jamais rien qui permette
  de retrouver la simulation. Le contexte se limite à la source et au chemin
  de la page, et dès qu'un email est présent (création directe ou ajout via
  retour_id) il est réduit à la seule source ;
- l'email ne s'ajoute après coup qu'à un feedback créé par la même session,
  dans les 30 minutes.

Posture anti-attaque : clés et types du JSON contrôlés, contexte borné par
type, email au format strict, charges d'injection (XSS, SSTI, SQLi, commandes,
chemins) rejetées en 400 sans rien stocker et journalisées avec l'IP.
"""

import json
import logging
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.http import JsonResponse
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.utils.module_loading import import_string
from django.views.decorators.http import require_POST
from django.views.generic import View
from django_ratelimit.decorators import ratelimit
from django_rempart.meurtriere.schema import FieldSpec, ViewSchema

from envergo.nitrates.forms_retour import RetourUtilisateurForm
from envergo.nitrates.models_retour import RetourUtilisateur
from envergo.nitrates.notifications import notifier_avis
from envergo.nitrates.retour_validation import (
    ContexteInvalide,
    detecter_injection,
    email_conforme,
    epurer_contexte_feedback,
    valider_contexte,
)

logger = logging.getLogger(__name__)

# Ids des feedbacks crees par la session : seuls autorises pour retour_id.
SESSION_FEEDBACKS = "nitrates_retours_feedback"
FEEDBACKS_EN_SESSION = 5
DELAI_AJOUT_EMAIL = timedelta(minutes=30)
# Seules cles acceptees au premier niveau du JSON (les trois scripts du front).
CLES_PAYLOAD = frozenset(
    (
        "type",
        "note",
        "commentaire",
        "email",
        "consentement_email",
        "region_code",
        "contexte",
        "retour_id",
    )
)

# Contrat de l'endpoint pour Rempart (#641, couche positive) : méthode, type
# de contenu, clés attendues et bornes, tirés des trois scripts du front
# (feedback_popup.js, bug_floater.js, region_alerte.js). Une clé inconnue, un
# type inattendu ou un texte trop long est journalisé comme écart de schéma ;
# en observation, la requête passe quand même et la vue applique ensuite sa
# propre validation (#645, retour_validation.py).
RETOUR_SCHEMA = ViewSchema(
    methods=("POST",),
    content_type="application/json",
    fields={
        "type": FieldSpec(
            type=str, pattern=r"^(feedback|bug|interet_region)$", required=False
        ),
        "note": FieldSpec(type=int, required=False),
        # 4 000 : maxlength du champ « bug », le plus long des deux formulaires.
        "commentaire": FieldSpec(type=str, max_length=4000, required=False),
        "email": FieldSpec(type=str, max_length=254, required=False),
        "consentement_email": FieldSpec(type=bool, required=False),
        "region_code": FieldSpec(type=str, pattern=r"^[0-9]{0,3}$", required=False),
        "contexte": FieldSpec(type=dict, required=False),
        # Rattachement de l'email à un retour déjà envoyé.
        "retour_id": FieldSpec(type=int, required=False),
    },
)


def ip_client(request):
    """IP selon la même clé que le ratelimit (RATELIMIT_IP_META_KEY)."""
    cle = getattr(settings, "RATELIMIT_IP_META_KEY", None) or "REMOTE_ADDR"
    try:
        if callable(cle):
            return str(cle(request))[:64]
        if "." in cle:
            return str(import_string(cle)(request))[:64]
    except Exception:
        return "?"
    # X-Forwarded-For eventuel : premiere adresse
    return (request.META.get(cle) or "").split(",")[0].strip()[:64] or "?"


@method_decorator(
    ratelimit(key="ip", rate="10/m", method="POST", block=True), name="dispatch"
)
@method_decorator(require_POST, name="dispatch")
class RetourUtilisateurCreateView(View):
    """POST /api/retour/ : enregistre un retour utilisateur.

    Corps JSON attendu (selon le type) :
      { "type": "feedback", "note": 4, "commentaire": "...", "region_code": "44",
        "contexte": { "source": "encart_avis", "page": "/simulateur/" } }
      { "retour_id": 12, "email": "a@b.fr", "consentement_email": true }
        -> ajoute l'email à un feedback de la même session (< 30 min) et
           réduit son contexte à la source (plus de chemin de page)
      { "type": "bug", "commentaire": "...", "region_code": "44",
        "email": "a@b.fr", "consentement_email": true,
        "contexte": { url, titre_page, user_agent, viewport, referrer,
                      horodatage, console, network, sous_type } }
        -> email facultatif, gardé seulement avec consentement
      { "type": "interet_region", "email": "a@b.fr",
        "consentement_email": true, "region_code": "27",
        "contexte": { "source": "region_fermee" } }

    Réponses : 201 {ok:true, id} ; 200 à l'ajout d'email ; 400 {ok:false,
    errors} (clé ou type inattendu, email mal formé, contexte hors contrat,
    charge d'injection) ; 404 si retour_id n'est pas un feedback récent de la
    session ; 415 si non-JSON. Protégé par CSRF (en-tête X-CSRFToken) ; la
    session (cookie) relie le feedback à l'ajout d'email.
    """

    @classmethod
    def as_view(cls, **initkwargs):
        view = super().as_view(**initkwargs)
        # Lu par RempartMiddleware.process_view.
        view.rempart_schema = RETOUR_SCHEMA
        return view

    def post(self, request, *args, **kwargs):
        content_type = (request.content_type or "").split(";")[0].strip()
        if content_type != "application/json":
            return JsonResponse(
                {"ok": False, "error": "Content-Type application/json attendu."},
                status=415,
            )
        try:
            payload = json.loads(request.body.decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError, RecursionError):
            return JsonResponse({"ok": False, "error": "JSON illisible."}, status=400)
        if not isinstance(payload, dict):
            return JsonResponse(
                {"ok": False, "error": "Objet JSON attendu."}, status=400
            )

        rejet = self._rejeter_injection(request, payload) or self._rejeter_forme(
            payload
        )
        if rejet is not None:
            return rejet

        # Ajout d'email à un feedback déjà envoyé (#284, volet email
        # séquentiel) : pas de 2e ligne, on complète celle de la session.
        if "retour_id" in payload:
            return self._attacher_email(request, payload, payload.get("retour_id"))

        type_ = payload.get("type")
        try:
            valider_contexte(type_, payload.get("contexte"), request)
        except ContexteInvalide as exc:
            # le detail reste dans les logs, jamais renvoye au client (CodeQL)
            logger.info("Retour refuse (contexte) : %s", exc)
            return JsonResponse(
                {"ok": False, "errors": {"contexte": ["Contexte refusé."]}},
                status=400,
            )

        form = RetourUtilisateurForm(payload)
        if not form.is_valid():
            return JsonResponse({"ok": False, "errors": form.errors}, status=400)

        retour = form.save()
        if retour.type == RetourUtilisateur.Type.FEEDBACK:
            ids = list(request.session.get(SESSION_FEEDBACKS, []))
            ids.append(retour.pk)
            request.session[SESSION_FEEDBACKS] = ids[-FEEDBACKS_EN_SESSION:]
            notifier_avis(retour)
        return JsonResponse({"ok": True, "id": retour.pk}, status=201)

    def _rejeter_injection(self, request, payload):
        """400 sans rien stocker si une charge d'attaque est reconnue."""
        # Tout le JSON, cles comprises (type, region_code, cles inconnues...).
        trouve = detecter_injection(payload)
        if trouve is not None:
            famille, chemin, extrait = trouve
            champ = chemin.split(".")[0].split("[")[0] or "payload"
            # Jamais la charge entiere : un extrait borne autour du motif.
            logger.warning(
                "Retour rejete (injection) famille=%s champ=%s ip=%s type=%s "
                "extrait=%r",
                famille,
                chemin[:80],
                ip_client(request),
                str(payload.get("type") or "")[:20],
                extrait,
            )
            return JsonResponse(
                {"ok": False, "errors": {champ: ["Contenu refusé."]}}, status=400
            )
        return None

    def _rejeter_forme(self, payload):
        """400 si une cle ou un type sort de ce qu'envoie le front."""
        erreurs = {}
        inconnues = set(payload) - CLES_PAYLOAD
        if inconnues:
            erreurs["payload"] = ["Clé(s) inattendue(s)."]
        note = payload.get("note")
        if note is not None and (not isinstance(note, int) or isinstance(note, bool)):
            erreurs["note"] = ["Entier attendu."]
        if not isinstance(payload.get("consentement_email", False), bool):
            erreurs["consentement_email"] = ["Booléen attendu."]
        for champ in ("type", "commentaire", "email", "region_code"):
            if not isinstance(payload.get(champ, ""), str):
                erreurs[champ] = ["Texte attendu."]
        region = payload.get("region_code") or ""
        if isinstance(region, str) and not (region == "" or region.isdigit()):
            erreurs["region_code"] = ["Code région attendu."]
        email = payload.get("email") or ""
        if isinstance(email, str) and email.strip() and not email_conforme(email):
            erreurs["email"] = ["Email invalide."]
        if erreurs:
            return JsonResponse({"ok": False, "errors": erreurs}, status=400)
        return None

    def _attacher_email(self, request, payload, retour_id):
        email = (payload.get("email") or "").strip()
        consent = bool(payload.get("consentement_email"))
        # RGPD : pas d'email sans consentement.
        if not email or not consent:
            return JsonResponse(
                {"ok": False, "errors": {"email": ["Email + consentement requis."]}},
                status=400,
            )
        try:
            validate_email(email)
        except ValidationError:
            return JsonResponse(
                {"ok": False, "errors": {"email": ["Email invalide."]}}, status=400
            )
        # Seulement un feedback récent créé par cette session. Même 404 dans
        # tous les cas de refus : pas d'oracle sur l'existence des ids.
        introuvable = JsonResponse(
            {"ok": False, "error": "Retour introuvable."}, status=404
        )
        if not isinstance(retour_id, int) or isinstance(retour_id, bool):
            return introuvable
        if retour_id not in request.session.get(SESSION_FEEDBACKS, []):
            return introuvable
        retour = RetourUtilisateur.objects.filter(
            pk=retour_id,
            type=RetourUtilisateur.Type.FEEDBACK,
            cree_le__gte=timezone.now() - DELAI_AJOUT_EMAIL,
        ).first()
        if retour is None:
            return introuvable
        retour.email = email
        retour.consentement_email = True
        # Email present : plus rien qui rattache l'avis a la simulation.
        retour.contexte = epurer_contexte_feedback(retour.contexte)
        retour.save(update_fields=["email", "consentement_email", "contexte"])
        return JsonResponse({"ok": True, "id": retour.pk}, status=200)

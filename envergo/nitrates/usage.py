"""Capture des mesures d'usage du simulateur public (#640, cf. models_usage).

Appelé depuis HomeView (visite, résultat) et DebugView (point placé). Ne doit
jamais casser une page : toute erreur est journalisée et avalée.
"""

import hashlib
import hmac
import ipaddress
import logging
import re
from urllib.parse import urlparse

from django.conf import settings
from django.db import transaction

from envergo.nitrates.regions import region_for_department

logger = logging.getLogger(__name__)

# Robots, scanners et outils : pas des usagers. UA vide = robot aussi.
ROBOTS = re.compile(
    r"bot|crawl|spider|slurp|curl|wget|python|httpx|aiohttp|go-http|java/|"
    r"okhttp|libwww|scrapy|headless|lighthouse|pagespeed|preview|facebookexternal"
    r"|monitor|uptime|pingdom|nuclei|zgrab|masscan|nmap|sqlmap|nikto|axios|node-fetch",
    re.IGNORECASE,
)

# Champs qui definissent une simulation. Les reponses aux QC n'en font pas
# partie : une etape de QC garde la meme empreinte que la simulation lancee.
CHAMPS_SIMULATION = (
    "occupation_sol",
    "sous_culture",
    "type_fertilisant",
    "culture_irriguee_type",
    "prairie_permanente",
)


def ip_client(request):
    cle = getattr(settings, "RATELIMIT_IP_META_KEY", None) or "REMOTE_ADDR"
    brute = request.META.get(cle) or request.META.get("REMOTE_ADDR") or ""
    # X-Forwarded-For style : la 1ere adresse est le client
    return brute.split(",")[0].strip()


def _cle_hmac():
    cle = getattr(settings, "NITRATES_KPI_CLE_IP", "")
    if cle:
        return cle.encode()
    # repli : derivee de SECRET_KEY (change si SECRET_KEY tourne)
    return hmac.new(
        settings.SECRET_KEY.encode(), b"nitrates-kpi-ip", hashlib.sha256
    ).digest()


def _ip_normalisee(ip):
    try:
        adresse = ipaddress.ip_address(ip)
    except ValueError:
        return ip
    if adresse.version == 6:
        # une box change d'adresse dans son /64 (extensions de vie privee)
        return str(ipaddress.ip_network(f"{ip}/64", strict=False).network_address)
    return str(adresse)


def empreinte_ip(ip):
    """HMAC-SHA256 de l'IP, tronque a 64 bits (16 hex)."""
    return hmac.new(
        _cle_hmac(), _ip_normalisee(ip).encode(), hashlib.sha256
    ).hexdigest()[:16]


def _ip_equipe(ip):
    try:
        adresse = ipaddress.ip_address(ip)
    except ValueError:
        return False
    for reseau in getattr(settings, "NITRATES_KPI_IPS_EQUIPE", []) or []:
        try:
            if adresse in ipaddress.ip_network(reseau.strip(), strict=False):
                return True
        except ValueError:
            logger.warning("NITRATES_KPI_IPS_EQUIPE : entree invalide %r", reseau)
    return False


def est_robot(request):
    ua = request.META.get("HTTP_USER_AGENT", "")
    return not ua.strip() or bool(ROBOTS.search(ua))


def empreinte_simulation(params):
    """Point (arrondi au metre pres) + culture + fertilisant."""
    morceaux = []
    for champ in ("lat", "lng"):
        try:
            morceaux.append(f"{float(params.get(champ)):.5f}")
        except (TypeError, ValueError):
            morceaux.append("")
    morceaux += [str(params.get(c) or "") for c in CHAMPS_SIMULATION]
    return hashlib.sha256("|".join(morceaux).encode()).hexdigest()[:16]


def empreinte_navigateur(request):
    ua = request.META.get("HTTP_USER_AGENT", "")
    return hashlib.sha256(ua.encode()).hexdigest()[:8]


MOTEURS = ("google.", "bing.", "qwant.", "duckduckgo.", "ecosia.", "yahoo.", "lilo.")
RESEAUX = (
    "facebook.",
    "linkedin.",
    "lnkd.in",
    "t.co",
    "x.com",
    "twitter.",
    "instagram.",
    "youtube.",
    "bsky.",
    "mastodon",
)
MESSAGERIES = ("mail.", "outlook.", "webmail", "proton.", "tchap.", "zimbra")


def source_visite(request):
    """utm_source du lien d'arrivee, sinon famille du site referent, sinon ""
    (acces direct, favori, appli qui masque son origine)."""
    utm = (request.GET.get("utm_source") or "").strip()
    if utm:
        return f"Campagne {utm}"[:100]
    hote = (urlparse(request.META.get("HTTP_REFERER", "")).hostname or "").lower()
    if not hote or hote == request.get_host().split(":")[0].lower():
        return ""
    hote = hote.removeprefix("www.")
    for familles, libelle in (
        (MOTEURS, "Moteur de recherche"),
        (RESEAUX, "Réseaux sociaux"),
        (MESSAGERIES, "Messagerie"),
    ):
        if any(m in hote for m in familles):
            return libelle
    return hote[:100]


def commune_valide(code_insee):
    code = (code_insee or "").strip().upper()
    return code if re.fullmatch(r"[0-9][0-9AB][0-9]{3}", code) else ""


def departement_de_commune(code_insee):
    code = commune_valide(code_insee)
    if not code:
        return ""
    return code[:3] if code.startswith("97") else code[:2]


def enregistrer(request, evenement, departement="", **champs):
    """Ajoute une MesureUsage. Ignore les robots et quand la mesure est coupee."""
    if not getattr(settings, "NITRATES_KPI_ACTIF", True):
        return None
    try:
        if est_robot(request):
            return None
        from envergo.nitrates.models_usage import MesureUsage

        ip = ip_client(request)
        user = getattr(request, "user", None)
        equipe = bool(user and user.is_authenticated and user.is_staff) or _ip_equipe(
            ip
        )
        departement = (departement or "")[:3]
        region_code, _ = region_for_department(departement) if departement else ("", "")
        # savepoint : ATOMIC_REQUESTS, une erreur ici ne doit pas casser la page
        with transaction.atomic():
            return MesureUsage.objects.create(
                evenement=evenement,
                visiteur=empreinte_ip(ip),
                navigateur=empreinte_navigateur(request),
                departement=departement,
                region_code=region_code or "",
                equipe=equipe,
                **champs,
            )
    except Exception:
        logger.exception("Mesure d'usage non enregistree (%s)", evenement)
        return None

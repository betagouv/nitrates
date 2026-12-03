"""Validation serveur des retours utilisateurs (#645).

Briques partagees par la vue POST /api/retour/ et par la commande
`purger_retours_attaque` :

- `detecter_injection` : repere les charges d'attaque (XSS, SSTI, SQLi,
  commandes, traversee de chemin, SSRF, NoSQL...) dans un texte ou une
  structure JSON, cles comprises, apres decodage URL (double), entites HTML et
  normalisation Unicode (formes pleine chasse). Motifs fermes mais cibles :
  un agriculteur ecrit « 1/2 dose », « azote & phosphore », « l'apport » ou
  « < 50 kg » sans etre rejete.
- `valider_contexte` : le contexte n'a que les cles envoyees par le front
  (feedback_popup.js, bug_floater.js, region_alerte.js), avec des bornes.
- `email_conforme` : format d'email strict (sous-ensemble courant du RFC).
- `epurer_contexte_feedback` : un avis avec email ne garde que sa source.

Regle produit : le bug porte l'URL et le contexte technique, et un email
avec consentement ; l'avis (feedback) peut porter un email, mais alors rien
qui permette de retrouver la simulation.
"""

import html
import json
import re
import unicodedata
from urllib.parse import unquote, urlsplit

from django.conf import settings
from django.http.request import split_domain_port, validate_host

# ── Detection des charges d'injection ───────────────────────────────────────

# Gestionnaires d'evenements HTML : familles par prefixe + noms isoles.
_EVENEMENTS_HTML = (
    r"(?:mouse|pointer|key|touch|drag|animation|transition|focus|page)[a-z]*|"
    r"error|load|loadstart|loadend|blur|click|dblclick|auxclick|contextmenu|"
    r"input|change|submit|reset|select|toggle|begin|end|start|finish|wheel|"
    r"scroll|scrollend|beforeunload|unload|resize|hashchange|popstate|message|"
    r"copy|cut|paste|drop|play|playing|ended|canplay|readystatechange|"
    r"beforeinput|beforetoggle|show|search|invalid|abort|storage"
)

_COMMANDES = (
    r"curl|wget|ncat|nc|netcat|socat|telnet|bash|zsh|ksh|sh|python3?|perl|php|"
    r"ruby|node|nslookup|dig|whoami|uname|powershell|pwsh|cmd(?:\.exe)?|chmod|"
    r"chown|base64|xxd|certutil|bitsadmin|mshta|rundll32|crontab|nohup|tftp"
)

# (famille, regex). Familles reprises dans les logs : xss, ssti, sqli,
# nosql, commande, chemin, ssrf, xxe, controle, profondeur.
MOTIFS_INJECTION = [
    # ── XSS
    ("xss", r"<\s*/?\s*script\b"),
    (
        "xss",
        # Colle au chevron comme en HTML : « < base de 50 kg » reste permis.
        r"</?(?:iframe|frame|frameset|object|embed|applet|svg|img|image|body|"
        r"html|meta|base|link|style|form|button|input|textarea|select|option|"
        r"details|dialog|math|video|audio|source|track|marquee|isindex|"
        r"template|noscript|xmp|plaintext|portal|animate|set|use|foreignobject)\b",
    ),
    ("xss", r"<a\s[^>]*\bhref\s*="),
    ("xss", r"\b(?:java|vb|live)script\s*:"),
    ("xss", r"\bdata\s*:\s*(?:text/html|image/svg|application/(?:x-)?javascript)"),
    ("xss", rf"\bon(?:{_EVENEMENTS_HTML})\s*="),
    (
        "xss",
        r"\b(?:srcdoc|formaction|xlink:href|xmlns:xlink|background)\s*=\s*['\"]?"
        r"\s*(?:javascript|data|//|https?:)",
    ),
    ("xss", r"\bsrcdoc\s*="),
    # Pas de eval( ni document.write : on les trouve dans des traces de pile
    # et des avertissements Chrome legitimes (contexte des bugs).
    ("xss", r"\bdocument\.(?:cookie|location|domain)\b|\bwindow\.location\b"),
    (
        "xss",
        r"\b(?:alert|confirm|prompt)\s*\(\s*(?:\d|['\"`]|document|window|this)"
        r"|\bfromCharCode\s*\(|\batob\s*\(|-moz-binding"
        # « l'expression (du besoin) » est du francais : on exige la suite JS.
        r"|\bexpression\s*\(\s*(?:alert|document|window|eval)",
    ),
    ("xss", r"\burl\s*\(\s*['\"]?\s*javascript"),
    # ── Injections de gabarit (SSTI), SSI, prototype JS
    ("ssti", r"\{\{|\{%|\$\{|#\{|<%=|<\?(?:php|=)|\[\[\s*\$"),
    (
        "ssti",
        r"__(?:class|globals|builtins|import|mro|subclasses|init|proto|"
        r"getattribute|reduce|dict)__|\bconstructor\s*\.\s*prototype\b",
    ),
    ("ssti", r"<!--\s*#\s*(?:exec|include|echo|config)\b"),
    # ── SQLi
    # ' OR 1=1 / " or "a"="a / ') or ('x'='x : tautologie apres une quote.
    (
        "sqli",
        r"['\"\)]\s*(?:or|and|xor|\|\||&&)\s+\(?\s*(['\"]?)(\w+)\1\s*"
        r"(?:=|like)\s*['\"]?\2\b",
    ),
    ("sqli", r"\b(?:or|and)\s+(\d+)\s*=\s*\1\b"),
    ("sqli", r"\bunion\b(?:\s+(?:all|distinct))?\s+select\b"),
    (
        "sqli",
        r";\s*(?:drop|truncate|alter|create)\s+(?:table|database|schema|user|role)\b"
        r"|;\s*(?:delete\s+from|insert\s+into|update\s+\w+\s+set|shutdown\b"
        r"|exec(?:ute)?\s+\w|select\s+\S|declare\s+@|grant\s+)",
    ),
    (
        "sqli",
        r"\b(?:pg_sleep|benchmark|sleep|dbms_pipe\.receive_message)\s*\(\s*\d"
        r"|\bwaitfor\s+(?:delay|time)\b|\binformation_schema\b|\bxp_cmdshell\b"
        r"|\bpg_(?:read_file|ls_dir|catalog)\b|\b(?:load_file|extractvalue|updatexml)\s*\("
        r"|\binto\s+(?:out|dump)file\b|@@version\b|/\*!\d*"
        r"|\border\s+by\s+\d+\s*(?:--|#)|['\"]\s*;\s*--"
        r"|\bselect\b.+\bfrom\b.+\bwhere\b.+['\"]\s*--",
    ),
    # ── NoSQL (operateurs Mongo en cle ou en texte)
    (
        "nosql",
        r"[{\[\s\"']\$(?:where|ne|gt|gte|lt|lte|regex|in|nin|or|and|exists|expr)\b"
        r"|^\$(?:where|ne|gt|gte|lt|lte|regex|in|nin|or|and|exists|expr)$",
    ),
    # ── Commandes
    # $( suivi d'une commande : « $(...) is not a function » reste permis.
    ("commande", rf"\$\(\s*(?:{_COMMANDES}|id|ls|cat|ping|sleep|echo|env)\b"),
    ("commande", rf"`\s*(?:{_COMMANDES}|id|ls|cat|ping|sleep|echo|env)\b[^`]*`"),
    (
        "commande",
        rf"(?:\|\||&&|\||;)\s*(?:{_COMMANDES})\b"
        r"|(?:\|\||&&|\||;)\s*(?:cat|ls|ping|rm|id|kill|echo)\s+[-/$]"
        r"|(?:\|\||&&|\||;)\s*(?:id|whoami|uname|ifconfig|env)\s*(?:$|[;|&#])",
    ),
    ("commande", r"\b(?:curl|wget)\s+(?:-\S+\s+)*(?:https?|ftp)://"),
    (
        "commande",
        r"/bin/(?:ba|z|k|da)?sh\b|/dev/(?:tcp|udp)/|\bcmd(?:\.exe)?\s*/c\b"
        r"|\bpowershell\s+-|\bnc(?:at)?\s+-[elvnp]{1,5}\s+(?:\S+\s+)?\d{2,5}\b"
        r"|\$IFS\b|\bchmod\s+[+0-7]",
    ),
    # ── Chemins et fichiers
    (
        "chemin",
        r"/etc/(?:passwd|shadow|hosts|group|issue)\b|/proc/self/|(?:\.\./){2,}"
        r"|(?:\.\.\\){2,}|\bwin\.ini\b|\bboot\.ini\b|c:\\windows\\|\bweb\.config\b"
        r"|/\.env\b|/\.git/|\bwp-config\.php\b",
    ),
    # ── SSRF / schemas dangereux
    (
        "ssrf",
        r"\b(?:file|php|expect|gopher|dict|jar|phar|ldap|zip|glob)://"
        r"|169\.254\.169\.254|\bmetadata\.google\.internal\b",
    ),
    # ── XXE
    # Pas de <!DOCTYPE seul : « Unexpected token '<', "<!DOCTYPE "... is not
    # valid JSON » est l'erreur console la plus banale d'une page 500.
    (
        "xxe",
        r"<!\s*entity\b|<!\s*doctype\s+\w+\s*\[|\bsystem\s+['\"](?:file|https?|php):",
    ),
    # NUL : Postgres refuse \u0000 en JSON/texte (\x0b vient de Word, permis).
    ("controle", r"\x00"),
]

_MOTIFS_COMPILES = [
    (famille, re.compile(motif, re.IGNORECASE | re.DOTALL))
    for famille, motif in MOTIFS_INJECTION
]

LONGUEUR_EXTRAIT = 80


def _variantes(texte):
    """Le texte brut puis ses formes decodees : URL (deux passes, %253C),
    entites HTML (&lt;script) et Unicode NFKC (＜script＞ pleine chasse)."""
    vues = [texte]
    courant = texte
    for _ in range(2):
        courant = unquote(courant)
        vues.append(courant)
    vues.append(html.unescape(courant))
    vues.append(unicodedata.normalize("NFKC", vues[-1]))
    dedoublonnees = []
    for vue in vues:
        if vue not in dedoublonnees:
            dedoublonnees.append(vue)
    return dedoublonnees


def _detecter_texte(texte):
    for variante in _variantes(texte):
        for famille, regex in _MOTIFS_COMPILES:
            m = regex.search(variante)
            if m:
                debut = max(0, m.start() - 20)
                fin = debut + LONGUEUR_EXTRAIT
                extrait = variante[debut:fin]
                return famille, extrait
    return None


PROFONDEUR_MAX = 8  # le front n'imbrique jamais plus de 3 niveaux


def detecter_injection(valeur, chemin="", profondeur=0):
    """Premiere charge d'injection trouvee dans `valeur` (str, dict, list).

    Renvoie (famille, chemin_du_champ, extrait_tronque) ou None. Les cles des
    dicts sont inspectees comme les valeurs. Une imbrication anormale est
    elle-meme signalee (famille « profondeur »).
    """
    if profondeur > PROFONDEUR_MAX:
        return "profondeur", chemin, ""
    if isinstance(valeur, str):
        trouve = _detecter_texte(valeur)
        if trouve:
            return trouve[0], chemin, trouve[1]
        return None
    if isinstance(valeur, dict):
        for cle, sous in valeur.items():
            sous_chemin = f"{chemin}.{cle}" if chemin else str(cle)
            trouve = detecter_injection(
                str(cle), sous_chemin, profondeur + 1
            ) or detecter_injection(sous, sous_chemin, profondeur + 1)
            if trouve:
                return trouve
        return None
    if isinstance(valeur, (list, tuple)):
        for i, sous in enumerate(valeur):
            trouve = detecter_injection(sous, f"{chemin}[{i}]", profondeur + 1)
            if trouve:
                return trouve
    return None


# ── Email et avis ───────────────────────────────────────────────────────────

# Sous-ensemble courant du RFC 5322 : pas de guillemets, espaces, chevrons,
# apostrophes ni commentaires, qui ne servent qu'a des charges d'attaque.
_EMAIL = re.compile(
    r"^[A-Za-z0-9](?:[A-Za-z0-9._%+-]{0,62}[A-Za-z0-9_%+-])?"
    r"@(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,24}$"
)


def email_conforme(email):
    email = (email or "").strip()
    return len(email) <= 254 and ".." not in email and bool(_EMAIL.match(email))


CLES_CONTEXTE_AVIS_AVEC_EMAIL = ("source",)


def epurer_contexte_feedback(contexte):
    """Avis avec email : ne garde que la source, rien sur la simulation."""
    if not isinstance(contexte, dict):
        return {}
    return {
        cle: valeur
        for cle, valeur in contexte.items()
        if cle in CLES_CONTEXTE_AVIS_AVEC_EMAIL
    }


# ── Validation du contexte par type ─────────────────────────────────────────

# Marge pour le suffixe « …[tronque] » ajoute par le front.
_MARGE = 20
TAILLE_MAX_CONTEXTE = 350_000  # 100 logs console x 2 000 car. + 40 requetes
LONGUEUR_URL = 500 + _MARGE
LONGUEUR_MESSAGE = 2000 + _MARGE
NIVEAUX_CONSOLE = {"log", "info", "warn", "error", "debug"}
_HORODATAGE = re.compile(r"^\d{4}-\d{2}-\d{2}T[0-9:.]{5,15}Z?$")
_CHEMIN_PAGE = re.compile(r"^/[A-Za-z0-9/_.\-~%]*$")
_METHODE_HTTP = re.compile(r"^[A-Z]{3,7}$")
# devicePixelRatio peut valoir 0.8999999761581421 (zoom navigateur).
_VIEWPORT = re.compile(r"^[0-9]{1,5}\S[0-9]{1,5} \(dpr [0-9.e+-]{1,24}\)$")


class ContexteInvalide(ValueError):
    pass


def _chaine(valeur, cle, longueur_max, regex=None, vide_ok=True):
    if not isinstance(valeur, str):
        raise ContexteInvalide(f"{cle} : texte attendu.")
    if len(valeur) > longueur_max:
        raise ContexteInvalide(f"{cle} : trop long.")
    if not valeur and not vide_ok:
        raise ContexteInvalide(f"{cle} : vide.")
    if valeur and regex is not None and not regex.match(valeur):
        raise ContexteInvalide(f"{cle} : format inattendu.")
    return valeur


def _choix(valeur, cle, choix):
    if valeur not in choix:
        raise ContexteInvalide(f"{cle} : valeur inattendue.")
    return valeur


def _url_du_site(valeur, cle, request):
    """URL absolue http(s) sur notre domaine, ou chemin relatif."""
    _chaine(valeur, cle, LONGUEUR_URL, vide_ok=False)
    morceaux = urlsplit(valeur)
    if not morceaux.scheme and not morceaux.netloc:
        if not valeur.startswith("/") or valeur.startswith("//"):
            raise ContexteInvalide(f"{cle} : chemin relatif attendu.")
        return valeur
    if morceaux.scheme not in ("http", "https") or not morceaux.netloc:
        raise ContexteInvalide(f"{cle} : URL http(s) attendue.")
    if morceaux.username or morceaux.password:
        raise ContexteInvalide(f"{cle} : URL inattendue.")
    hote = morceaux.netloc.lower()
    if request is not None and hote == request.get_host().lower():
        return valeur
    domaine, _port = split_domain_port(hote)
    if domaine and validate_host(domaine, settings.ALLOWED_HOSTS):
        return valeur
    raise ContexteInvalide(f"{cle} : URL hors du site.")


def _url_libre(valeur, cle):
    """Referrer ou URL de requete : seulement bornee.

    Pas de filtre de schema : android-app://, blob: existent en vrai ;
    javascript: est deja arrete par le detecteur d'injection.
    """
    return _chaine(valeur, cle, LONGUEUR_URL)


def _liste(valeur, cle, longueur_max):
    if not isinstance(valeur, list):
        raise ContexteInvalide(f"{cle} : liste attendue.")
    if len(valeur) > longueur_max:
        raise ContexteInvalide(f"{cle} : trop d'elements.")
    return valeur


def _dict_cles(valeur, cle, autorisees):
    if not isinstance(valeur, dict):
        raise ContexteInvalide(f"{cle} : objet attendu.")
    inconnues = set(valeur) - set(autorisees)
    if inconnues:
        raise ContexteInvalide(f"{cle} : cle(s) inattendue(s).")
    return valeur


def _entree_console(entree, cle):
    _dict_cles(entree, cle, ("level", "message", "t"))
    _choix(entree.get("level"), f"{cle}.level", NIVEAUX_CONSOLE)
    _chaine(entree.get("message", ""), f"{cle}.message", LONGUEUR_MESSAGE)
    _chaine(entree.get("t", ""), f"{cle}.t", 40, _HORODATAGE)


def _entree_reseau(entree, cle):
    _dict_cles(entree, cle, ("method", "url", "status", "extra", "t"))
    _chaine(entree.get("method", ""), f"{cle}.method", 10, _METHODE_HTTP)
    _url_libre(entree.get("url", ""), f"{cle}.url")
    statut = entree.get("status")
    if not (
        statut is None
        or statut == "ERR"
        or (
            isinstance(statut, int)
            and not isinstance(statut, bool)
            and 0 <= statut <= 999
        )
    ):
        raise ContexteInvalide(f"{cle}.status : valeur inattendue.")
    _chaine(entree.get("extra", ""), f"{cle}.extra", LONGUEUR_MESSAGE)
    _chaine(entree.get("t", ""), f"{cle}.t", 40, _HORODATAGE)


def _contexte_feedback(ctx, request):
    # feedback_popup.js : { source: "encart_avis", page: location.pathname }
    _dict_cles(ctx, "contexte", ("source", "page"))
    if "source" in ctx:
        _choix(ctx["source"], "contexte.source", {"encart_avis"})
    if "page" in ctx:
        # Chemin seul : ni hote, ni query string (coordonnees), ni fragment.
        _chaine(ctx["page"], "contexte.page", 500, _CHEMIN_PAGE)
        if ctx["page"].startswith("//"):
            raise ContexteInvalide("contexte.page : chemin attendu.")


def _contexte_interet_region(ctx, request):
    # region_alerte.js : { source: "region_fermee" }
    _dict_cles(ctx, "contexte", ("source",))
    if "source" in ctx:
        _choix(ctx["source"], "contexte.source", {"region_fermee"})


def _contexte_bug(ctx, request):
    # bug_floater.js : collecterContexte() + sous_type.
    _dict_cles(
        ctx,
        "contexte",
        (
            "url",
            "titre_page",
            "user_agent",
            "viewport",
            "referrer",
            "horodatage",
            "console",
            "network",
            "sous_type",
        ),
    )
    if "url" in ctx:
        _url_du_site(ctx["url"], "contexte.url", request)
    if "titre_page" in ctx:
        _chaine(ctx["titre_page"], "contexte.titre_page", 300 + _MARGE)
    if "user_agent" in ctx:
        _chaine(ctx["user_agent"], "contexte.user_agent", 500 + _MARGE)
    if "viewport" in ctx:
        _chaine(ctx["viewport"], "contexte.viewport", 60, _VIEWPORT)
    if "referrer" in ctx:
        _url_libre(ctx["referrer"], "contexte.referrer")
    if "horodatage" in ctx:
        _chaine(ctx["horodatage"], "contexte.horodatage", 40, _HORODATAGE)
    if "sous_type" in ctx:
        _choix(ctx["sous_type"], "contexte.sous_type", {"bug"})
    for i, entree in enumerate(_liste(ctx.get("console", []), "contexte.console", 100)):
        _entree_console(entree, f"contexte.console[{i}]")
    for i, entree in enumerate(_liste(ctx.get("network", []), "contexte.network", 40)):
        _entree_reseau(entree, f"contexte.network[{i}]")


_VALIDATEURS = {
    "feedback": _contexte_feedback,
    "interet_region": _contexte_interet_region,
    "bug": _contexte_bug,
}


def valider_contexte(type_, contexte, request=None):
    """Leve ContexteInvalide si `contexte` sort du contrat du front pour ce type.

    Contexte absent ou vide : accepte. Type inconnu : laisse au formulaire.
    """
    if contexte is None or contexte == {}:
        return
    if not isinstance(contexte, dict):
        raise ContexteInvalide("contexte : objet attendu.")
    try:
        taille = len(json.dumps(contexte, ensure_ascii=False))
    except (TypeError, ValueError):
        raise ContexteInvalide("contexte : illisible.")
    if taille > TAILLE_MAX_CONTEXTE:
        raise ContexteInvalide("contexte : trop volumineux.")
    validateur = _VALIDATEURS.get(type_)
    if validateur is None:
        return
    validateur(contexte, request)

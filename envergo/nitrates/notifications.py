"""Notifications des avis utilisateurs (#723) : email (Brevo) et Tchap.

Deux envois, chacun derriere ses flags (config/settings/base.py) :
- a chaque avis recu (note et/ou commentaire), email et/ou message Tchap ;
- le rapport hebdo des notes (commande rapport_avis_hebdo, lundi matin).

Ni l'email laisse par la personne ni rien de la simulation ne sort : la note,
le commentaire et la region, c'est tout. Un envoi en echec est journalise et
n'interrompt jamais la requete qui a recu l'avis.
"""

import html
import logging
import re
import threading
import uuid
from datetime import datetime, time, timedelta
from urllib.parse import quote

import requests
from django.conf import settings
from django.core.cache import cache
from django.core.mail import EmailMessage, get_connection
from django.db import transaction
from django.utils import timezone

from envergo.nitrates.models_retour import RetourUtilisateur
from envergo.nitrates.regions import libelle_region

logger = logging.getLogger(__name__)

DELAI_HTTP = 10  # secondes
LONGUEUR_COMMENTAIRE = 1500


def prefixe_env():
    """« [staging] » hors prod, pour ne pas confondre les salons et les mails."""
    env_name = getattr(settings, "ENV_NAME", "") or "local"
    return "" if env_name == "prod" else f"[{env_name}] "


def etoiles(note):
    if note is None:
        return ""
    note = max(0, min(5, int(note)))
    return "★" * note + "☆" * (5 - note)


# URL avec schema, www., ou nom de domaine nu (exemple.com) : ce que Tchap et
# les clients mail rendent cliquable.
LIEN = re.compile(
    r"(?i:\b[a-z][a-z0-9+.-]*://\S+|\bwww\.\S+)"
    r"|\b[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}\b(?:/\S*)?"
)


def desamorcer_liens(texte):
    """Rend les liens non cliquables : hxxps[:]//exemple[.]com.

    Un commentaire vient d'un formulaire public : un lien d'hameconnage
    arriverait cliquable dans un message de notre bot.
    """

    def neutre(m):
        lien = m.group(0)
        lien = re.sub(r"(?i)^http", "hxxp", lien)
        return lien.replace("://", "[:]//").replace(".", "[.]")

    return LIEN.sub(neutre, texte)


def commentaire_notifie(texte, longueur):
    return desamorcer_liens(tronquer(texte, longueur))


def tronquer(texte, longueur=LONGUEUR_COMMENTAIRE):
    texte = (texte or "").strip()
    if len(texte) <= longueur:
        return texte
    return texte[: longueur - 1].rstrip() + "…"


def html_multiligne(texte):
    return html.escape(texte).replace("\n", "<br>")


def envoyer_email(sujet, texte):
    """Envoie un email texte aux destinataires de l'equipe. True si parti."""
    backend = settings.NITRATES_NOTIF_EMAIL_BACKEND
    cle = settings.NITRATES_BREVO_API_KEY
    destinataires = [d for d in settings.NITRATES_NOTIF_EMAIL_DESTINATAIRES if d]
    if not destinataires or ("anymail" in backend and not cle):
        logger.warning("Notification email non envoyee : cle ou destinataire absent")
        return False
    connexion = get_connection(backend, api_key=cle)
    message = EmailMessage(
        subject=sujet,
        body=texte,
        from_email=settings.NITRATES_NOTIF_EMAIL_EXPEDITEUR,
        to=destinataires,
        connection=connexion,
    )
    return message.send() > 0


def envoyer_tchap(texte, texte_html):
    """Poste un message (m.notice, pas de mention) dans le salon Tchap.

    PUT /rooms/{salon}/send/m.room.message/{txnId} : le txnId est unique par
    message, un txnId deja vu par le serveur n'est pas reposte. D'ou la 2e
    tentative sur un timeout, avec le meme txnId : pas de doublon possible.
    """
    jeton = settings.NITRATES_TCHAP_JETON
    salon = settings.NITRATES_TCHAP_SALON
    if not jeton or not salon:
        logger.warning("Notification Tchap non envoyee : jeton ou salon absent")
        return False
    url = (
        f"{settings.NITRATES_TCHAP_HOMESERVER.rstrip('/')}/_matrix/client/v3/rooms/"
        f"{quote(salon, safe='')}/send/m.room.message/{uuid.uuid4().hex}"
    )
    corps = {
        "msgtype": "m.notice",
        "body": texte,
        "format": "org.matrix.custom.html",
        "formatted_body": texte_html,
    }
    entetes = {"Authorization": f"Bearer {jeton}"}
    for tentative in (1, 2):
        try:
            reponse = requests.put(url, json=corps, headers=entetes, timeout=DELAI_HTTP)
            break
        except (requests.Timeout, requests.ConnectionError):
            # vu le 14/12 : un 1er envoi a 10 s, le suivant passe en 0,3 s
            if tentative == 2:
                raise
    reponse.raise_for_status()
    return True


def _essayer(canal, envoi, *args):
    try:
        return envoi(*args)
    except Exception:
        logger.exception("Notification %s en echec", canal)
        return False


# --- Un avis recu ------------------------------------------------------------


def message_avis(retour):
    """(sujet, texte, html) d'un avis, sans email ni donnee de simulation."""
    region = libelle_region(retour.region_code) or "région non précisée"
    commentaire = commentaire_notifie(retour.commentaire, LONGUEUR_COMMENTAIRE)
    if retour.note is not None:
        titre = f"Nouvel avis : {retour.note}/5"
        ligne_note = f"{retour.note}/5 {etoiles(retour.note)}, {region}"
    else:
        titre = "Nouveau commentaire"
        ligne_note = f"Sans note, {region}"
    sujet = f"{prefixe_env()}[Nitrates] {titre}"

    lignes = [f"{prefixe_env()}{titre} sur le simulateur nitrates", ligne_note]
    if commentaire:
        lignes += ["", f"« {commentaire} »"]
    lignes += [
        "",
        f"Reçu le {timezone.localtime(retour.cree_le):%d/%m/%Y à %H:%M}, "
        "à lire dans l'admin, Retours utilisateurs.",
    ]
    texte = "\n".join(lignes)

    texte_html = (
        f"<b>{html.escape(prefixe_env() + titre)}</b> sur le simulateur nitrates"
        f"<br>{html.escape(ligne_note)}"
    )
    if commentaire:
        texte_html += f"<blockquote>{html_multiligne(commentaire)}</blockquote>"
    return sujet, texte, texte_html


def avis_a_notifier(retour):
    """Un feedback qui porte une note ou un commentaire."""
    return retour.type == RetourUtilisateur.Type.FEEDBACK and (
        retour.note is not None or (retour.commentaire or "").strip()
    )


def sous_le_plafond():
    """Compteur horaire commun : False au dela du plafond."""
    plafond = settings.NITRATES_NOTIF_AVIS_MAX_PAR_HEURE
    if plafond <= 0:
        return True
    cle = f"nitrates_notif_avis_{timezone.now():%Y%m%d%H}"
    cache.add(cle, 0, timeout=3600)
    try:
        compte = cache.incr(cle)
    except ValueError:
        return True
    if compte == plafond + 1:
        logger.warning("Plafond de %s avis notifies par heure atteint", plafond)
    return compte <= plafond


def envoyer_avis(sujet, texte, texte_html, email, tchap):
    if email:
        _essayer("email", envoyer_email, sujet, texte)
    if tchap:
        _essayer("tchap", envoyer_tchap, texte, texte_html)


def lancer(fonction, *args):
    """Envoi hors de la requete. Remplace par un appel direct dans les tests."""
    threading.Thread(target=fonction, args=args, daemon=True).start()


def notifier_avis(retour):
    """Programme la notification d'un avis apres le commit de sa ligne."""
    email = settings.NITRATES_NOTIF_AVIS_EMAIL
    tchap = settings.NITRATES_NOTIF_AVIS_TCHAP
    if settings.NITRATES_NOTIF_AVIS_TCHAP_COMMENTES_SEULEMENT:
        # salon d'equipe : une note seule attend le rapport hebdo
        tchap = tchap and bool((retour.commentaire or "").strip())
    if not (email or tchap) or not avis_a_notifier(retour):
        return
    if not sous_le_plafond():
        return
    # message construit ici : le thread ne touche pas a la base
    sujet, texte, texte_html = message_avis(retour)
    transaction.on_commit(
        lambda: lancer(envoyer_avis, sujet, texte, texte_html, email, tchap)
    )


# --- Rapport hebdo ----------------------------------------------------------

COMMENTAIRES_DANS_RAPPORT = 30
# Tchap : message plus court dans le salon, le mail garde la liste complete
COMMENTAIRES_DANS_RAPPORT_TCHAP = 10
LONGUEUR_COMMENTAIRE_RAPPORT = 400


def semaine_precedente(maintenant=None):
    """(debut, fin) de la semaine precedente, lundi 0 h a lundi 0 h, heure de Paris."""
    local = timezone.localtime(maintenant or timezone.now())
    lundi = local.replace(hour=0, minute=0, second=0, microsecond=0)
    lundi -= timedelta(days=lundi.weekday())
    return debut_semaine(lundi.date() - timedelta(days=7))


def debut_semaine(jour):
    """(debut, fin) de la semaine du lundi `jour`, bornes aware en heure locale."""
    debut = timezone.make_aware(datetime.combine(jour, time.min))
    fin = timezone.make_aware(datetime.combine(jour + timedelta(days=7), time.min))
    return debut, fin


def stats_avis(qs):
    notes = [n for n in qs.values_list("note", flat=True) if n is not None]
    return {
        "avis": qs.count(),
        "notes": len(notes),
        "moyenne": round(sum(notes) / len(notes), 2) if notes else None,
        "repartition": {n: notes.count(n) for n in range(5, -1, -1)},
    }


def rapport_hebdo(debut, fin):
    """Chiffres de la semaine [debut, fin) : notes, commentaires, regions."""
    avis = RetourUtilisateur.objects.filter(type=RetourUtilisateur.Type.FEEDBACK)
    semaine = avis.filter(cree_le__gte=debut, cree_le__lt=fin)
    precedente = avis.filter(cree_le__gte=debut - (fin - debut), cree_le__lt=debut)

    par_region = {}
    for code, note in semaine.values_list("region_code", "note"):
        ligne = par_region.setdefault(code or "", [])
        if note is not None:
            ligne.append(note)
    regions = sorted(
        (
            (
                libelle_region(code) or "Région non précisée",
                len(notes),
                round(sum(notes) / len(notes), 2) if notes else None,
            )
            for code, notes in par_region.items()
        ),
        key=lambda r: (-r[1], r[0]),
    )

    commentaires = [
        (
            note,
            libelle_region(code) or "",
            commentaire_notifie(texte, LONGUEUR_COMMENTAIRE_RAPPORT),
        )
        for note, code, texte in semaine.exclude(commentaire="")
        .order_by("cree_le")
        .values_list("note", "region_code", "commentaire")
        if texte.strip()
    ]
    return {
        "debut": debut,
        "fin": fin,
        "semaine": stats_avis(semaine),
        "precedente": stats_avis(precedente),
        "total": stats_avis(avis.filter(cree_le__lt=fin)),
        "regions": regions,
        "commentaires": commentaires,
    }


def _moyenne(stats):
    if stats["moyenne"] is None:
        return "pas de note"
    return f"{stats['moyenne']:.2f}/5".replace(".", ",")


def message_hebdo(r, max_commentaires=COMMENTAIRES_DANS_RAPPORT):
    """(sujet, texte, html) du rapport hebdo."""
    du = f"{r['debut']:%d/%m}"
    au = f"{r['fin'] - timedelta(days=1):%d/%m/%Y}"
    s, p, t = r["semaine"], r["precedente"], r["total"]
    titre = f"Avis du simulateur nitrates, semaine du {du} au {au}"
    sujet = f"{prefixe_env()}[Nitrates] {titre}"

    resume = [
        f"{s['avis']} avis, dont {s['notes']} notés et "
        f"{len(r['commentaires'])} avec un commentaire.",
        f"Note moyenne : {_moyenne(s)} (semaine d'avant : {_moyenne(p)}, "
        f"{p['notes']} notes).",
        f"Depuis l'ouverture : {_moyenne(t)} sur {t['notes']} notes.",
    ]
    repartition = ", ".join(f"{n}/5 : {c}" for n, c in s["repartition"].items() if c)
    regions = [
        f"{nom} : {nb} notes, {_moyenne({'moyenne': moy})}"
        for nom, nb, moy in r["regions"]
    ]
    commentaires = r["commentaires"][:max_commentaires]
    reste = len(r["commentaires"]) - len(commentaires)

    def ligne_commentaire(note, region, texte):
        tete = f"{note}/5" if note is not None else "sans note"
        if region:
            tete += f", {region}"
        return tete, texte

    lignes = [prefixe_env() + titre, ""] + resume
    if repartition:
        lignes += ["", f"Répartition : {repartition}"]
    if regions:
        lignes += ["", "Par région :"] + [f"- {x}" for x in regions]
    if commentaires:
        lignes += ["", "Commentaires :"]
        for c in commentaires:
            tete, texte = ligne_commentaire(*c)
            lignes += [f"- {tete} : « {texte} »"]
        if reste > 0:
            lignes += [f"... et {reste} autres, dans l'admin."]
    texte = "\n".join(lignes)

    h = [
        f"<b>{html.escape(prefixe_env() + titre)}</b>",
        "<br>".join(html.escape(x) for x in resume),
    ]
    if repartition:
        h.append(f"Répartition : {html.escape(repartition)}")
    if regions:
        h.append(
            "Par région :<ul>"
            + "".join(f"<li>{html.escape(x)}</li>" for x in regions)
            + "</ul>"
        )
    if commentaires:
        items = []
        for c in commentaires:
            tete, texte_c = ligne_commentaire(*c)
            items.append(
                f"<li>{html.escape(tete)} : « {html_multiligne(texte_c)} »</li>"
            )
        bloc = "Commentaires :<ul>" + "".join(items) + "</ul>"
        if reste > 0:
            bloc += f"... et {reste} autres, dans l'admin."
        h.append(bloc)
    return sujet, texte, "<br><br>".join(h)


def envoyer_hebdo(rapport, email, tchap):
    """Envoie le rapport sur les canaux demandes. Renvoie {canal: bool}."""
    resultats = {}
    if email:
        sujet, texte, _ = message_hebdo(rapport)
        resultats["email"] = _essayer("email", envoyer_email, sujet, texte)
    if tchap:
        _, texte, texte_html = message_hebdo(rapport, COMMENTAIRES_DANS_RAPPORT_TCHAP)
        resultats["tchap"] = _essayer("tchap", envoyer_tchap, texte, texte_html)
    return resultats

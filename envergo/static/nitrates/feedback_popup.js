/* #284 / #435 / #518 / #722 — Encart « Donnez votre avis ».
 *
 * L'encart (note + commentaire, puis proposition bêta-testeur) est présent sur
 * toutes les pages (fragment _retours.html) :
 *   - ouverture MANUELLE par le bouton flottant « Donnez votre avis »,
 *     à tout moment, autant de fois que voulu (on peut redonner son avis) ;
 *   - ouverture AUTOMATIQUE une fois par « visite », à la fin d'une
 *     simulation (page résultat, marqueur [data-nitrates-fin-simulation]).
 *     #722 : une visite = 6 h. L'horodatage de la dernière sollicitation
 *     (auto ou clic sur le bouton) est gardé en localStorage ; passé 6 h,
 *     l'encart revient, que la personne ait déjà donné un avis ou fermé.
 *     Déclencheurs : intention de sortie au curseur (desktop, après 5 s),
 *     sinon 10 s de page visible après le résultat (onglet masqué : pause).
 *   - mesure (#722) : « armé » (l'encart peut s'ouvrir seul sur cette page)
 *     et « affiché » (auto / manuel) partent vers /api/mesure-avis/ pour le
 *     tableau KPI, et vers Matomo (catégorie « Avis »).
 *   - la proposition « devenir bêta-testeur » n'est faite qu'une fois par
 *     session (sessionStorage), et plus du tout une fois l'email laissé.
 *
 * L'encart est NON MODAL (aria-live) : pas de vol de focus à l'ouverture auto.
 * Envoi : POST JSON /api/retour/ avec token CSRF. Le cookie de session relie
 * le feedback a l'email ajoute ensuite (retour_id), cf. #645.
 */
(function () {
  "use strict";

  // #722 : horodatage (ms) de la derniere sollicitation. Nouvelle cle : les
  // flags v1 (permanents) sont ignores, tout le monde est resollicite.
  var STORAGE_KEY = "nitrates_feedback_v2";
  var TTL_SOLLICITATION_MS = 6 * 3600 * 1000; // une « visite » = 6 h
  var BETA_SESSION_KEY = "nitrates_beta_propose"; // proposition faite cette session
  var BETA_INSCRIT_KEY = "nitrates_beta_inscrit"; // email laisse : plus de proposition
  var DELAI_AFFICHAGE_MS = 10000; // 10 s de page visible apres le resultat
  var DELAI_ARMEMENT_MS = 5000; // temps de lecture mini avant d'armer l'exit intent

  function lire(stockage, cle) {
    try {
      return window[stockage].getItem(cle);
    } catch (e) {
      return null; // stockage indispo : on tolere
    }
  }

  function ecrire(stockage, cle, valeur) {
    try {
      window[stockage].setItem(cle, valeur);
    } catch (e) {
      /* ignore */
    }
  }

  function dejaDemande() {
    var quand = parseInt(lire("localStorage", STORAGE_KEY) || "", 10);
    if (!quand) return false;
    var age = Date.now() - quand;
    return age >= 0 && age < TTL_SOLLICITATION_MS;
  }

  function marquerDemande() {
    ecrire("localStorage", STORAGE_KEY, String(Date.now()));
  }

  // Relire window._paq a chaque envoi (matomo.js le remplace une fois
  // charge, cf. nitrates_analytics.js).
  function matomo(action, nom, valeur) {
    var evt = ["trackEvent", "Avis", action];
    if (nom !== undefined) evt.push(nom);
    if (valeur !== undefined) evt.push(valeur);
    (window._paq = window._paq || []).push(evt);
  }

  // Le cookie `csrftoken` est HttpOnly (#265) : on lit le jeton dans le champ
  // cache rendu par {% csrf_token %} (fragment _retours.html).
  function getCsrfToken() {
    var input = document.querySelector("input[name=csrfmiddlewaretoken]");
    if (input && input.value) return input.value;
    var m = document.cookie.match("(^|;)\\s*csrftoken\\s*=\\s*([^;]+)");
    return m ? decodeURIComponent(m.pop()) : "";
  }

  function poster(payload) {
    return fetch("/api/retour/", {
      method: "POST",
      credentials: "same-origin", // cookie de session : retour_id lie a la session (#645)
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": getCsrfToken(),
      },
      body: JSON.stringify(payload),
    }).then(function (r) {
      if (!r.ok) throw new Error("HTTP " + r.status);
      return r.json();
    });
  }

  // #722 : armement / affichage de l'encart, pour le tableau KPI. keepalive :
  // l'appel part meme si la personne quitte la page juste apres.
  function mesurer(evenement, mode) {
    matomo(evenement === "arme" ? "EncartArme" : "EncartAffiche", mode);
    try {
      fetch("/api/mesure-avis/", {
        method: "POST",
        credentials: "same-origin",
        keepalive: true,
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": getCsrfToken(),
        },
        body: JSON.stringify({ evenement: evenement, mode: mode }),
      }).catch(function () {
        /* mesure best-effort */
      });
    } catch (e) {
      /* fetch indisponible : tant pis pour la mesure */
    }
  }

  function init() {
    var root = document.getElementById("nitrates-feedback");
    if (!root) return;
    var toggle = document.getElementById("nitrates-avis-toggle");
    var retours = document.getElementById("nitrates-retours");

    var voletNote = root.querySelector("[data-feedback-volet-note]");
    var voletEmail = root.querySelector("[data-feedback-volet-email]");
    var voletMerci = root.querySelector("[data-feedback-merci]");
    var erreurNote = root.querySelector("[data-feedback-erreur-note]");
    var erreurEmail = root.querySelector("[data-feedback-erreur-email]");
    var submitNote = root.querySelector("[data-feedback-submit-note]");
    var submitEmail = root.querySelector("[data-feedback-submit-email]");
    var commentaire = root.querySelector("#nitrates-feedback-commentaire");
    var email = root.querySelector("#nitrates-feedback-email");
    var consent = root.querySelector("#nitrates-feedback-consent");
    var stars = Array.prototype.slice.call(
      root.querySelectorAll("[data-feedback-note]")
    );

    var noteChoisie = null;
    var retourId = null; // id de l'entree feedback creee au volet 1
    var ouvert = false;

    // ── Etoiles ────────────────────────────────────────────────────────────
    function allumerJusqua(idx) {
      stars.forEach(function (s, i) {
        s.classList.toggle("is-on", i <= idx);
      });
    }
    function refletSelection() {
      allumerJusqua(noteChoisie === null ? -1 : noteChoisie - 1);
    }
    stars.forEach(function (star, i) {
      star.addEventListener("mouseenter", function () {
        allumerJusqua(i);
      });
      star.addEventListener("click", function () {
        noteChoisie = parseInt(star.getAttribute("data-feedback-note"), 10);
        stars.forEach(function (s, j) {
          s.setAttribute("aria-checked", j === i ? "true" : "false");
        });
        refletSelection();
        submitNote.disabled = false; // envoi possible des qu'une note est mise
      });
    });
    root
      .querySelector(".nitrates-feedback__stars")
      .addEventListener("mouseleave", refletSelection);

    // ── Etat ───────────────────────────────────────────────────────────────
    function reinitialiser() {
      noteChoisie = null;
      retourId = null;
      commentaire.value = "";
      email.value = "";
      consent.checked = false;
      stars.forEach(function (s) {
        s.setAttribute("aria-checked", "false");
      });
      refletSelection();
      submitNote.disabled = true;
      submitEmail.disabled = true;
      erreurNote.hidden = true;
      erreurEmail.hidden = true;
      voletNote.hidden = false;
      voletEmail.hidden = true;
      voletMerci.hidden = true;
    }

    function montrer(mode) {
      mesurer("affiche", mode);
      ouvert = true;
      root.hidden = false;
      if (toggle) toggle.setAttribute("aria-expanded", "true");
    }

    function fermer() {
      if (!ouvert) return;
      // Une note saisie mais pas envoyee part quand meme (best-effort).
      if (noteChoisie !== null && retourId === null) {
        envoyerNote(true);
      }
      ouvert = false;
      root.hidden = true;
      root.classList.remove("nitrates-feedback--efface");
      if (toggle) toggle.setAttribute("aria-expanded", "false");
    }

    // Ouverture manuelle : formulaire vierge, focus sur la premiere etoile.
    function ouvrirManuel() {
      reinitialiser();
      montrer("manuel");
      // Deja sollicite (de son fait) : pas d'ouverture auto avant 6 h.
      marquerDemande();
      if (stars[0]) stars[0].focus();
    }

    if (toggle) {
      toggle.addEventListener("click", function () {
        if (ouvert) fermer();
        else ouvrirManuel();
      });
    }
    root.querySelectorAll("[data-feedback-dismiss]").forEach(function (el) {
      el.addEventListener("click", fermer);
    });
    root.querySelector("[data-feedback-email-non]").addEventListener("click", fermer);
    root.querySelector("[data-feedback-fermer]").addEventListener("click", fermer);
    document.addEventListener("keydown", function (e) {
      if (
        ouvert &&
        e.key === "Escape" &&
        !root.classList.contains("nitrates-feedback--efface")
      ) {
        fermer();
      }
    });

    // ── Volet 1 : note + commentaire (SANS email) ──────────────────────────
    function proposerBeta() {
      return (
        !lire("sessionStorage", BETA_SESSION_KEY) &&
        !lire("localStorage", BETA_INSCRIT_KEY)
      );
    }

    function envoyerNote(silencieux) {
      if (noteChoisie === null) return Promise.resolve();
      submitNote.disabled = true;
      erreurNote.hidden = true;
      return poster({
        type: "feedback",
        note: noteChoisie,
        commentaire: (commentaire.value || "").trim(),
        region_code: (retours && retours.getAttribute("data-region-code")) || "",
        contexte: { source: "encart_avis", page: window.location.pathname },
      })
        .then(function (data) {
          retourId = data.id;
          matomo("AvisEnvoye", silencieux ? "fermeture" : "envoi", noteChoisie);
          if (silencieux) return;
          voletNote.hidden = true;
          if (proposerBeta()) {
            ecrire("sessionStorage", BETA_SESSION_KEY, "1");
            voletEmail.hidden = false;
            email.focus();
          } else {
            voletMerci.hidden = false;
          }
        })
        .catch(function () {
          if (!silencieux) {
            erreurNote.hidden = false;
            submitNote.disabled = false;
          }
        });
    }
    submitNote.addEventListener("click", function () {
      envoyerNote(false);
    });

    // ── Volet 2 : email bêta-testeur, attache a l'entree du volet 1 ─────────
    function majBoutonEmail() {
      submitEmail.disabled = !((email.value || "").trim() && consent.checked);
    }
    email.addEventListener("input", majBoutonEmail);
    consent.addEventListener("change", majBoutonEmail);

    submitEmail.addEventListener("click", function () {
      var emailVal = (email.value || "").trim();
      if (!emailVal || !consent.checked || retourId === null) return;
      submitEmail.disabled = true;
      erreurEmail.hidden = true;
      poster({ retour_id: retourId, email: emailVal, consentement_email: true })
        .then(function () {
          ecrire("localStorage", BETA_INSCRIT_KEY, "1");
          voletEmail.hidden = true;
          voletMerci.hidden = false;
        })
        .catch(function () {
          erreurEmail.hidden = false;
          submitEmail.disabled = false;
        });
    });

    // ── Ouverture automatique : fin de simulation, une fois par 6 h ─────────
    // #273 : la fin de simulation peut arriver sans rechargement (soumission
    // htmx) -> on (re)tente d'armer a chaque nitrates:rendu-remplace ; une
    // seule fois par page.
    var armee = false;
    function armerOuvertureAuto() {
      if (armee) return;
      if (!document.querySelector("[data-nitrates-fin-simulation]")) return;
      if (dejaDemande()) return;
      armee = true;
      mesurer("arme", "auto");

      // Anti-collision (#435) : cartes de definition et drawer conditions
      // partagent le bord droit. On n'ouvre pas tant qu'ils sont affiches, et
      // s'ils s'ouvrent apres nous on s'efface le temps qu'ils se referment.
      function encombrementActif() {
        return (
          document.body.classList.contains("drawer-open") ||
          !!document.querySelector(".def-carte--ouverte")
        );
      }

      var autoFaite = false;
      var ouvertureEnAttente = false;

      function ouvrirAuto() {
        if (autoFaite || ouvert || dejaDemande()) return;
        if (encombrementActif()) {
          ouvertureEnAttente = true;
          return;
        }
        autoFaite = true;
        marquerDemande(); // plus d'ouverture auto avant 6 h
        reinitialiser();
        montrer("auto"); // non modal : pas de vol de focus
      }

      window.setInterval(function () {
        if (ouvert) {
          root.classList.toggle("nitrates-feedback--efface", encombrementActif());
        } else if (ouvertureEnAttente && !encombrementActif()) {
          ouvertureEnAttente = false;
          ouvrirAuto();
        }
      }, 1000);

      // Declencheur 1 : intention de sortie au curseur (sortie par le haut du
      // viewport), arme apres un temps de lecture minimal.
      var armementExit = Date.now() + DELAI_ARMEMENT_MS;
      document.addEventListener("mouseout", function (e) {
        if (autoFaite || ouvert) return;
        if (Date.now() < armementExit) return;
        if (e.relatedTarget !== null) return;
        if (e.clientY > 0) return;
        ouvrirAuto();
      });

      // Declencheur 2 (#722) : DELAI_AFFICHAGE_MS de page VISIBLE depuis
      // l'armement, que la personne clique ou non (on veut qu'il s'affiche).
      // Onglet masque : le compteur s'arrete et reprend au retour.
      var visibleMs = 0;
      var dernierTic = Date.now();
      var pollTimer = window.setInterval(function () {
        var maintenant = Date.now();
        if (document.visibilityState === "visible") {
          visibleMs += maintenant - dernierTic;
        }
        dernierTic = maintenant;
        if (autoFaite || ouvert) {
          window.clearInterval(pollTimer);
          return;
        }
        if (visibleMs >= DELAI_AFFICHAGE_MS) {
          window.clearInterval(pollTimer);
          ouvrirAuto();
        }
      }, 250);
    }

    armerOuvertureAuto();
    document.addEventListener("nitrates:rendu-remplace", armerOuvertureAuto);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();

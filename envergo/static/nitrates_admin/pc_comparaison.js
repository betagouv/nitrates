// Comparaison de la PC ouverte avec une autre PC (#714).
//
// Le selecteur « Comparer avec… » ouvre un panneau a droite du formulaire :
// les deux contenus alignes (cf. nitrates/comparaison_pc.py). La PC ouverte
// est comparee telle qu'en cours de modification dans l'editeur (sans
// enregistrer), le panneau se met a jour quand on ecrit. L'autre PC est en
// lecture seule : le panneau n'a aucun bouton d'ecriture.
// Le choix est garde dans l'URL (?comparer=...) : recharger la page ou la
// partager garde la comparaison.

(function () {
  "use strict";

  const panneau = document.querySelector("[data-pc-comparaison]");
  if (!panneau) return;
  const contenu = panneau.querySelector("[data-pc-comparaison-contenu]");
  const etat = panneau.querySelector("[data-pc-comparaison-etat]");
  const selecteur = document.querySelector("[data-pc-comparer]");
  const formChoix = document.querySelector("[data-pc-comparer-form]");
  const url = panneau.getAttribute("data-url");
  const pc = panneau.getAttribute("data-pc");
  const DELAI_MAJ = 800;

  let autre = "";
  // Contenu de l'editeur envoye seulement une fois qu'on y a ecrit : avant,
  // on compare la version enregistree.
  let modifie = false;
  let minuterie = null;
  let requete = 0;

  function csrf() {
    const input = document.querySelector("[name=csrfmiddlewaretoken]");
    return input ? input.value : "";
  }

  function textareaBlocs() {
    return document.querySelector("textarea[data-contenu-rich-editor]");
  }

  function lireBlocs() {
    if (!modifie) return Promise.resolve(null);
    const t = textareaBlocs();
    if (t && typeof t.crLireBlocs === "function") {
      return t.crLireBlocs().catch(() => null);
    }
    return Promise.resolve(null);
  }

  function majUrl() {
    const u = new URL(window.location.href);
    if (autre) u.searchParams.set("comparer", autre);
    else u.searchParams.delete("comparer");
    window.history.replaceState(null, "", u.toString());
  }

  function charger() {
    if (!autre) return;
    const numero = ++requete;
    etat.textContent = "mise à jour…";
    lireBlocs().then((blocs) => {
      const corps = new URLSearchParams({ a: pc, b: autre });
      if (blocs) corps.set("blocs", JSON.stringify(blocs));
      return fetch(url, {
        method: "POST",
        headers: { "X-CSRFToken": csrf(), "Content-Type": "application/x-www-form-urlencoded" },
        body: corps.toString(),
        credentials: "same-origin",
      })
        .then((r) => {
          if (r.status === 404) throw new Error("PC « " + autre + " » introuvable");
          if (!r.ok) throw new Error("erreur " + r.status);
          return r.text();
        })
        .then((html) => {
          if (numero !== requete) return;
          contenu.innerHTML = html;
          etat.textContent = "";
        })
        .catch((e) => {
          if (numero !== requete) return;
          etat.textContent = "";
          contenu.textContent = String(e.message || e);
        });
    });
  }

  function ouvrir(identifiant) {
    autre = (identifiant || "").trim();
    if (!autre) return;
    panneau.hidden = false;
    document.body.classList.add("pc-comparaison-ouverte");
    if (selecteur) selecteur.open = false;
    majUrl();
    charger();
  }

  function fermer() {
    autre = "";
    panneau.hidden = true;
    document.body.classList.remove("pc-comparaison-ouverte", "pc-comparaison-large");
    contenu.innerHTML = "";
    majUrl();
  }

  if (formChoix) {
    formChoix.addEventListener("submit", (e) => {
      e.preventDefault();
      ouvrir(new FormData(formChoix).get("comparer"));
    });
  }
  panneau.querySelector("[data-pc-comparaison-fermer]").addEventListener("click", fermer);
  panneau.querySelector("[data-pc-comparaison-large]").addEventListener("click", () => {
    document.body.classList.toggle("pc-comparaison-large");
  });

  // Modifications dans l'editeur : on rafraichit apres une courte pause.
  document.addEventListener("cr:change", () => {
    modifie = true;
    if (!autre) return;
    clearTimeout(minuterie);
    minuterie = setTimeout(charger, DELAI_MAJ);
  });

  const initiale = panneau.getAttribute("data-initiale");
  if (initiale) {
    // L'editeur se monte au DOMContentLoaded : on lui laisse le temps.
    window.addEventListener("load", () => ouvrir(initiale));
  }
})();

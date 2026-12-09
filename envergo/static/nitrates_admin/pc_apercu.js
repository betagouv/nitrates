// PC cliquables dans les arbres (#716).
//
// Les codes de prescription sont des liens (cf. filtre liens_pc) : clic ou
// ctrl-clic = fiche de la PC dans un nouvel onglet. Au survol, une infobulle
// montre la PC rendue comme sur le site public (apercu en cadre, page
// contenu-rich/preview?nu=1).
// Dans le formulaire d'une regle, un petit lien a cote de chaque select de PC
// suit la valeur choisie.

(function () {
  "use strict";

  const DELAI_OUVERTURE = 350;
  const DELAI_FERMETURE = 250;
  const URL_APERCU = "/admin/nitrates/contenu-rich/preview/?type=pc&nu=1&id=";
  const URL_FICHE = "/admin/nitrates/pc/";

  let bulle = null;
  let cadre = null;
  let titre = null;
  let minuterieOuverture = null;
  let minuterieFermeture = null;
  let lienCourant = null;

  function creerBulle() {
    bulle = document.createElement("div");
    bulle.className = "pc-apercu";
    bulle.setAttribute("role", "tooltip");
    titre = document.createElement("div");
    titre.className = "pc-apercu__titre";
    cadre = document.createElement("iframe");
    cadre.className = "pc-apercu__cadre";
    cadre.setAttribute("title", "Aperçu de la PC");
    bulle.appendChild(titre);
    bulle.appendChild(cadre);
    bulle.addEventListener("mouseenter", () => clearTimeout(minuterieFermeture));
    bulle.addEventListener("mouseleave", fermerBientot);
    document.body.appendChild(bulle);
  }

  function placer(lien) {
    const r = lien.getBoundingClientRect();
    const largeur = Math.min(560, window.innerWidth - 24);
    const hauteur = Math.min(420, window.innerHeight - 24);
    let gauche = Math.min(r.left, window.innerWidth - largeur - 12);
    let haut = r.bottom + 6;
    if (haut + hauteur > window.innerHeight - 12) haut = Math.max(12, r.top - hauteur - 6);
    bulle.style.width = largeur + "px";
    bulle.style.height = hauteur + "px";
    bulle.style.left = Math.max(12, gauche) + "px";
    bulle.style.top = haut + "px";
  }

  function ouvrir(lien) {
    const code = lien.getAttribute("data-pc-apercu");
    if (!code) return;
    if (!bulle) creerBulle();
    clearTimeout(minuterieFermeture);
    if (lienCourant !== lien) {
      titre.textContent = code.toUpperCase() + " · clic : fiche dans un nouvel onglet";
      const src = URL_APERCU + encodeURIComponent(code);
      if (cadre.getAttribute("src") !== src) cadre.setAttribute("src", src);
      lienCourant = lien;
    }
    placer(lien);
    bulle.classList.add("is-ouverte");
  }

  function fermer() {
    if (bulle) bulle.classList.remove("is-ouverte");
    lienCourant = null;
  }

  function fermerBientot() {
    clearTimeout(minuterieOuverture);
    clearTimeout(minuterieFermeture);
    minuterieFermeture = setTimeout(fermer, DELAI_FERMETURE);
  }

  document.addEventListener("mouseover", (e) => {
    const lien = e.target.closest && e.target.closest("[data-pc-apercu]");
    if (!lien) return;
    clearTimeout(minuterieFermeture);
    clearTimeout(minuterieOuverture);
    minuterieOuverture = setTimeout(() => ouvrir(lien), DELAI_OUVERTURE);
  });

  document.addEventListener("mouseout", (e) => {
    const lien = e.target.closest && e.target.closest("[data-pc-apercu]");
    if (lien && !lien.contains(e.relatedTarget)) fermerBientot();
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") fermer();
  });

  // Le clic sur un lien de PC ne doit pas declencher les actions du bloc qui
  // le contient (depliage, edition) : on arrete la propagation sans empecher
  // la navigation.
  document.addEventListener(
    "click",
    (e) => {
      const lien = e.target.closest && e.target.closest(".yaml-tree__pc-lien");
      if (lien) e.stopPropagation();
    },
    true,
  );

  // ─── Vues YAML (CodeMirror) : ctrl-clic ou cmd-clic sur un code de PC ────

  const MOTIF_PC = /^["']?(pc[a-z0-9_]*)["']?$/i;

  document.addEventListener(
    "mousedown",
    (e) => {
      if (!(e.ctrlKey || e.metaKey) || e.button !== 0) return;
      const zone = e.target.closest && e.target.closest(".CodeMirror");
      if (!zone || !zone.CodeMirror) return;
      const cm = zone.CodeMirror;
      const pos = cm.coordsChar({ left: e.clientX, top: e.clientY }, "window");
      // Le mode YAML decoupe les scalaires caractere par caractere : on prend
      // le mot sous le curseur.
      const mot = cm.findWordAt(pos);
      const m = cm.getRange(mot.anchor, mot.head).trim().match(MOTIF_PC);
      if (!m) return;
      e.preventDefault();
      e.stopPropagation();
      window.open(URL_FICHE + encodeURIComponent(m[1].toLowerCase()) + "/", "_blank", "noopener");
    },
    true,
  );

  // ─── Formulaire d'une regle : lien a cote de chaque select de PC ─────────

  function majLienSelect(select) {
    const ligne = select.closest("[data-pc-row]");
    if (!ligne) return;
    let lien = ligne.querySelector(".yaml-tree__pc-lien--form");
    if (!lien) {
      lien = document.createElement("a");
      lien.className = "yaml-tree__pc-lien yaml-tree__pc-lien--form";
      lien.target = "_blank";
      lien.rel = "noopener";
      lien.textContent = "↗";
      select.insertAdjacentElement("afterend", lien);
    }
    const code = select.value;
    lien.hidden = !code;
    lien.href = code ? URL_FICHE + encodeURIComponent(code) + "/" : "#";
    lien.setAttribute("data-pc-apercu", code);
    lien.title = code ? "Ouvrir la PC " + code + " (nouvel onglet)" : "";
  }

  function brancherSelects(racine) {
    (racine || document).querySelectorAll("select[data-pc-select]").forEach(majLienSelect);
  }

  document.addEventListener("change", (e) => {
    if (e.target.matches && e.target.matches("select[data-pc-select]")) majLienSelect(e.target);
  });
  // Ligne ajoutee par « + ajouter une prescription » (clone de la 1re).
  document.addEventListener("click", (e) => {
    if (e.target.closest && e.target.closest("[data-pc-add]")) setTimeout(() => brancherSelects(document), 0);
  });
  document.addEventListener("DOMContentLoaded", () => brancherSelects(document));
  document.addEventListener("htmx:afterSettle", () => brancherSelects(document));
})();

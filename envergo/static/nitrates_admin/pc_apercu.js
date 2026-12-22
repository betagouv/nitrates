// PC cliquables dans les arbres (#716).
//
// Les codes de prescription sont des liens (cf. filtre liens_pc) : clic ou
// ctrl-clic = fiche de la PC dans un nouvel onglet. Au survol, une infobulle
// montre la PC rendue comme sur le site public (apercu en cadre, page
// contenu-rich/preview?nu=1).
// #757 : l'arbre cite des codes de base (pc12). L'infobulle montre la PC que
// le simulateur affiche vraiment pour la geo de l'arbre, apres fusion et
// declinaison regionale ou ZAR : « pc12 barree → pc12_bzh », les deux
// cliquables. Le survol d'un code de l'en-tete montre son apercu.
// Dans le formulaire d'une regle, un petit lien a cote de chaque select de PC
// suit la valeur choisie.

(function () {
  "use strict";

  const DELAI_OUVERTURE = 350;
  const DELAI_FERMETURE = 250;
  const URL_APERCU = "/admin/nitrates/contenu-rich/preview/?type=pc&nu=1&id=";
  const URL_FICHE = "/admin/nitrates/pc/";
  const URL_RESOLUTION = "/admin/nitrates/pc-resolution/";
  // Arbre affiche (vue arbre) : pose sur la balise script par le gabarit.
  const ARBRE_PAGE = document.currentScript
    ? document.currentScript.getAttribute("data-pc-tree")
    : null;

  let bulle = null;
  let cadre = null;
  let titre = null;
  let minuterieOuverture = null;
  let minuterieFermeture = null;
  let lienCourant = null;
  const resolutions = new Map();

  // Geo pour laquelle resoudre la PC : l'arbre qui porte le lien, sinon celui
  // de la page, sinon la region choisie dans la vue cascade.
  function contexteGeo(lien) {
    const porteur = lien.closest("[data-pc-tree]");
    const arbre = (porteur && porteur.getAttribute("data-pc-tree")) || ARBRE_PAGE;
    if (arbre) return "&tree=" + encodeURIComponent(arbre);
    const territoire = document.getElementById("cascade-territoire");
    if (territoire && /^\d+$/.test(territoire.value)) {
      return "&region=" + encodeURIComponent(territoire.value);
    }
    return "";
  }

  function resoudre(lien, code) {
    const groupe = lien.getAttribute("data-pc-groupe") || code;
    const url =
      URL_RESOLUTION +
      "?code=" +
      encodeURIComponent(code) +
      "&groupe=" +
      encodeURIComponent(groupe) +
      contexteGeo(lien);
    if (!resolutions.has(url)) {
      resolutions.set(
        url,
        fetch(url, { credentials: "same-origin", headers: { Accept: "application/json" } })
          .then((r) => (r.ok ? r.json() : null))
          .catch(() => null),
      );
    }
    return resolutions.get(url);
  }

  function montrer(code) {
    const src = URL_APERCU + encodeURIComponent(code);
    if (cadre.getAttribute("src") !== src) cadre.setAttribute("src", src);
    titre.querySelectorAll(".pc-apercu__code").forEach((a) => {
      a.classList.toggle("is-montree", a.getAttribute("data-code") === code);
    });
  }

  // Code de l'en-tete : clic = fiche, survol = son apercu. Construit par le
  // DOM, jamais par innerHTML (les codes viennent des arbres).
  function codeEntete(code, barre) {
    const a = document.createElement("a");
    a.className = "pc-apercu__code" + (barre ? " pc-apercu__code--barre" : "");
    a.href = URL_FICHE + encodeURIComponent(code) + "/";
    a.target = "_blank";
    a.rel = "noopener";
    a.textContent = code.toUpperCase();
    a.setAttribute("data-code", code);
    a.title = "Ouvrir la PC " + code + " (nouvel onglet)";
    a.addEventListener("mouseenter", () => montrer(code));
    a.addEventListener("focus", () => montrer(code));
    return a;
  }

  function note(texte) {
    const s = document.createElement("span");
    s.className = "pc-apercu__note";
    s.textContent = texte;
    return s;
  }

  // En-tete de l'infobulle. Sans resolution (ou identique au code) : le code
  // seul. Sinon le code de l'arbre barre, puis la PC affichee.
  function ecrireEntete(code, res) {
    titre.replaceChildren();
    if (!res || !res.differe) {
      titre.appendChild(codeEntete(code, false));
      const ailleurs = (res && res.declinaisons) || [];
      if (ailleurs.length) {
        titre.appendChild(note("déclinée :"));
        ailleurs.forEach((d) => {
          titre.appendChild(codeEntete(d.code, false));
          if (d.zone) titre.appendChild(note("(" + d.zone + ")"));
        });
      } else {
        titre.appendChild(note("clic : fiche dans un nouvel onglet"));
      }
      return code;
    }
    titre.appendChild(codeEntete(code, true));
    titre.appendChild(note("→"));
    titre.appendChild(codeEntete(res.resolue, false));
    const precisions = [];
    if (res.fusion) precisions.push("fusion de " + res.fusion.composants.join(" + "));
    if (res.geo) precisions.push(res.geo);
    if (precisions.length) titre.appendChild(note("· " + precisions.join(" · ")));
    return res.resolue;
  }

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
      lienCourant = lien;
      ecrireEntete(code, null);
      // L'apercu attend la resolution : pas d'affichage de la PC de base
      // suivi d'un saut vers la PC declinee.
      resoudre(lien, code).then((res) => {
        if (lienCourant !== lien) return;
        montrer(ecrireEntete(code, res));
      });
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

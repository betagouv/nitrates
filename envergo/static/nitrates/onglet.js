// Onglets parlants (#701) : favicon et titre propres a chaque page.
//
// La page decrit son onglet dans des <meta> (cf. tag {% onglet_meta %}) :
//   onglet-icone    emoji de la section (🌳 arbre, 📜 PC, 🗓️ resultat...) ;
//   onglet-badge    pastille sous l'icone (sigle de region : AURA, GE, PAN) ;
//   onglet-defilant "1" : le titre (le cas simule) defile en boucle.
// Le favicon est un SVG genere a la volee (icone + pastille), sans requete.
// Sans meta icone (visiteur anonyme du site public), le favicon officiel reste.
//
// Apres une soumission htmx du simulateur (#273), soumission_partielle.js
// reprend <title> et ces <meta> de la nouvelle page puis emet
// `nitrates:rendu-remplace` : on se recale dessus.

(function () {
  "use strict";

  const _isNode =
    typeof module !== "undefined" &&
    module.exports &&
    typeof document === "undefined";

  const SEPARATEUR = "   •   ";
  const PAS_MS = 300;

  // ─── Logique PURE (testable en Node) ────────────────────────────────────

  function echapper(texte) {
    return String(texte)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  // Favicon SVG : l'icone seule, ou l'icone en haut et la pastille dessous
  // (texte comprime pour tenir dans la largeur, lisible a 32 px).
  function faviconSvg(icone, badge) {
    badge = (badge || "").slice(0, 4);
    let svg =
      '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">';
    if (!badge) {
      svg +=
        '<text x="32" y="54" font-size="54" text-anchor="middle">' +
        echapper(icone) +
        "</text>";
    } else {
      const largeur = Math.min(60, 8 + badge.length * 15);
      svg +=
        '<text x="32" y="31" font-size="32" text-anchor="middle">' +
        echapper(icone) +
        "</text>" +
        '<rect x="0" y="34" width="64" height="30" rx="7" fill="#000091"/>' +
        '<text x="32" y="58" font-size="25" font-weight="700" ' +
        'font-family="Arial,Helvetica,sans-serif" fill="#fff" ' +
        'text-anchor="middle" textLength="' +
        largeur +
        '" lengthAdjust="spacingAndGlyphs">' +
        echapper(badge) +
        "</text>";
    }
    return "data:image/svg+xml," + encodeURIComponent(svg + "</svg>");
  }

  // Titre a l'instant `pas` du defilement : rotation d'un caractere par pas
  // (par point de code, pour ne jamais couper un emoji ou un accent compose).
  function titreDefile(titre, pas) {
    const caracteres = Array.from(titre + SEPARATEUR);
    const i = pas % caracteres.length;
    return caracteres.slice(i).concat(caracteres.slice(0, i)).join("");
  }

  if (_isNode) {
    module.exports = { faviconSvg, titreDefile, echapper };
    return;
  }

  // ─── Navigateur ─────────────────────────────────────────────────────────

  let minuterie = null;

  function meta(nom) {
    const m = document.querySelector('meta[name="onglet-' + nom + '"]');
    return m ? m.getAttribute("content") || "" : "";
  }

  function poserFavicon() {
    const icone = meta("icone");
    if (!icone) return;
    document
      .querySelectorAll('link[rel="icon"], link[rel="shortcut icon"]')
      .forEach(function (l) {
        if (!l.hasAttribute("data-onglet")) l.remove();
      });
    let lien = document.querySelector("link[data-onglet]");
    if (!lien) {
      lien = document.createElement("link");
      lien.rel = "icon";
      lien.type = "image/svg+xml";
      lien.setAttribute("data-onglet", "");
      document.head.appendChild(lien);
    }
    lien.href = faviconSvg(icone, meta("badge"));
  }

  function defiler() {
    clearInterval(minuterie);
    minuterie = null;
    if (meta("defilant") !== "1") return;
    if (
      window.matchMedia &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches
    ) {
      return;
    }
    const titre = document.title.trim();
    if (!titre) return;
    let pas = 0;
    minuterie = setInterval(function () {
      pas += 1;
      document.title = titreDefile(titre, pas);
    }, PAS_MS);
  }

  function appliquer() {
    poserFavicon();
    defiler();
  }

  appliquer();
  document.addEventListener("nitrates:rendu-remplace", appliquer);
})();

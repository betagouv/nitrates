// Bandeau « evaluation hors cascade » (#684).
//
// Quand le simulateur evalue un seul arbre (?draft_tree_id=<pk>), le bandeau
// propose de revenir a la cascade globale. Le lien rendu par le serveur porte
// l'URL du premier rendu ; apres une soumission htmx (soumission_partielle.js)
// l'URL a change. Au clic, on repart donc de l'URL COURANTE, sans
// draft_tree_id. Rechargement complet volontaire : le formulaire et les
// champs passthrough sont reconstruits sans le parametre.

(function () {
  "use strict";

  function urlSansArbre(pathname, search) {
    const params = new URLSearchParams(search || "");
    params.delete("draft_tree_id");
    const qs = params.toString();
    return pathname + (qs ? `?${qs}` : "");
  }

  if (typeof module !== "undefined" && module.exports && typeof document === "undefined") {
    module.exports = { urlSansArbre };
    return;
  }

  document.addEventListener("click", function (e) {
    const lien = e.target.closest && e.target.closest("[data-arbre-apercu-cascade]");
    if (!lien) return;
    lien.href = urlSansArbre(window.location.pathname, window.location.search);
  });
})();

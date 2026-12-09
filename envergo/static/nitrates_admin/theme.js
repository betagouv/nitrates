// Dark mode de l'admin nitrates (#720).
//
// Meme reglage que le bouton clair / sombre de l'admin Django : cle `theme`
// du localStorage (auto, light, dark) et attribut data-theme sur <html>.
// On en deduit la classe `theme-sombre` sur <html>, seule utilisee par nos
// feuilles (theme_sombre.css et les regles .theme-sombre des pages) : le choix
// fait dans l'admin Django vaut aussi pour l'editeur d'arbre, et inversement.
//
// Charge en synchrone dans le <head> pour eviter un flash clair.

(function () {
  "use strict";

  const html = document.documentElement;
  const media = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;

  function lire() {
    try {
      return localStorage.getItem("theme") || "auto";
    } catch (e) {
      return "auto";
    }
  }

  function appliquer() {
    if (!html.dataset.theme) html.dataset.theme = lire();
    const theme = html.dataset.theme;
    const sombre = theme === "dark" || (theme === "auto" && !!media && media.matches);
    html.classList.toggle("theme-sombre", sombre);
    html.style.colorScheme = sombre ? "dark" : "light";
    document.querySelectorAll("[data-theme-bascule]").forEach((b) => {
      b.setAttribute("data-theme-actuel", theme);
      b.title =
        "Thème : " + { auto: "automatique (système)", light: "clair", dark: "sombre" }[theme] +
        ". Cliquer pour changer.";
    });
  }

  function basculer() {
    const ordre = media && media.matches ? ["auto", "light", "dark"] : ["auto", "dark", "light"];
    const suivant = ordre[(ordre.indexOf(html.dataset.theme || "auto") + 1) % ordre.length];
    try {
      localStorage.setItem("theme", suivant);
    } catch (e) {
      /* navigation privee : le choix ne survit pas a la page */
    }
    html.dataset.theme = suivant;
  }

  // L'admin Django change data-theme avec son propre bouton.
  new MutationObserver(appliquer).observe(html, { attributes: true, attributeFilter: ["data-theme"] });
  if (media && media.addEventListener) media.addEventListener("change", appliquer);
  // Autre onglet : meme choix partout.
  window.addEventListener("storage", (e) => {
    if (e.key === "theme") html.dataset.theme = e.newValue || "auto";
  });
  document.addEventListener("click", (e) => {
    if (e.target.closest && e.target.closest("[data-theme-bascule]")) basculer();
  });
  document.addEventListener("DOMContentLoaded", appliquer);

  window.nitratesTheme = { appliquer: appliquer, basculer: basculer };
  appliquer();
})();

/**
 * Éditeur d'arbres : champ de filtre au-dessus des listes de cibles de renvoi
 * (#756). Ces listes comptent plusieurs centaines d'entrées : on tape quelques
 * lettres, ou on colle un identifiant, et la liste se réduit aux cibles qui
 * correspondent. La première est sélectionnée, l'identifiant exact en priorité.
 *
 * S'applique à tout `<select data-filtrable>`. Les formulaires sont remplacés
 * par htmx : le branchement est refait à chaque `htmx:afterSettle`. Une liste
 * remplie après coup (nœuds de l'arbre cible) signale ses nouvelles options
 * par l'événement `options:maj`.
 *
 * Les fonctions pures sont exportées pour les tests Node
 * (select_filtrable.test.js).
 */
(function () {
  "use strict";

  // ─── Fonctions pures ────────────────────────────────────────────────────

  // Minuscules sans accents : « Maïs » se trouve en tapant « mais ».
  function normaliser(texte) {
    return String(texte || "")
      .normalize("NFD")
      .replace(/[̀-ͯ]/g, "")
      .toLowerCase();
  }

  // Options ({value, text}) qui contiennent tous les mots de la requête, dans
  // l'identifiant ou le libellé. `exacte` : l'option dont l'identifiant est
  // exactement la requête (cas du copier-coller), sinon null.
  function filtrer(options, requete) {
    const mots = normaliser(requete).split(/\s+/).filter(Boolean);
    const reelles = options.filter(function (o) {
      return o.value !== "";
    });
    if (!mots.length) return { correspondances: reelles, exacte: null };
    const collee = String(requete).trim();
    let exacte = null;
    const correspondances = reelles.filter(function (o) {
      if (o.value === collee) exacte = o;
      const cible = normaliser(o.value + " " + o.text);
      return mots.every(function (m) {
        return cible.indexOf(m) !== -1;
      });
    });
    return { correspondances: correspondances, exacte: exacte };
  }

  function libelleCompte(n, total) {
    if (!n) return "Aucune cible ne correspond.";
    if (n === total) return total + " cibles";
    return n + (n > 1 ? " cibles sur " : " cible sur ") + total;
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = { normaliser, filtrer, libelleCompte };
    return;
  }

  // ─── Branchement ────────────────────────────────────────────────────────

  function lireOptions(select) {
    return Array.from(select.options).map(function (o) {
      return { value: o.value, text: o.textContent.trim(), title: o.title || "" };
    });
  }

  function ecrireOptions(select, options, valeur) {
    select.textContent = "";
    options.forEach(function (o) {
      const opt = document.createElement("option");
      opt.value = o.value;
      opt.textContent = o.text;
      if (o.title) opt.title = o.title;
      select.appendChild(opt);
    });
    select.value = valeur;
  }

  function brancher(select) {
    if (select.dataset.filtreBranche === "1") return;
    select.dataset.filtreBranche = "1";

    const champ = document.createElement("input");
    champ.type = "search";
    champ.className = "select-filtre";
    champ.placeholder = "Filtrer : quelques lettres, ou coller un identifiant";
    champ.autocomplete = "off";
    champ.spellcheck = false;
    champ.setAttribute("aria-label", "Filtrer la liste des cibles");
    const compte = document.createElement("small");
    compte.className = "select-filtre__compte";
    compte.setAttribute("role", "status");
    // Filtre, liste et compteur empiles dans la colonne du champ.
    const bloc = document.createElement("span");
    bloc.className = "select-filtre__bloc";
    select.parentNode.insertBefore(bloc, select);
    bloc.appendChild(champ);
    bloc.appendChild(select);
    bloc.appendChild(compte);

    let toutes = lireOptions(select);
    // Valeur a retrouver quand le filtre est vide : celle d'avant la saisie,
    // ou le dernier choix fait a la main dans la liste.
    let retenue = select.value;

    function appliquer() {
      const neutres = toutes.filter(function (o) {
        return o.value === "";
      });
      const total = toutes.length - neutres.length;
      if (!champ.value.trim()) {
        ecrireOptions(select, toutes, retenue);
        compte.textContent = "";
        compte.classList.remove("select-filtre__compte--vide");
        return;
      }
      const res = filtrer(toutes, champ.value);
      compte.textContent = libelleCompte(res.correspondances.length, total);
      compte.classList.toggle(
        "select-filtre__compte--vide",
        !res.correspondances.length,
      );
      // Rien ne correspond : la liste et le choix en cours ne bougent pas.
      if (!res.correspondances.length) return;
      const choisie = res.exacte || res.correspondances[0];
      ecrireOptions(select, neutres.concat(res.correspondances), choisie.value);
    }

    champ.addEventListener("input", appliquer);
    // Entree dans le filtre : ne pas soumettre le formulaire.
    champ.addEventListener("keydown", function (evt) {
      if (evt.key === "Enter") evt.preventDefault();
    });
    select.addEventListener("change", function () {
      retenue = select.value;
    });
    // Liste remplie apres coup (noeuds de l'arbre cible).
    select.addEventListener("options:maj", function () {
      toutes = lireOptions(select);
      retenue = select.value;
      appliquer();
    });
  }

  function brancherTout() {
    document.querySelectorAll("select[data-filtrable]").forEach(brancher);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", brancherTout);
  } else {
    brancherTout();
  }
  document.addEventListener("htmx:afterSettle", brancherTout);
})();

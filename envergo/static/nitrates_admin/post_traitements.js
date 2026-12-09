/**
 * Éditeur d'arbres : onglets (arbre / post-traitements / rappels) et
 * formulaire des post-traitements (#703).
 *
 * Tout passe par délégation d'événements sur `document` : le tableau et le
 * formulaire sont remplacés par htmx, aucun écouteur n'est à rebrancher.
 *
 * Les fonctions pures (slug, insertion dans la condition) sont exportées pour
 * les tests Node (post_traitements.test.js).
 */
(function () {
  "use strict";

  // ─── Fonctions pures ────────────────────────────────────────────────────

  // Identifiant `pt_…` déduit du nom de la règle (même règle que le serveur,
  // cf. id_depuis_libelle).
  function idDepuisLibelle(libelle) {
    const base = (libelle || "")
      .normalize("NFKD")
      .replace(/[^\x00-\x7f]/g, "")
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "_")
      .replace(/^_+|_+$/g, "")
      .slice(0, 48)
      .replace(/^_+|_+$/g, "");
    return "pt_" + (base || "regle");
  }

  // Insère `extrait` dans `texte` à la position [debut, fin[.
  // Retourne {texte, curseur}.
  //
  // `lier` (clic sur une valeur de l'aide) : l'extrait est une comparaison
  // complète, on la relie à ce qui l'entoure par « and » quand il n'y a pas
  // déjà un opérateur. Cliquer deux valeurs de suite donne
  // « a == 'x' and b == 'y' ».
  function insererDansCondition(texte, debut, fin, extrait, lier) {
    const avant = texte.slice(0, debut);
    const apres = texte.slice(fin);
    if (!lier) {
      return { texte: avant + extrait + apres, curseur: (avant + extrait).length };
    }
    const gauche = avant.replace(/\s+$/, "");
    const droite = apres.replace(/^\s+/, "");
    let avantExtrait = " and ";
    if (gauche === "" || /\($/.test(gauche)) avantExtrait = "";
    else if (/(\band|\bor|\bnot)$/.test(gauche)) avantExtrait = " ";
    let apresExtrait = " and ";
    if (droite === "" || /^\)/.test(droite)) apresExtrait = "";
    else if (/^(and\b|or\b)/.test(droite)) apresExtrait = " ";
    const debutTexte = gauche + avantExtrait + extrait;
    return { texte: debutTexte + apresExtrait + droite, curseur: debutTexte.length };
  }

  // Lit / écrit un paramètre du fragment d'URL (`#a=1&b=2`).
  function lireFragment(hash) {
    const params = {};
    for (const part of (hash || "").replace(/^#/, "").split("&")) {
      if (!part) continue;
      const i = part.indexOf("=");
      const cle = i === -1 ? part : part.slice(0, i);
      params[cle] = i === -1 ? "" : decodeURIComponent(part.slice(i + 1));
    }
    return params;
  }

  function ecrireFragment(params) {
    const morceaux = Object.entries(params).map(([cle, valeur]) =>
      valeur === "" ? cle : cle + "=" + encodeURIComponent(valeur)
    );
    return morceaux.length ? "#" + morceaux.join("&") : "";
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = { idDepuisLibelle, insererDansCondition, lireFragment, ecrireFragment };
    return;
  }

  // ─── Onglets ────────────────────────────────────────────────────────────

  const racine = document.querySelector(".yaml-admin");
  const onglets = racine ? Array.from(racine.querySelectorAll("[data-onglet]")) : [];
  const ONGLET_DEFAUT = "arbre";

  function ongletCourant() {
    return (racine && racine.dataset.ongletActif) || ONGLET_DEFAUT;
  }

  function activerOnglet(nom, memoriser) {
    if (!onglets.some((o) => o.dataset.onglet === nom)) nom = ONGLET_DEFAUT;
    onglets.forEach((o) => {
      const actif = o.dataset.onglet === nom;
      o.setAttribute("aria-selected", actif ? "true" : "false");
      o.tabIndex = actif ? 0 : -1;
    });
    racine.querySelectorAll("[data-panneau]").forEach((p) => {
      p.hidden = p.dataset.panneau !== nom;
    });
    racine.dataset.ongletActif = nom;
    if (!memoriser) return;
    const params = lireFragment(location.hash);
    if (nom === ONGLET_DEFAUT) delete params.onglet;
    else params.onglet = nom;
    history.replaceState(null, "", location.pathname + location.search + ecrireFragment(params));
  }

  function ongletDepuisFragment() {
    const params = lireFragment(location.hash);
    // Un lien direct vers une règle de l'arbre montre toujours l'arbre.
    return params.regle ? ONGLET_DEFAUT : params.onglet || ONGLET_DEFAUT;
  }

  if (onglets.length) {
    activerOnglet(ongletDepuisFragment(), false);
    window.addEventListener("hashchange", () => activerOnglet(ongletDepuisFragment(), false));
    onglets.forEach((o, i) => {
      o.addEventListener("click", () => activerOnglet(o.dataset.onglet, true));
      o.addEventListener("keydown", (e) => {
        let cible = null;
        if (e.key === "ArrowRight") cible = onglets[(i + 1) % onglets.length];
        if (e.key === "ArrowLeft") cible = onglets[(i - 1 + onglets.length) % onglets.length];
        if (e.key === "Home") cible = onglets[0];
        if (e.key === "End") cible = onglets[onglets.length - 1];
        if (!cible) return;
        e.preventDefault();
        activerOnglet(cible.dataset.onglet, true);
        cible.focus();
      });
    });
    // Passer en édition (ou en sortir) garde l'onglet affiché : le fragment
    // est reporté sur les liens et formulaires des bandeaux, le navigateur le
    // conserve à travers la redirection.
    racine.addEventListener(
      "click",
      (e) => {
        if (ongletCourant() === ONGLET_DEFAUT) return;
        const lien = e.target.closest(".yaml-admin__header a[href]");
        if (lien && !lien.getAttribute("href").includes("#")) {
          lien.setAttribute("href", lien.getAttribute("href") + "#onglet=" + ongletCourant());
        }
      },
      true
    );
    racine.addEventListener(
      "submit",
      (e) => {
        if (ongletCourant() === ONGLET_DEFAUT) return;
        const form = e.target.closest(".yaml-admin__header form[action]");
        if (form && !form.getAttribute("action").includes("#")) {
          form.setAttribute("action", form.getAttribute("action") + "#onglet=" + ongletCourant());
        }
      },
      true
    );
  }

  // ─── Formulaire d'une règle ─────────────────────────────────────────────

  function prochainIndice(conteneur) {
    let max = -1;
    conteneur.querySelectorAll("[name]").forEach((el) => {
      const m = el.name.match(/-(\d+)-/);
      if (m) max = Math.max(max, parseInt(m[1], 10));
    });
    return max + 1;
  }

  function ajouterLigne(fiche, nom) {
    const modele = fiche.querySelector(`template[data-pt-modele="${nom}"]`);
    const conteneur = fiche.querySelector(`[data-pt-lignes="${nom}"]`);
    if (!modele || !conteneur) return null;
    const indice = prochainIndice(conteneur);
    const brouillon = document.createElement("div");
    brouillon.innerHTML = modele.innerHTML.replaceAll("__I__", String(indice));
    const ligne = brouillon.firstElementChild;
    conteneur.appendChild(ligne);
    return ligne;
  }

  function champCondition(depuis) {
    const fiche = depuis.closest("[data-pt-fiche]");
    return fiche ? fiche.querySelector("[data-pt-condition]") : null;
  }

  // Position d'insertion : la sélection du champ s'il a déjà eu le focus ;
  // sinon la fin du texte (un champ jamais cliqué a son curseur au début, y
  // insérer une valeur la collerait devant la condition existante).
  function selection(champ) {
    if (champ.dataset.ptCurseur !== "1") {
      return [champ.value.length, champ.value.length];
    }
    return [champ.selectionStart, champ.selectionEnd];
  }

  document.addEventListener("focusin", (e) => {
    const champ = e.target.closest("[data-pt-condition]");
    if (champ) champ.dataset.ptCurseur = "1";
  });

  function ecrireCondition(champ, resultat) {
    champ.value = resultat.texte;
    champ.dataset.ptCurseur = "1";
    champ.focus();
    champ.setSelectionRange(resultat.curseur, resultat.curseur);
    // Rafraîchit le diagnostic (htmx écoute `pt-verifier` sur le champ).
    champ.dispatchEvent(new Event("pt-verifier", { bubbles: true }));
  }

  document.addEventListener("click", (e) => {
    const fiche = e.target.closest("[data-pt-fiche]");
    if (!fiche) return;

    const ajouter = e.target.closest("[data-pt-ajouter]");
    if (ajouter) {
      const ligne = ajouterLigne(fiche, ajouter.dataset.ptAjouter);
      const premier = ligne && ligne.querySelector("select, input");
      if (premier) premier.focus();
      return;
    }

    const retirer = e.target.closest("[data-pt-retirer]");
    if (retirer) {
      const ligne = retirer.closest("[data-pt-ligne]");
      if (ligne) ligne.remove();
      return;
    }

    const valeur = e.target.closest("[data-pt-extrait]");
    if (valeur) {
      const champ = champCondition(valeur);
      if (!champ) return;
      ecrireCondition(
        champ,
        insererDansCondition(champ.value, ...selection(champ), valeur.dataset.ptExtrait, true)
      );
      return;
    }

    const inserer = e.target.closest("[data-pt-inserer]");
    if (inserer) {
      const champ = champCondition(inserer);
      if (!champ) return;
      ecrireCondition(
        champ,
        insererDansCondition(champ.value, ...selection(champ), inserer.dataset.ptInserer, false)
      );
      return;
    }

    const remplacer = e.target.closest("[data-pt-remplacer]");
    if (remplacer) {
      const champ = champCondition(remplacer);
      if (!champ) return;
      const texte = remplacer.dataset.ptRemplacer;
      ecrireCondition(champ, { texte, curseur: texte.length });
    }
  });

  document.addEventListener("change", (e) => {
    // Reprise d'une date déjà demandée par une feuille : une ligne préremplie.
    const choix = e.target.closest("[data-pt-date-connue]");
    if (!choix || !choix.value) return;
    const fiche = choix.closest("[data-pt-fiche]");
    const option = choix.selectedOptions[0];
    const deja = Array.from(
      fiche.querySelectorAll('[data-pt-lignes="inputs"] input[name$="-id"]')
    ).some((el) => el.value.trim() === choix.value);
    if (!deja) {
      const ligne = ajouterLigne(fiche, "inputs");
      const poser = (suffixe, valeur) => {
        const el = ligne.querySelector(`[name$="-${suffixe}"]`);
        if (el) el.value = valeur || "";
      };
      poser("id", choix.value);
      poser("label", option.dataset.label);
      poser("label_court", option.dataset.labelCourt);
      poser("placeholder", option.dataset.placeholder);
      poser("min", option.dataset.min);
      poser("max", option.dataset.max);
    }
    choix.value = "";
  });

  document.addEventListener("input", (e) => {
    // Identifiant proposé d'après le nom, tant qu'on ne l'a pas saisi à la
    // main (nouvelle règle uniquement : renommer un id existant est un choix).
    const libelle = e.target.closest("[data-pt-libelle]");
    if (libelle) {
      const form = libelle.closest("form");
      const id = form.querySelector("[data-pt-id]");
      const origine = form.querySelector('[name="id_origine"]');
      if (id && origine && !origine.value && id.dataset.ptSaisi !== "1") {
        id.value = libelle.value.trim() ? idDepuisLibelle(libelle.value) : "";
      }
      return;
    }
    const id = e.target.closest("[data-pt-id]");
    if (id) {
      id.dataset.ptSaisi = id.value.trim() ? "1" : "0";
      return;
    }

    // Recherche dans l'aide : un paramètre reste affiché si son nom ou son
    // libellé correspond (toutes ses valeurs), ou si une de ses valeurs
    // correspond (celles-là seulement).
    const recherche = e.target.closest("[data-pt-recherche]");
    if (!recherche) return;
    const aide = recherche.closest(".pt-aide");
    const mots = recherche.value.toLowerCase().split(/\s+/).filter(Boolean);
    const correspond = (texte) => mots.every((m) => (texte || "").toLowerCase().includes(m));
    let visibles = 0;
    aide.querySelectorAll("[data-pt-groupe]").forEach((groupe) => {
      let dansGroupe = 0;
      groupe.querySelectorAll("[data-pt-variable]").forEach((variable) => {
        const entier = !mots.length || correspond(variable.dataset.ptTexte);
        let garde = entier;
        variable.querySelectorAll("[data-pt-extrait]").forEach((valeur) => {
          const ok = entier || correspond(valeur.dataset.ptTexte);
          valeur.hidden = !ok;
          if (ok) garde = true;
        });
        variable.hidden = !garde;
        if (garde) dansGroupe += 1;
      });
      groupe.hidden = dansGroupe === 0;
      if (mots.length && dansGroupe) groupe.open = true;
      visibles += dansGroupe;
    });
    const aucun = aide.querySelector("[data-pt-aucun]");
    if (aucun) aucun.hidden = visibles !== 0;
  });

  // ─── Ordre des règles (glisser-déposer) ─────────────────────────────────

  function brancherTri() {
    if (typeof Sortable === "undefined") return;
    document.querySelectorAll("[data-pt-tri]").forEach((corps) => {
      if (corps.dataset.ptTriBranche === "1") return;
      corps.dataset.ptTriBranche = "1";
      // eslint-disable-next-line no-undef
      new Sortable(corps, {
        handle: ".pt-poignee",
        draggable: "tr",
        animation: 140,
        ghostClass: "pt-table__fantome",
        onEnd: (evt) => {
          if (evt.oldIndex === evt.newIndex) return;
          const ordre = Array.from(corps.querySelectorAll("tr[data-pt-id]")).map(
            (tr) => tr.dataset.ptId
          );
          // La réponse recharge la page (HX-Refresh) : l'ordre affiché est
          // alors l'ordre d'application réel.
          window.htmx.ajax("POST", corps.dataset.ptOrdreUrl, {
            values: { order: ordre.join(",") },
            swap: "none",
          });
        },
      });
    });
  }

  brancherTri();
  document.addEventListener("htmx:afterSwap", brancherTri);
})();

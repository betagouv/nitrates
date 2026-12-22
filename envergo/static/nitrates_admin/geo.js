// Donnees geographiques de l'admin (#721) : carte Leaflet a gauche, tableau a
// droite, synchronises (clic sur une ligne = zoom sur l'entite, clic sur la
// carte = ligne surlignee).
//
// Onglets :
//  - communes     : zonages resolus par code INSEE (CSV du code). Contours des
//                   communes depuis le WFS IGN ADMIN EXPRESS, valeur de chaque
//                   commune calculee par le serveur avec le resolveur du
//                   simulateur ;
//  - cartes       : zones d'une carte SIG (geodata), simplifiees au zoom ;
//  - departements : contours et ouverture du simulateur.

(function () {
  "use strict";

  const script = document.currentScript;
  const onglet = (script && script.dataset.onglet) || "communes";
  const config = JSON.parse(document.getElementById("geo-config").textContent);
  const etat = document.querySelector("[data-geo-etat]");
  const resultat = document.querySelector("[data-geo-resultat]");

  // Contours des communes : ADMIN EXPRESS COG CARTO (2 a 3,5 Mo par
  // departement) pour une region ; la version petite echelle (PE, ~400 Ko,
  // traces simplifies) pour « Tout le zonage », qui peut couvrir 46
  // departements.
  function urlWfs(dep, leger) {
    return (
      "https://data.geopf.fr/wfs/ows?SERVICE=WFS&VERSION=2.0.0&REQUEST=GetFeature" +
      "&TYPENAMES=ADMINEXPRESS-COG-CARTO" + (leger ? "-PE" : "") + ".LATEST:commune" +
      "&OUTPUTFORMAT=application/json" +
      "&SRSNAME=EPSG:4326&PROPERTYNAME=code_insee,nom_officiel,geometrie&COUNT=5000" +
      "&CQL_FILTER=code_insee_du_departement=" + encodeURIComponent("'" + dep + "'")
    );
  }

  const COULEURS_FIXES = {
    True: "#000091",
    False: "#c5cbe0",
    aucune: "#ffffff",
    "non résolu": "#ce0500",
  };
  const PALETTE = ["#e4794a", "#58b77a", "#6a6af4", "#c3992a", "#a94645", "#417dc4", "#8a5fbf", "#2f8f8f"];

  // ─── Carte ────────────────────────────────────────────────────────────────

  const carte = L.map("geo-carte", { preferCanvas: true }).setView([46.6, 2.4], 6);
  L.tileLayer(
    "https://data.geopf.fr/wmts?REQUEST=GetTile&SERVICE=WMTS&VERSION=1.0.0" +
      "&STYLE=normal&TILEMATRIXSET=PM&FORMAT=image/png" +
      "&LAYER=GEOGRAPHICALGRIDSYSTEMS.PLANIGNV2" +
      "&TILEMATRIX={z}&TILEROW={y}&TILECOL={x}",
    { maxZoom: 19, tileSize: 256, attribution: "© IGN" },
  ).addTo(carte);
  // Attribution sans le drapeau que Leaflet 1.9 ajoute par defaut.
  carte.attributionControl.setPrefix('<a href="https://leafletjs.com">Leaflet</a>');
  window.nitratesGeoCarte = carte;

  let couche = null;
  const parCle = new Map(); // cle -> calque Leaflet
  let surlignee = null;

  function remplacerCouche(nouvelle) {
    if (couche) carte.removeLayer(couche);
    couche = nouvelle;
    if (couche) couche.addTo(carte);
  }

  function surligner(cle, zoomer) {
    const calque = parCle.get(String(cle));
    if (surlignee && surlignee.setStyle && surlignee._styleInitial) {
      surlignee.setStyle(surlignee._styleInitial);
    }
    document.querySelectorAll(".geo__ligne--active").forEach((l) => l.classList.remove("geo__ligne--active"));
    const ligne = document.querySelector('[data-geo-cle="' + CSS.escape(String(cle)) + '"]');
    if (ligne) {
      ligne.classList.add("geo__ligne--active");
      if (!zoomer) ligne.scrollIntoView({ block: "nearest" });
    }
    if (!calque) return;
    surlignee = calque;
    if (calque.setStyle) {
      calque._styleInitial = calque._styleInitial || { ...calque.options };
      calque.setStyle({ weight: 3, color: "#ff2a00" });
      if (calque.bringToFront) calque.bringToFront();
    }
    if (zoomer && calque.getBounds) carte.fitBounds(calque.getBounds(), { maxZoom: 12, padding: [20, 20] });
    if (calque.openTooltip) calque.openTooltip();
  }

  function dire(message) {
    etat.textContent = message || "";
  }

  function csrf() {
    const input = document.querySelector("[name=csrfmiddlewaretoken]");
    if (input) return input.value;
    const m = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return m ? decodeURIComponent(m[1]) : "";
  }

  function echapper(t) {
    return String(t == null ? "" : t)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function majUrl(params) {
    const u = new URL(window.location.href);
    Object.entries(params).forEach(([k, v]) => (v ? u.searchParams.set(k, v) : u.searchParams.delete(k)));
    window.history.replaceState(null, "", u.toString());
  }

  // Liste filtrable : <input> + lignes [data-geo-texte].
  function brancherFiltre(racine) {
    const champ = racine.querySelector("[data-geo-filtre]");
    if (!champ) return;
    champ.addEventListener("input", () => {
      const q = champ.value.trim().toLowerCase();
      racine.querySelectorAll("[data-geo-texte]").forEach((l) => {
        l.hidden = q && !l.getAttribute("data-geo-texte").includes(q);
      });
    });
  }

  function brancherLignes(racine) {
    racine.querySelectorAll("[data-geo-cle]").forEach((l) => {
      l.addEventListener("click", () => surligner(l.getAttribute("data-geo-cle"), true));
      l.addEventListener("keydown", (e) => {
        if (e.key === "Enter") surligner(l.getAttribute("data-geo-cle"), true);
      });
    });
  }

  // ─── Zones par commune ────────────────────────────────────────────────────

  const cacheDepartements = new Map();

  function departementsDe(zone, ref) {
    if (zone === "tout") return ref ? ref.departements : [];
    if (zone.startsWith("d")) return [zone.slice(1)];
    const region = config.regions.find((r) => "r" + r.code === zone);
    return region ? region.departements.map((d) => d.code) : [];
  }

  // Le WFS IGN limite le debit (HTTP 429) : 4 requetes a la fois au plus,
  // et on retente un 429 ou un 5xx apres une pause croissante.
  const WFS_SIMULTANES = 4;
  const WFS_ESSAIS = 5;
  let wfsEnCours = 0;
  const wfsFile = [];

  function wfsSuivant() {
    while (wfsEnCours < WFS_SIMULTANES && wfsFile.length) {
      const tache = wfsFile.shift();
      wfsEnCours += 1;
      tache().finally(() => {
        wfsEnCours -= 1;
        wfsSuivant();
      });
    }
  }

  function wfsFetch(url) {
    return new Promise((resolve, reject) => {
      wfsFile.push(() => {
        const essayer = (n) =>
          fetch(url).then((r) => {
            if ((r.status === 429 || r.status >= 500) && n < WFS_ESSAIS) {
              return new Promise((ok) => setTimeout(ok, 1500 * n)).then(() => essayer(n + 1));
            }
            if (!r.ok) throw new Error("IGN " + r.status);
            return r.json();
          });
        return essayer(1).then(resolve, reject);
      });
      wfsSuivant();
    });
  }

  function chargerContours(dep, leger) {
    const cle = (leger ? "pe:" : "") + dep;
    if (!cacheDepartements.has(cle)) {
      const p = wfsFetch(urlWfs(dep, leger))
        .then((d) => d.features || [])
        .catch((e) => {
          cacheDepartements.delete(cle);
          throw e;
        });
      cacheDepartements.set(cle, p);
    }
    return cacheDepartements.get(cle);
  }

  function couleurValeur(valeur, ordre) {
    if (valeur in COULEURS_FIXES) return COULEURS_FIXES[valeur];
    return PALETTE[ordre.indexOf(valeur) % PALETTE.length];
  }

  function afficherCommunes(reference, zone) {
    const ref = config.references.find((r) => r.reference === reference);
    const deps = departementsDe(zone, ref);
    if (!ref || !deps.length) {
      if (ref) dire("Aucune commune dans ce zonage.");
      return;
    }
    const leger = zone === "tout";
    majUrl({ onglet: "communes", reference: reference, region: zone });
    resultat.innerHTML = "";
    let charges = 0;
    const annoncer = () =>
      dire(
        "Chargement des contours (IGN" + (leger ? ", tracés simplifiés" : "") + ") : " +
          charges + " / " + deps.length + " département" + (deps.length > 1 ? "s" : "") + "…",
      );
    annoncer();
    const manquants = [];
    Promise.all(
      deps.map((d) =>
        chargerContours(d, leger)
          .catch(() => {
            manquants.push(d);
            return [];
          })
          .then((f) => {
            charges += 1;
            annoncer();
            return f;
          }),
      ),
    )
      .then((listes) => {
        const features = listes.flat();
        if (!features.length) throw new Error("contours IGN indisponibles, réessayer dans un instant");
        const codes = features.map((f) => f.properties.code_insee);
        dire("Calcul des valeurs (" + codes.length + " communes)…");
        const corps = new URLSearchParams({
          reference: reference,
          codes: codes.join(","),
          departements: deps.join(","),
        });
        return fetch("/admin/nitrates/geo/communes/", {
          method: "POST",
          headers: { "X-CSRFToken": csrf(), "Content-Type": "application/x-www-form-urlencoded" },
          body: corps.toString(),
          credentials: "same-origin",
        })
          .then((r) => {
            if (!r.ok) throw new Error("serveur " + r.status);
            return r.json();
          })
          .then((data) => {
            dessinerCommunes(ref, features, data);
            if (manquants.length) {
              dire(
                features.length + " communes. Contours IGN non chargés pour " +
                  manquants.sort().join(", ") + " : relancer « Afficher » pour les compléter.",
              );
            }
          });
      })
      .catch((e) => dire("Échec : " + (e.message || e)));
  }

  function dessinerCommunes(ref, features, data) {
    const valeurs = data.valeurs || {};
    const ordre = ref.valeurs.slice();
    Object.values(valeurs).forEach((v) => {
      if (!ordre.includes(v) && !(v in COULEURS_FIXES)) ordre.push(v);
    });
    parCle.clear();
    const calque = L.geoJSON(
      { type: "FeatureCollection", features: features },
      {
        style: (f) => {
          const v = valeurs[f.properties.code_insee] || "aucune";
          return {
            color: "#555",
            weight: 0.6,
            fillColor: couleurValeur(v, ordre),
            fillOpacity: v === "aucune" ? 0.05 : 0.6,
          };
        },
        onEachFeature: (f, l) => {
          const code = f.properties.code_insee;
          parCle.set(code, l);
          l.bindTooltip(
            "<strong>" + echapper(f.properties.nom_officiel) + "</strong> (" + echapper(code) + ")<br>" +
              echapper(ref.reference) + " = <strong>" + echapper(valeurs[code] || "aucune") + "</strong>",
            { sticky: true },
          );
          l.on("click", () => surligner(code, false));
        },
      },
    );
    remplacerCouche(calque);
    if (calque.getBounds().isValid()) carte.fitBounds(calque.getBounds(), { padding: [10, 10] });

    // Tableau : legende (comptes par valeur) + liste des communes.
    const comptes = {};
    features.forEach((f) => {
      const v = valeurs[f.properties.code_insee] || "aucune";
      comptes[v] = (comptes[v] || 0) + 1;
    });
    const tri = features
      .map((f) => {
        const code = f.properties.code_insee;
        const dep = code.startsWith("97") ? code.slice(0, 3) : code.slice(0, 2);
        return { code: code, dep: dep, nom: f.properties.nom_officiel, v: valeurs[code] || "aucune" };
      })
      .sort((a, b) => a.v.localeCompare(b.v) || a.nom.localeCompare(b.nom));
    let html = '<table class="geo__table geo__legende"><thead><tr><th scope="col">Valeur</th><th scope="col">Communes</th></tr></thead><tbody>';
    Object.keys(comptes)
      .sort()
      .forEach((v) => {
        html +=
          '<tr><td><span class="geo__pastille" style="background:' + couleurValeur(v, ordre) + '"></span><code>' +
          echapper(v) + "</code></td><td>" + comptes[v] + "</td></tr>";
      });
    html += "</tbody></table>";
    if ((data.source_hors_carte || []).length) {
      html +=
        '<div class="geo__alerte">⚠️ ' + data.source_hors_carte.length +
        " code" + (data.source_hors_carte.length > 1 ? "s" : "") +
        " INSEE du CSV source introuvable" + (data.source_hors_carte.length > 1 ? "s" : "") +
        " sur la carte des communes (commune fusionnée ou code erroné) : <code>" +
        data.source_hors_carte.map(echapper).join(", ") + "</code></div>";
    }
    html +=
      '<input type="search" class="geo__filtre" data-geo-filtre placeholder="Filtrer : nom, code INSEE, valeur ou dep:64">' +
      '<table class="geo__table"><thead><tr><th scope="col">Dép.</th><th scope="col">Code</th><th scope="col">Commune</th><th scope="col">Valeur</th></tr></thead><tbody>';
    tri.forEach((c) => {
      html +=
        '<tr tabindex="0" data-geo-cle="' + echapper(c.code) + '" data-geo-texte="' +
        echapper(("dep:" + c.dep + " " + c.code + " " + c.nom + " " + c.v).toLowerCase()) + '"><td>' + echapper(c.dep) +
        "</td><td><code>" + echapper(c.code) +
        "</code></td><td>" + echapper(c.nom) + '</td><td><span class="geo__pastille" style="background:' +
        couleurValeur(c.v, ordre) + '"></span>' + echapper(c.v) + "</td></tr>";
    });
    html += "</tbody></table>";
    resultat.innerHTML = html;
    brancherFiltre(resultat);
    brancherLignes(resultat);
    dire(features.length + " communes.");
  }

  function initCommunes() {
    const form = document.querySelector("[data-geo-communes-form]");
    const description = document.querySelector("[data-geo-description]");
    const selRef = form.elements.reference;
    const selZone = form.elements.zone;
    function decrire() {
      const ref = config.references.find((r) => r.reference === selRef.value);
      description.textContent = ref ? ref.description + " Valeurs : " + ref.valeurs.join(", ") + "." : "";
    }
    const optTout = selZone.querySelector("[data-geo-tout]");
    function libelleTout() {
      const ref = config.references.find((r) => r.reference === selRef.value);
      const n = ref ? ref.departements.length : 0;
      optTout.textContent = "Tout le zonage (" + n + " département" + (n > 1 ? "s" : "") + ")";
    }
    selRef.addEventListener("change", () => {
      const ref = config.references.find((r) => r.reference === selRef.value);
      if (ref && ref.zone_defaut) selZone.value = ref.zone_defaut;
      libelleTout();
      decrire();
    });
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      afficherCommunes(selRef.value, selZone.value);
    });
    if (config.reference_initiale) selRef.value = config.reference_initiale;
    const ref = config.references.find((r) => r.reference === selRef.value);
    selZone.value = config.zone_initiale || (ref && ref.zone_defaut) || selZone.value;
    libelleTout();
    decrire();
    afficherCommunes(selRef.value, selZone.value);
  }

  // ─── Departements ────────────────────────────────────────────────────────

  function initDepartements() {
    dire("Chargement des départements…");
    fetch("/admin/nitrates/geo/departements/", { credentials: "same-origin" })
      .then((r) => r.json())
      .then((data) => {
        parCle.clear();
        const calque = L.geoJSON(data, {
          style: (f) => ({
            color: "#333",
            weight: 0.8,
            fillColor: f.properties.ouvert ? "#18753c" : "#c5cbe0",
            fillOpacity: 0.45,
          }),
          onEachFeature: (f, l) => {
            parCle.set(f.properties.code, l);
            l.bindTooltip(
              "<strong>" + echapper(f.properties.code + " " + f.properties.nom) + "</strong><br>" +
                echapper(f.properties.region) + "<br>simulateur " + (f.properties.ouvert ? "ouvert" : "fermé"),
              { sticky: true },
            );
            l.on("click", () => surligner(f.properties.code, false));
          },
        });
        remplacerCouche(calque);
        const tri = data.features.map((f) => f.properties).sort((a, b) => a.code.localeCompare(b.code));
        const ouverts = tri.filter((d) => d.ouvert).length;
        let html =
          '<p class="geo__aide"><span class="geo__pastille" style="background:#18753c"></span>ouvert (' + ouverts +
          ') <span class="geo__pastille" style="background:#c5cbe0"></span>fermé (' + (tri.length - ouverts) +
          '). L\'ouverture se pilote sur la page <a href="/admin/nitrates/ouverture/">Ouverture géographique</a>.</p>' +
          '<input type="search" class="geo__filtre" data-geo-filtre placeholder="Filtrer : code, nom, région">' +
          '<table class="geo__table"><thead><tr><th scope="col">Code</th><th scope="col">Département</th><th scope="col">Région</th><th scope="col">Simulateur</th></tr></thead><tbody>';
        tri.forEach((d) => {
          html +=
            '<tr tabindex="0" data-geo-cle="' + echapper(d.code) + '" data-geo-texte="' +
            echapper((d.code + " " + d.nom + " " + d.region).toLowerCase()) + '"><td><code>' + echapper(d.code) +
            "</code></td><td>" + echapper(d.nom) + "</td><td>" + echapper(d.region) + "</td><td>" +
            (d.ouvert ? "✅ ouvert" : "fermé") + "</td></tr>";
        });
        html += "</tbody></table>";
        resultat.innerHTML = html;
        brancherFiltre(resultat);
        brancherLignes(resultat);
        dire(tri.length + " départements.");
      })
      .catch((e) => dire("Échec : " + (e.message || e)));
  }

  // ─── Cartes SIG ───────────────────────────────────────────────────────────

  let carteCourante = null;
  let minuterieZones = null;

  function km2(m2) {
    return m2 ? (m2 / 1e6).toLocaleString("fr-FR", { maximumFractionDigits: 1 }) : "—";
  }

  // Une zone peut porter sa couleur dans ses attributs (cle "couleur", en
  // hexadecimal, et "opacite" entre 0 et 1), par exemple une carte de
  // differences entre deux millesimes. Sinon : style par defaut.
  const RE_COULEUR = /^#[0-9a-fA-F]{6}$/;

  function couleurZone(attrs) {
    return RE_COULEUR.test(attrs.couleur || "") ? attrs.couleur : null;
  }

  function styleZone(attrs) {
    const c = couleurZone(attrs);
    if (!c) return { color: "#000091", weight: 1, fillColor: "#6a6af4", fillOpacity: 0.3 };
    return { color: "#3a3a3a", weight: 1, fillColor: c, fillOpacity: opaciteZone(attrs) };
  }

  function opaciteZone(attrs) {
    const o = attrs.opacite;
    return typeof o === "number" && o >= 0 && o <= 1 ? o : 0.7;
  }

  // Legende des couleurs portees par les zones (cle "legende" a cote de "couleur").
  function legendeZones(zones) {
    const vues = new Map();
    zones.forEach((z) => {
      const a = z.attributs || {};
      const c = couleurZone(a);
      if (c && !vues.has(c)) vues.set(c, { legende: a.legende || c, opacite: opaciteZone(a) });
    });
    if (!vues.size) return "";
    // Pastille au rendu de la carte : couleur a l'opacite de la zone.
    return (
      '<p class="geo__aide">' +
      [...vues]
        .map(
          ([c, v]) =>
            '<span class="geo__pastille" style="background:' + c + ";opacity:" + v.opacite + '"></span>' +
            echapper(v.legende),
        )
        .join(" ") +
      "</p>"
    );
  }

  function chargerZonesVisibles() {
    if (!carteCourante) return;
    const b = carte.getBounds();
    const bbox = [b.getWest(), b.getSouth(), b.getEast(), b.getNorth()].map((v) => v.toFixed(5)).join(",");
    const id = carteCourante;
    dire("Chargement des zones visibles…");
    fetch("/admin/nitrates/geo/carte/" + id + "/geojson/?bbox=" + bbox + "&zoom=" + carte.getZoom(), {
      credentials: "same-origin",
    })
      .then((r) => r.json())
      .then((data) => {
        if (id !== carteCourante) return;
        parCle.clear();
        const calque = L.geoJSON(data, {
          style: (f) => styleZone(f.properties.attributs || {}),
          onEachFeature: (f, l) => {
            parCle.set(String(f.properties.id), l);
            const attrs = Object.entries(f.properties.attributs || {})
              .slice(0, 6)
              .map(([k, v]) => echapper(k) + " : " + echapper(v))
              .join("<br>");
            l.bindTooltip("<strong>zone #" + f.properties.id + "</strong><br>" + attrs, { sticky: true });
            l.on("click", () => surligner(f.properties.id, false));
          },
        });
        remplacerCouche(calque);
        dire(
          data.features.length + " zones affichées" +
            (data.tronque ? " (limite atteinte : zoomez pour voir le détail)" : "") + ".",
        );
      })
      .catch((e) => dire("Échec : " + (e.message || e)));
  }

  function choisirCarte(id) {
    carteCourante = String(id);
    majUrl({ onglet: "cartes", carte: carteCourante });
    document.querySelectorAll("[data-geo-carte]").forEach((l) => {
      l.classList.toggle("geo__ligne--active", l.getAttribute("data-geo-carte") === carteCourante);
    });
    dire("Chargement de la carte…");
    fetch("/admin/nitrates/geo/carte/" + carteCourante + "/zones/", { credentials: "same-origin" })
      .then((r) => r.json())
      .then((data) => {
        const cles = [];
        data.zones.slice(0, 200).forEach((z) =>
          Object.keys(z.attributs || {}).forEach((k) => {
            if (!cles.includes(k)) cles.push(k);
          }),
        );
        const colonnes = cles.slice(0, 6);
        let html =
          "<h2>" + echapper(data.carte.nom) + "</h2><p class=\"geo__aide\">" + data.total + " zones" +
          (data.tronque ? " (tableau limité aux " + data.zones.length + " premières)" : "") +
          (data.carte.actif ? "" : " · carte inactive") + ".</p>" +
          legendeZones(data.zones) +
          '<input type="search" class="geo__filtre" data-geo-filtre placeholder="Filtrer les zones">' +
          '<table class="geo__table"><thead><tr><th scope="col">Zone</th><th scope="col">km²</th><th scope="col">Points</th>' +
          colonnes.map((c) => '<th scope="col">' + echapper(c) + "</th>").join("") +
          "</tr></thead><tbody>";
        data.zones.forEach((z) => {
          const vals = colonnes.map((c) => (z.attributs || {})[c]);
          html +=
            '<tr tabindex="0" data-geo-cle="' + z.id + '" data-geo-emprise="' + z.emprise.join(",") +
            '" data-geo-texte="' + echapper((z.id + " " + vals.join(" ")).toLowerCase()) + '"><td>#' + z.id +
            "</td><td>" + km2(z.surface) + "</td><td>" + (z.points || "—") + "</td>" +
            vals.map((v) => "<td>" + echapper(v == null ? "" : v) + "</td>").join("") + "</tr>";
        });
        html += "</tbody></table>";
        resultat.innerHTML = html;
        brancherFiltre(resultat);
        // Zoom par l'emprise de la zone : elle n'est pas forcement chargee
        // (hors de la vue courante).
        resultat.querySelectorAll("[data-geo-emprise]").forEach((l) => {
          l.addEventListener("click", () => {
            const [x1, y1, x2, y2] = l.getAttribute("data-geo-emprise").split(",").map(Number);
            const cle = l.getAttribute("data-geo-cle");
            carte.once("moveend", () => setTimeout(() => surligner(cle, false), 600));
            carte.fitBounds([[y1, x1], [y2, x2]], { maxZoom: 14, padding: [20, 20] });
          });
        });
        if (data.emprise) {
          const [x1, y1, x2, y2] = data.emprise;
          carte.fitBounds([[y1, x1], [y2, x2]], { padding: [10, 10] });
        }
        chargerZonesVisibles();
      })
      .catch((e) => dire("Échec : " + (e.message || e)));
  }

  function initCartes() {
    document.querySelectorAll("[data-geo-carte]").forEach((l) => {
      const choisir = (e) => {
        if (e.target.closest("a[target], a[download]")) return;
        e.preventDefault();
        choisirCarte(l.getAttribute("data-geo-carte"));
      };
      l.addEventListener("click", choisir);
      l.addEventListener("keydown", (e) => e.key === "Enter" && choisir(e));
    });
    carte.on("moveend", () => {
      clearTimeout(minuterieZones);
      minuterieZones = setTimeout(chargerZonesVisibles, 400);
    });
    if (config.carte_initiale) choisirCarte(config.carte_initiale);
    else dire("Choisissez une carte dans la liste.");
  }

  if (onglet === "cartes") initCartes();
  else if (onglet === "departements") initDepartements();
  else initCommunes();
})();

// Tests Node du filtre du tiroir des conditions (#729) : le tiroir ouvert
// depuis le lien d'une période ne montre que ce qui s'applique à elle.
// Lancer : node --test envergo/static/nitrates/drawer_conditions.test.js

const test = require("node:test");
const assert = require("node:assert");

const { filtrerPourPeriode } = require("./drawer_conditions.js");

// DOM minimal : juste ce que le filtre lit et écrit.
function element(attrs) {
  return {
    attrs: attrs || {},
    hidden: false,
    parentNode: null,
    getAttribute(nom) {
      return nom in this.attrs ? this.attrs[nom] : null;
    },
    hasAttribute(nom) {
      return nom in this.attrs;
    },
  };
}

function tiroir({ general = true, sansPeriode = false } = {}) {
  const contenu = element();
  contenu.enfants = [];
  contenu.firstChild = null;
  const poser = (el, enTete) => {
    contenu.enfants = contenu.enfants.filter((e) => e !== el);
    if (enTete) contenu.enfants.unshift(el);
    else contenu.enfants.push(el);
    el.parentNode = contenu;
    contenu.firstChild = contenu.enfants[0];
  };
  contenu.appendChild = (el) => poser(el, false);
  contenu.insertBefore = (el) => poser(el, true);

  const groupeGeneral = general ? element({ "data-drawer-groupe": "general" }) : null;
  const ete = element({ "data-drawer-groupe": "periode", "data-drawer-pc": "pc_ete" });
  const hiver = element({
    "data-drawer-groupe": "periode",
    "data-drawer-pc": "pc_hiver",
    ...(sansPeriode ? { "data-drawer-sans-periode": "" } : {}),
  });
  if (groupeGeneral) poser(groupeGeneral, false);
  poser(ete, false);
  poser(hiver, false);
  const badges = ["asc-1", "asc-2", "asc-1", "asc-2"].map((cle) =>
    element({ "data-drawer-periode-badge": cle })
  );
  return {
    contenu,
    groupeGeneral,
    ete,
    hiver,
    badges,
    querySelector(selecteur) {
      if (selecteur === ".drawer-conditions__contenu") return contenu;
      if (selecteur === '[data-drawer-groupe="general"]') return groupeGeneral;
      return null;
    },
    querySelectorAll(selecteur) {
      if (selecteur === '[data-drawer-groupe="periode"]') return [ete, hiver];
      if (selecteur === "[data-drawer-periode-badge]") return badges;
      return [];
    },
  };
}

const lienPeriode = (cle, codes) =>
  element({ "data-drawer-periode": cle, "data-drawer-codes": codes });

test("lien d'une période : sa prescription, son badge, les conditions communes ensuite", () => {
  const t = tiroir();
  filtrerPourPeriode(t, lienPeriode("asc-1", "pc_ete"));
  assert.strictEqual(t.ete.hidden, false);
  assert.strictEqual(t.hiver.hidden, true);
  assert.deepEqual(
    t.badges.map((b) => b.hidden),
    [false, true, false, true]
  );
  assert.strictEqual(t.contenu.enfants[t.contenu.enfants.length - 1], t.groupeGeneral);
});

test("lien commun : tout est montré, conditions communes en tête", () => {
  const t = tiroir();
  filtrerPourPeriode(t, lienPeriode("asc-2", "pc_hiver"));
  filtrerPourPeriode(t, element());
  assert.strictEqual(t.ete.hidden, false);
  assert.strictEqual(t.hiver.hidden, false);
  assert.ok(t.badges.every((b) => !b.hidden));
  assert.strictEqual(t.contenu.enfants[0], t.groupeGeneral);
});

test("sans conditions communes, rien à déplacer", () => {
  const t = tiroir({ general: false });
  filtrerPourPeriode(t, lienPeriode("asc-2", "pc_hiver"));
  assert.strictEqual(t.ete.hidden, true);
  assert.strictEqual(t.hiver.hidden, false);
  assert.deepEqual(t.contenu.enfants, [t.ete, t.hiver]);
});

test("prescription dont la période ne s'applique pas aux dates saisies : jamais montrée", () => {
  const t = tiroir({ sansPeriode: true });
  filtrerPourPeriode(t, element());
  assert.strictEqual(t.hiver.hidden, true);
  assert.strictEqual(t.ete.hidden, false);
});

// ─── #755 : précision posée sur une période d'interdiction ─────────────────

test("lien d'une interdiction : sa précision seule, sans les conditions communes", () => {
  const t = tiroir();
  const lien = element({
    "data-drawer-periode": "asc-1",
    "data-drawer-codes": "pc_ete",
    "data-drawer-sans-general": "",
  });
  filtrerPourPeriode(t, lien);
  assert.strictEqual(t.groupeGeneral.hidden, true);
  assert.strictEqual(t.ete.hidden, false);
  assert.strictEqual(t.hiver.hidden, true);
});

test("après le lien d'une interdiction, les autres liens retrouvent les conditions communes", () => {
  const t = tiroir();
  filtrerPourPeriode(
    t,
    element({ "data-drawer-periode": "asc-1", "data-drawer-codes": "pc_ete", "data-drawer-sans-general": "" })
  );
  filtrerPourPeriode(t, lienPeriode("asc-2", "pc_hiver"));
  assert.strictEqual(t.groupeGeneral.hidden, false);
  filtrerPourPeriode(t, element());
  assert.strictEqual(t.groupeGeneral.hidden, false);
});

test("lien commun : la précision d'une interdiction n'y figure pas", () => {
  const t = tiroir();
  t.hiver.attrs["data-drawer-interdiction"] = "";
  filtrerPourPeriode(t, element());
  assert.strictEqual(t.ete.hidden, false);
  assert.strictEqual(t.hiver.hidden, true);
  // son propre lien l'ouvre
  filtrerPourPeriode(
    t,
    element({ "data-drawer-periode": "asc-2", "data-drawer-codes": "pc_hiver", "data-drawer-sans-general": "" })
  );
  assert.strictEqual(t.hiver.hidden, false);
  assert.strictEqual(t.ete.hidden, true);
});

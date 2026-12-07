/**
 * Tests des fonctions pures de l'éditeur des post-traitements (#703) :
 *   node --test envergo/static/nitrates_admin/post_traitements.test.js
 */
const test = require("node:test");
const assert = require("node:assert");

const {
  idDepuisLibelle,
  insererDansCondition,
  lireFragment,
  ecrireFragment,
} = require("./post_traitements.js");

test("idDepuisLibelle : même règle que le serveur", () => {
  assert.strictEqual(
    idDepuisLibelle("Sol nu : phase liquide de digestat"),
    "pt_sol_nu_phase_liquide_de_digestat"
  );
  assert.strictEqual(idDepuisLibelle("Épandage d'été !"), "pt_epandage_d_ete");
  assert.strictEqual(idDepuisLibelle("   "), "pt_regle");
  assert.ok(idDepuisLibelle("a".repeat(80)).length <= 51);
});

test("insererDansCondition : première valeur dans un champ vide", () => {
  assert.deepStrictEqual(insererDansCondition("", 0, 0, "a == 'x'", true), {
    texte: "a == 'x'",
    curseur: 8,
  });
});

test("insererDansCondition : valeur ajoutée en fin, reliée par and", () => {
  const r = insererDansCondition("a == 'x'", 8, 8, "b == 'y'", true);
  assert.strictEqual(r.texte, "a == 'x' and b == 'y'");
  assert.strictEqual(r.curseur, r.texte.length);
});

test("insererDansCondition : pas de and après un opérateur ou une parenthèse", () => {
  assert.strictEqual(
    insererDansCondition("a == 'x' or ", 12, 12, "b == 'y'", true).texte,
    "a == 'x' or b == 'y'"
  );
  assert.strictEqual(
    insererDansCondition("a == 'x' and (", 14, 14, "b == 'y'", true).texte,
    "a == 'x' and (b == 'y'"
  );
  assert.strictEqual(insererDansCondition("not ", 4, 4, "en_zar == True", true).texte, "not en_zar == True");
});

test("insererDansCondition : valeur insérée devant une condition existante", () => {
  // Curseur au début : la suite est reliée par and, rien n'est collé.
  assert.strictEqual(
    insererDansCondition("b == 'y'", 0, 0, "a == 'x'", true).texte,
    "a == 'x' and b == 'y'"
  );
  // Au milieu, avant un opérateur déjà présent.
  assert.strictEqual(
    insererDansCondition("a == 'x'  or c == 'z'", 8, 8, "b == 'y'", true).texte,
    "a == 'x' and b == 'y' or c == 'z'"
  );
  assert.strictEqual(
    insererDansCondition("(a == 'x')", 9, 9, "b == 'y'", true).texte,
    "(a == 'x' and b == 'y')"
  );
});

test("insererDansCondition : opérateur inséré tel quel au curseur", () => {
  assert.deepStrictEqual(insererDansCondition("a == 'x'", 8, 8, " and ", false), {
    texte: "a == 'x' and ",
    curseur: 13,
  });
  // Une sélection est remplacée.
  assert.strictEqual(insererDansCondition("a or b", 2, 4, "and", false).texte, "a and b");
});

test("fragment d'URL : l'onglet cohabite avec le lien direct vers une règle", () => {
  assert.deepStrictEqual(lireFragment("#regle=r_x&edit=1"), { regle: "r_x", edit: "1" });
  assert.deepStrictEqual(lireFragment(""), {});
  assert.strictEqual(
    ecrireFragment({ regle: "r_x", onglet: "post-traitements" }),
    "#regle=r_x&onglet=post-traitements"
  );
  assert.strictEqual(ecrireFragment({}), "");
});

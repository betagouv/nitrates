/**
 * Tests des fonctions pures du filtre des listes de cibles (#756) :
 *   node --test envergo/static/nitrates_admin/select_filtrable.test.js
 */
const test = require("node:test");
const assert = require("node:assert");

const { normaliser, filtrer, libelleCompte } = require("./select_filtrable.js");

const OPTIONS = [
  { value: "", text: "— racine de l'arbre cible (défaut) —" },
  { value: "q_cie_avant_3112_fertilisant", text: "q_cie_avant_3112_fertilisant — Type de fertilisant ?" },
  { value: "r_cie_avant_3112_type_III", text: "r_cie_avant_3112_type_III — règle : Oui > Couvert > CIE avant le 31/12 > type_III" },
  { value: "r_cie_avant_3112_type_III_bis", text: "r_cie_avant_3112_type_III_bis — règle : Oui > Couvert > CIE > type_III bis" },
  { value: "r_mais_type_I", text: "r_mais_type_I — règle : Oui > Culture principale > Maïs > type_I" },
];

const ids = (res) => res.correspondances.map((o) => o.value);

test("normaliser : minuscules sans accents", () => {
  assert.strictEqual(normaliser("Maïs Irrigué"), "mais irrigue");
});

test("filtrer : requête vide = toutes les cibles, sans l'option neutre", () => {
  const res = filtrer(OPTIONS, "  ");
  assert.strictEqual(res.correspondances.length, 4);
  assert.strictEqual(res.exacte, null);
});

test("filtrer : un identifiant collé désigne l'option exacte", () => {
  const res = filtrer(OPTIONS, " r_cie_avant_3112_type_III ");
  assert.deepStrictEqual(ids(res), ["r_cie_avant_3112_type_III", "r_cie_avant_3112_type_III_bis"]);
  assert.strictEqual(res.exacte.value, "r_cie_avant_3112_type_III");
});

test("filtrer : tous les mots doivent se trouver, dans l'id ou le libellé", () => {
  assert.deepStrictEqual(ids(filtrer(OPTIONS, "cie type_iii")), [
    "r_cie_avant_3112_type_III",
    "r_cie_avant_3112_type_III_bis",
  ]);
  assert.deepStrictEqual(ids(filtrer(OPTIONS, "mais règle")), ["r_mais_type_I"]);
  assert.deepStrictEqual(ids(filtrer(OPTIONS, "fertilisant")), ["q_cie_avant_3112_fertilisant"]);
});

test("filtrer : sans accent et sans casse", () => {
  assert.deepStrictEqual(ids(filtrer(OPTIONS, "MAIS")), ["r_mais_type_I"]);
});

test("filtrer : aucune correspondance", () => {
  const res = filtrer(OPTIONS, "luzerne");
  assert.deepStrictEqual(res.correspondances, []);
  assert.strictEqual(res.exacte, null);
});

test("filtrer : l'option neutre ne remonte jamais", () => {
  assert.deepStrictEqual(ids(filtrer(OPTIONS, "racine")), []);
});

test("libelleCompte", () => {
  assert.strictEqual(libelleCompte(0, 480), "Aucune cible ne correspond.");
  assert.strictEqual(libelleCompte(1, 480), "1 cible sur 480");
  assert.strictEqual(libelleCompte(3, 480), "3 cibles sur 480");
  assert.strictEqual(libelleCompte(480, 480), "480 cibles");
});

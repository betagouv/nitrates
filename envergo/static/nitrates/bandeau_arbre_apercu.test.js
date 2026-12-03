const { test } = require("node:test");
const assert = require("node:assert");
const { urlSansArbre } = require("./bandeau_arbre_apercu.js");

test("retire draft_tree_id et garde les autres parametres", () => {
  assert.strictEqual(
    urlSansArbre("/simulateur/", "?lat=45.9&draft_tree_id=310&sous_fertilisant=x"),
    "/simulateur/?lat=45.9&sous_fertilisant=x"
  );
});

test("retire toutes les occurrences (passthrough en double)", () => {
  assert.strictEqual(
    urlSansArbre("/simulateur/", "?draft_tree_id=310&a=1&draft_tree_id=310"),
    "/simulateur/?a=1"
  );
});

test("sans autre parametre : chemin nu", () => {
  assert.strictEqual(urlSansArbre("/simulateur/", "?draft_tree_id=310"), "/simulateur/");
});

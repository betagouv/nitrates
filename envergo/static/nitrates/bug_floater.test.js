/**
 * Contexte d'un signalement de bug : les séquences que les règles OWASP CRS
 * lisent comme du shell (Rempart, règle 932130) sont cassées avant l'envoi.
 *
 * Lancés en Node :
 *   node --test envergo/static/nitrates/bug_floater.test.js
 */
const test = require("node:test");
const assert = require("node:assert");

const { neutraliserPourWaf } = require("./bug_floater.js");

// Ce que la règle 932130 cherche après la transformation cmdLine (espaces retirés).
function declencheraitShell(s) {
  const compact = s.replace(/\s+/g, "");
  return /[<>]\(|\$\(|\$\{/.test(compact);
}

test("pile d'erreur de Chrome", () => {
  const pile =
    "TypeError: x is undefined\n    at HTMLDocument.<anonymous> (https://nitrates.beta.gouv.fr/static/nitrates/simulator.js:1:99)";
  assert.ok(declencheraitShell(pile));
  const sortie = neutraliserPourWaf(pile);
  assert.ok(!declencheraitShell(sortie), sortie);
  assert.match(sortie, /HTMLDocument\.\(anonyme\) \(https:/);
});

test("eval et gabarits", () => {
  for (const s of ["eval at Function (<anonymous>)", "dose ${dose} kg", "x = $(echo)", "a -> (b)"]) {
    assert.ok(!declencheraitShell(neutraliserPourWaf(s)), s);
  }
});

test("structure du contexte conservée, valeurs non textuelles intactes", () => {
  const ctx = {
    url: "https://nitrates.beta.gouv.fr/?lat=48.1",
    console: ["at <anonymous> (x.js:1:2)", "ok"],
    network: ["GET /geojson/zv/ 200 872078"],
    nombre: 3,
    vide: null,
  };
  const sortie = neutraliserPourWaf(ctx);
  assert.deepStrictEqual(Object.keys(sortie), Object.keys(ctx));
  assert.strictEqual(sortie.url, ctx.url);
  assert.strictEqual(sortie.console[1], "ok");
  assert.strictEqual(sortie.nombre, 3);
  assert.strictEqual(sortie.vide, null);
  assert.ok(!declencheraitShell(sortie.console[0]));
});

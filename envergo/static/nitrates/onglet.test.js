/**
 * Tests de logique pure de onglet.js (#701).
 *
 * Lancés en Node : `node --test envergo/static/nitrates/*.test.js`.
 */
const test = require("node:test");
const assert = require("node:assert");

const { faviconSvg, titreDefile, echapper } = require("./onglet.js");

function svg(url) {
  assert.ok(url.startsWith("data:image/svg+xml,"));
  return decodeURIComponent(url.slice("data:image/svg+xml,".length));
}

test("faviconSvg : icone seule, sans pastille", () => {
  const s = svg(faviconSvg("🌳", ""));
  assert.match(s, /🌳/);
  assert.doesNotMatch(s, /<rect/);
});

test("faviconSvg : icone + pastille de region", () => {
  const s = svg(faviconSvg("📜", "AURA"));
  assert.match(s, /📜/);
  assert.match(s, /<rect/);
  assert.match(s, />AURA<\/text>/);
});

test("faviconSvg : pastille tronquee a 4 caracteres et echappee", () => {
  const s = svg(faviconSvg("🌳", "<b>XYZ"));
  assert.match(s, /&lt;b&gt;X</);
  assert.doesNotMatch(s, /<b>/);
});

test("titreDefile : rotation d'un caractere par pas, en boucle", () => {
  const t = "Blé · Lisier";
  assert.strictEqual(titreDefile(t, 0), t + "   •   ");
  assert.strictEqual(titreDefile(t, 1), "lé · Lisier   •   B");
  const n = Array.from(t + "   •   ").length;
  assert.strictEqual(titreDefile(t, n), titreDefile(t, 0));
});

test("titreDefile : ne coupe jamais un emoji", () => {
  const t = "🌳 PAR";
  for (let pas = 0; pas < 12; pas++) {
    assert.doesNotMatch(titreDefile(t, pas), /[\uD800-\uDBFF](?![\uDC00-\uDFFF])/);
  }
});

test("echapper : guillemets et chevrons", () => {
  assert.strictEqual(echapper('"<&>'), "&quot;&lt;&amp;&gt;");
});

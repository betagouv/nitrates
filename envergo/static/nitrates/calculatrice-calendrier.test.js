/**
 * Tests de logique pure du calendrier dynamique (calculatrice-calendrier.js).
 *
 * Lancés en Node (cf. feedback_static_js_cache_dev : on valide la logique
 * calendrier en Node, le JS statique servi en dev pouvant être périmé) :
 *   node --test envergo/static/nitrates/calculatrice-calendrier.test.js
 *
 * Le module source détecte l'environnement Node et n'exporte alors que ses
 * fonctions pures (sans toucher au DOM).
 */
const test = require("node:test");
const assert = require("node:assert");

const cal = require("./calculatrice-calendrier.js");
const { parseBorne, evalComparaison, evalCondition, computeRegimePerDay, TOTAL_JOURS } = cal;
const { messageBornePicker, messageHorsBornes } = cal;

// "JJ/MM" -> index agricole, pour des assertions lisibles.
const J = (s) => cal.jjmmToJourAgricole(s);

test("parseBorne : date fixe et event nu", () => {
  assert.strictEqual(parseBorne("01/07", {}).jour, 0);
  assert.strictEqual(parseBorne("30/06", {}).jour, TOTAL_JOURS - 1);
  // event nu = la date saisie
  assert.strictEqual(
    parseBorne("date_semis_couvert", { date_semis_couvert: "15/08" }).jour,
    J("15/08")
  );
});

test("parseBorne : event±offset expose jour (replié) ET jourRaw (brut)", () => {
  // semis=14/07 (index 13), -15 jours = 29/06.
  const p = parseBorne("date_semis_couvert-15jours", {
    date_semis_couvert: "14/07",
  });
  assert.strictEqual(p.jour, J("29/06")); // replié dans [0,365)
  assert.strictEqual(p.jourRaw, 13 - 15); // brut négatif : a franchi le 1er juil
});

test("BUG calendrier overflow : 01/07 < semis-15jours est FAUX pour un semis précoce", () => {
  // Cas signalé : semis 14/07 -> semis-15j = 29/06, qui PRÉCÈDE le 1er juillet.
  // La condition de la période d'interdiction « 01/07 -> semis-15j » doit donc
  // être fausse (intervalle non positif), la période ne s'applique pas.
  assert.strictEqual(
    evalComparaison("01/07 < date_semis_couvert-15jours", {
      date_semis_couvert: "14/07",
    }),
    false
  );
});

test("Non-régression : 01/07 < semis-15jours reste VRAI pour un semis normal", () => {
  // semis 15/08 -> semis-15j = 31/07, bien après le 1er juillet -> vrai.
  assert.strictEqual(
    evalComparaison("01/07 < date_semis_couvert-15jours", {
      date_semis_couvert: "15/08",
    }),
    true
  );
});

test("Non-régression : conditions destruction/semis±offset usuelles", () => {
  // 15/11 < destruction-20j : destruction 20/12 -> 30/11 > 15/11 -> vrai
  assert.strictEqual(
    evalComparaison("15/11 < date_destruction_couvert-20jours", {
      date_destruction_couvert: "20/12",
    }),
    true
  );
  // destruction 25/11 -> 05/11 < 15/11 -> faux
  assert.strictEqual(
    evalComparaison("15/11 < date_destruction_couvert-20jours", {
      date_destruction_couvert: "25/11",
    }),
    false
  );
  // 15/11 < semis+4semaines : semis 20/10 -> +28j = 17/11 > 15/11 -> vrai
  assert.strictEqual(
    evalComparaison("15/11 < date_semis_couvert+4semaines", {
      date_semis_couvert: "20/10",
    }),
    true
  );
  // semis 20/09 -> +28j = 18/10 < 15/11 -> faux
  assert.strictEqual(
    evalComparaison("15/11 < date_semis_couvert+4semaines", {
      date_semis_couvert: "20/09",
    }),
    false
  );
});

test("evalComparaison : opérateurs <=, >, >=, ==, !=", () => {
  const v = { date_semis_couvert: "15/08" }; // semis-15j = 31/07
  assert.strictEqual(evalComparaison("date_semis_couvert-15jours >= 01/07", v), true);
  assert.strictEqual(evalComparaison("date_semis_couvert-15jours > 30/07", v), true);
  assert.strictEqual(evalComparaison("date_semis_couvert-15jours == 31/07", v), true);
  assert.strictEqual(evalComparaison("date_semis_couvert-15jours != 31/07", v), false);
  assert.strictEqual(evalComparaison("01/07 <= date_semis_couvert-15jours", v), true);
});

test("evalCondition : permissif si event non saisi", () => {
  // Aucune valeur -> terme non résolvable -> permissif (true).
  assert.strictEqual(evalComparaison("01/07 < date_semis_couvert-15jours", {}), true);
  // Conjonction && : toutes vraies
  assert.strictEqual(
    evalCondition("01/07 < date_semis_couvert-15jours", { date_semis_couvert: "15/08" }),
    true
  );
});

test("REGRESSION cœur du bug : computeRegimePerDay ne peint pas toute l'année en interdit", () => {
  // Règle réelle r_cine_avant_3112_type_Ib_icpe_ed_non_iaa (extrait servi).
  const periodes = [
    { au: "date_semis_couvert-15jours", du: "01/07", regime: "interdiction",
      condition: "01/07 < date_semis_couvert-15jours" },
    { au: "date_destruction_couvert-20jours", du: "15/11",
      regime: "autorisation_sous_condition",
      condition: "15/11 < date_destruction_couvert-20jours" },
    { au: "15/01", du: "date_destruction_couvert-20jours", regime: "interdiction" },
    { au: "15/01", du: "15/12" },
  ];
  cal.setData({ type: "calculatrice", periodes });

  // Cas buggé : semis 14/07, destruction 20/12.
  const valeurs = { date_semis_couvert: "14/07", date_destruction_couvert: "20/12" };
  const regime = computeRegimePerDay(periodes, valeurs);

  // La 1re période d'interdiction (01/07 -> semis-15j) doit être éliminée par
  // sa condition -> le calendrier n'est PAS interdit du 1er juillet à l'automne.
  const nbInterdit = regime.filter((r) => r === "interdiction").length;
  assert.ok(
    nbInterdit < TOTAL_JOURS / 2,
    `Trop de jours interdits (${nbInterdit}/${TOTAL_JOURS}) : la période overflow ` +
      `n'a pas été filtrée (régression du bug calendrier).`
  );
  // Sanity : début juillet (avant 15/11) doit être autorisé (libre), pas interdit.
  assert.strictEqual(regime[J("15/07")], "libre");
  assert.strictEqual(regime[J("01/09")], "libre");
});

test("ROBUSTESSE moteur : période SANS condition de garde mais fenêtre dégénérée", () => {
  // Cas du fichier arbre_decision_national.yaml : la période d'interdiction
  // 01/07 -> semis-15j n'a PAS de `condition` explicite. Le garde moteur
  // (_fenetreDegeneree) doit quand même neutraliser le wrap pour un semis
  // précoce, sinon tout le calendrier est peint en interdit.
  const periodes = [
    { au: "date_semis_couvert-15jours", du: "01/07", regime: "interdiction" },
  ];
  cal.setData({ type: "calculatrice", periodes });

  // semis 14/07 -> semis-15j = 29/06 (avant 01/07) -> fenêtre vide -> rien.
  const rEarly = computeRegimePerDay(periodes, { date_semis_couvert: "14/07" });
  assert.strictEqual(
    rEarly.filter((r) => r === "interdiction").length,
    0,
    "Période dégénérée non gardée par condition : doit être supprimée par le moteur."
  );

  // semis 15/08 -> interdit 01/07 -> 31/07 normalement.
  const rNormal = computeRegimePerDay(periodes, { date_semis_couvert: "15/08" });
  assert.strictEqual(rNormal[J("01/07")], "interdiction");
  assert.strictEqual(rNormal[J("31/07")], "interdiction");
  assert.strictEqual(rNormal[J("15/08")], "libre");
});

test("ROBUSTESSE : wrap d'année légitime (event nu/offset sans franchissement) préservé", () => {
  // du: destruction-20j (en range), au: 15/01 : enjambe déc->jan, LÉGITIME.
  // Ne doit PAS être supprimé.
  const periodes = [
    { au: "15/01", du: "date_destruction_couvert-20jours", regime: "interdiction" },
  ];
  cal.setData({ type: "calculatrice", periodes });
  const r = computeRegimePerDay(periodes, { date_destruction_couvert: "20/12" });
  // dest-20j = 30/11 -> interdit du 30/11 au 15/01 (à cheval).
  assert.strictEqual(r[J("30/11")], "interdiction");
  assert.strictEqual(r[J("31/12")], "interdiction");
  assert.strictEqual(r[J("15/01")], "interdiction");
  assert.strictEqual(r[J("16/01")], "libre");
});

test("REGRESSION : un semis normal applique bien l'interdit 01/07 -> semis-15j", () => {
  const periodes = [
    { au: "date_semis_couvert-15jours", du: "01/07", regime: "interdiction",
      condition: "01/07 < date_semis_couvert-15jours" },
  ];
  cal.setData({ type: "calculatrice", periodes });
  // semis 15/08 -> interdit du 01/07 au 31/07.
  const regime = computeRegimePerDay(periodes, { date_semis_couvert: "15/08" });
  assert.strictEqual(regime[J("01/07")], "interdiction");
  assert.strictEqual(regime[J("31/07")], "interdiction");
  assert.strictEqual(regime[J("15/08")], "libre"); // après semis-15j
});

test("BUG inversion : du=destruction-20j au=31/01 avec destruction tardive (mars) -> période neutralisée", () => {
  // Cas signalé (#repro) : destruction 15/03 -> destruction-20j = 23/02, qui
  // tombe APRÈS le 31/01. L'intervalle `du:23/02 au:31/01` s'inverse : sans
  // garde il wrappe et peint quasi toute l'année. Une borne est un event
  // (destruction-20j) -> inversion involontaire -> période neutralisée.
  const periodes = [
    { du: "date_destruction_prevue-20jours", au: "31/01", regime: "interdiction" },
  ];
  cal.setData({ type: "calculatrice", periodes });
  const r = computeRegimePerDay(periodes, { date_destruction_prevue: "15/03" });
  assert.strictEqual(
    r.filter((v) => v === "interdiction").length,
    0,
    "La période inversée (event passé de l'autre côté d'une date fixe) doit être neutralisée."
  );
});

test("NON-REGRESSION : wrap volontaire entre 2 dates fixes (15/10 -> 31/01) conservé", () => {
  // Les deux bornes sont des dates FIXES : l'inversion 15/10 > 31/01 est un
  // wrap d'année VOLONTAIRE (oct -> jan suivant), il NE doit PAS être neutralisé.
  const periodes = [{ du: "15/10", au: "31/01", regime: "interdiction" }];
  cal.setData({ type: "calculatrice", periodes });
  const r = computeRegimePerDay(periodes, {});
  assert.strictEqual(r[J("15/10")], "interdiction");
  assert.strictEqual(r[J("01/12")], "interdiction");
  assert.strictEqual(r[J("31/01")], "interdiction");
  assert.strictEqual(r[J("01/02")], "libre");
});

test("BUG inversion : semis saisi APRÈS destruction (du=semis au=destruction) -> neutralisée", () => {
  // Deux events inversés : semis 15/11 (idx 137) > destruction 15/08 (idx 45).
  const periodes = [
    { du: "date_semis_couvert", au: "date_destruction_couvert", regime: "autorisation_sous_condition" },
  ];
  cal.setData({ type: "calculatrice", periodes });
  const r = computeRegimePerDay(periodes, {
    date_semis_couvert: "15/11", date_destruction_couvert: "15/08",
  });
  assert.strictEqual(
    r.filter((v) => v === "autorisation_sous_condition").length, 0,
    "Fenêtre semis>destruction (deux events inversés) doit être neutralisée."
  );
});

test("BUG borne dynamique ignorée : du=destruction-20j (antérieur au 15/10) au=30/06 étend l'interdit vers l'amont", () => {
  // Cas validation staging (PAR/ICPE-A digestats, r_cine_avant_3112_type_II_icpe_a_digestats) :
  // deux interdits jusqu'au 30/06, l'un fixe `du: 15/10`, l'autre dynamique
  // `du: destruction-20j`. Avec destruction 01/11 -> destruction-20j = 12/10,
  // ANTÉRIEUR au 15/10 : l'interdit doit démarrer au 12/10 (la borne dynamique
  // étend vers l'amont), pas au 15/10.
  //
  // Régression corrigée : `_alignerSurAncre` repliait `au: 30/06` (idx 364)
  // sur -1, jugeait la fenêtre `12/10 -> 30/06` inversée et neutralisait toute
  // la période dynamique -> l'interdit démarrait à tort au 15/10.
  const periodes = [
    { au: "date_semis_couvert-15jours", du: "01/07", regime: "interdiction",
      condition: "01/07 < date_semis_couvert-15jours" },
    { au: "30/06", du: "date_destruction_couvert-20jours", regime: "interdiction" },
    { au: "30/06", du: "15/10", regime: "interdiction" },
  ];
  cal.setData({ type: "calculatrice", periodes });
  const r = computeRegimePerDay(periodes, {
    date_semis_couvert: "15/08", date_destruction_couvert: "01/11",
  });
  assert.strictEqual(r[J("11/10")], "libre", "veille de destruction-20j : encore autorisé");
  assert.strictEqual(r[J("12/10")], "interdiction", "destruction-20j : l'interdit dynamique démarre ici");
  assert.strictEqual(r[J("14/10")], "interdiction", "entre 12/10 et 15/10 : interdit par la borne dynamique");
  assert.strictEqual(r[J("15/10")], "interdiction");
  assert.strictEqual(r[J("30/06")], "interdiction");
});

// ─── conditionToText : justification métier couvert (#159, retour Emma) ──────
// La phrase remplace l'entièreté de l'ancien "(annotation) — car ...". Format :
// "Car interdit jusqu'à / à partir de <N unités> avant/après
//  l'implantation du couvert | la fin du couvert".
test("conditionToText #159 : semis + offset -> 'après l'implantation'", () => {
  assert.strictEqual(
    cal.conditionToText("15/10 < date_semis_couvert+4semaines"),
    "Car interdit jusqu’à 4 semaines après l’implantation du couvert"
  );
  assert.strictEqual(
    cal.conditionToText("date_semis_couvert+15jours < 15/01"),
    "Car interdit à partir de 15 jours après l’implantation du couvert"
  );
});

test("conditionToText #159 : destruction - offset -> 'avant la fin du couvert'", () => {
  assert.strictEqual(
    cal.conditionToText("15/10 < date_destruction_couvert-20jours"),
    "Car interdit jusqu’à 20 jours avant la fin du couvert"
  );
  assert.strictEqual(
    cal.conditionToText("date_destruction_couvert-20jours < 15/01"),
    "Car interdit à partir de 20 jours avant la fin du couvert"
  );
  assert.strictEqual(
    cal.conditionToText("date_destruction_couvert-20jours > 15/11"),
    "Car interdit jusqu’à 20 jours avant la fin du couvert"
  );
});

test("conditionToText : fallback ancienne tournure hors couvert", () => {
  // Pas d'event couvert connu -> ancienne phrase "car ... est ...".
  const txt = cal.conditionToText("15/12 < 15/01");
  assert.ok(txt && txt.startsWith("car "), "fallback attendu pour deux dates fixes");
});

test("conditionToText : condition vide/nulle -> null", () => {
  assert.strictEqual(cal.conditionToText(""), null);
  assert.strictEqual(cal.conditionToText(null), null);
});

// ─── justificationInterdiction (#214) : (i) derive des BORNES, pas de la ─────
// condition. Pilote desormais l'affichage du ⓘ sur les periodes d'interdiction.
const justif = cal.justificationInterdiction;

test("#214.1 : interdiction du=destruction-20j (SANS condition) -> (i) 'a partir de'", () => {
  // Cas signale : la periode d'interdiction destruction-20j -> 15/01 n'a pas de
  // champ condition, donc l'ancien conditionToText ne produisait AUCUN (i).
  assert.strictEqual(
    justif({ du: "date_destruction_couvert-20jours", au: "15/01", regime: "interdiction" }),
    "Car interdit à partir de 20 jours avant la fin du couvert"
  );
});

test("#214.3 : interdiction au=semis-15j -> (i) 'jusqu'a 15 jours avant l'implantation'", () => {
  assert.strictEqual(
    justif({ du: "01/07", au: "date_semis_couvert-15jours", regime: "interdiction" }),
    "Car interdit jusqu’à 15 jours avant l’implantation du couvert"
  );
});

test("#214.4 : wording 'a partir de' quand l'interdiction DEMARRE a la borne dyn", () => {
  // du = event => l'interdiction commence a cette borne => "a partir de"
  // (et non "jusqu'a" comme le produisait l'ancien conditionToText via la
  // condition de l'ASC voisine `destruction-20j > 15/11`).
  assert.strictEqual(
    justif({ du: "date_destruction_couvert-20jours", au: "15/01", regime: "interdiction" }),
    "Car interdit à partir de 20 jours avant la fin du couvert"
  );
});

test("#214 non-reg : masque au=semis+4sem conserve 'jusqu'a ... apres l'implantation'", () => {
  // Cas qui affichait DEJA le bon (i) via la condition : la nouvelle logique
  // (derivee de au) doit produire le meme texte.
  assert.strictEqual(
    justif({ du: "15/11", au: "date_semis_couvert+4semaines", masque: true, regime: "interdiction" }),
    "Car interdit jusqu’à 4 semaines après l’implantation du couvert"
  );
});

test("#214 non-reg : interdiction du=semis+15j conserve 'a partir de ... apres l'implantation'", () => {
  assert.strictEqual(
    justif({ du: "date_semis_couvert+15jours", au: "15/01", regime: "interdiction" }),
    "Car interdit à partir de 15 jours après l’implantation du couvert"
  );
});

test("#214 : interdiction a bornes FIXES -> pas de (i) (rien de dynamique a expliquer)", () => {
  assert.strictEqual(
    justif({ du: "15/12", au: "15/01", regime: "interdiction" }),
    null
  );
});

test("#214 : deux bornes event -> le DEBUT (du) prime", () => {
  assert.strictEqual(
    justif({ du: "date_destruction_couvert-20jours", au: "date_destruction_couvert", regime: "interdiction" }),
    "Car interdit à partir de 20 jours avant la fin du couvert"
  );
});

test("#214 : periode nulle / sans borne dyn -> null (robustesse)", () => {
  assert.strictEqual(justif(null), null);
  assert.strictEqual(justif({ du: "01/07", au: "30/06", regime: "interdiction" }), null);
});

// ─── annoterBorne (#215) : tooltip de survol de la BARRE. La direction depend ─
// du ROLE de la borne (du=debut -> "a partir de", au=fin -> "jusqu'a"), JAMAIS
// du signe de l'offset (qui ne joue que sur avant/apres).
const annote = cal.annoterBorne;
const IBID = {
  date_semis_couvert: { id: "date_semis_couvert", label_court: "semis" },
  date_destruction_couvert: { id: "date_destruction_couvert", label_court: "fin du couvert" },
};
const borne = (eventId, sign, n, unit) => ({
  isEvent: true, eventId, offsetSign: sign, offsetN: n, offsetUnit: unit,
});

test("#215 : au=semis-15j -> 'jusqu'a 15 jours avant semis' (etait 'a partir de')", () => {
  assert.strictEqual(
    annote(borne("date_semis_couvert", "-", 15, "jours"), "au", IBID),
    "jusqu'à 15 jours avant le semis"
  );
});

test("#215 : du=destruction-20j -> 'a partir de 20 jours avant destruction' (etait 'jusqu'a')", () => {
  assert.strictEqual(
    annote(borne("date_destruction_couvert", "-", 20, "jours"), "du", IBID),
    "à partir de 20 jours avant la fin du couvert"
  );
});

test("#215 non-reg : offset positif inchange (au=semis+4sem -> 'jusqu'a ... apres semis')", () => {
  assert.strictEqual(
    annote(borne("date_semis_couvert", "+", 4, "semaines"), "au", IBID),
    "jusqu'à 4 semaines après le semis"
  );
});

test("#215 non-reg : offset positif inchange (du=semis+15j -> 'a partir de ... apres semis')", () => {
  assert.strictEqual(
    annote(borne("date_semis_couvert", "+", 15, "jours"), "du", IBID),
    "à partir de 15 jours après le semis"
  );
});

test("#215 : borne event nu (sans offset) -> pas d'annotation", () => {
  assert.strictEqual(
    annote({ isEvent: true, eventId: "date_semis_couvert", offsetN: null }, "du", IBID),
    null
  );
});

// #272 : la note de bornage de la DESTRUCTION du couvert doit être actionnable
// (« recommencez une simulation ») car la borne découle de la branche choisie.
test("messageBornePicker destruction max (avant 31/12) -> recommencer simulation", () => {
  const msg = messageBornePicker({
    id: "date_destruction_couvert",
    max: "31/12",
  });
  assert.match(msg, /jusqu'au 31 décembre/);
  assert.match(msg, /recommencez une simulation/);
});

test("messageBornePicker destruction min (après 01/01) -> recommencer simulation", () => {
  const msg = messageBornePicker({
    id: "date_destruction_couvert",
    min: "01/01",
  });
  assert.match(msg, /à partir du 1 janvier/);
  assert.match(msg, /recommencez une simulation/);
});

test("messageBornePicker autre input (semis) garde la formulation générique", () => {
  const msg = messageBornePicker({ id: "date_semis_couvert", max: "15/11" });
  assert.match(msg, /nécessairement avant/);
  assert.doesNotMatch(msg, /recommencez/);
});

test("messageHorsBornes destruction hors borne -> recommencer simulation", () => {
  // Destruction bornée à max 31/12 ; on saisit 04/01 (année agricole -> après).
  const msg = messageHorsBornes(
    { id: "date_destruction_couvert", max: "31/12" },
    "04/01"
  );
  assert.match(msg, /recommencez une simulation/);
});

test("CR 2026-08 : règle 100% plafond (tous_plafonds) peint la période ASC en vert (libre)", () => {
  const periodes = [
    { du: "01/09", au: "31/01", regime: "autorisation_sous_condition" },
  ];
  // tous_plafonds=true -> aucun jour ne doit rester "autorisation_sous_condition".
  cal.setData({
    type: "calculatrice",
    periodes,
    tous_plafonds: true,
    codes_prescription: ["pc12"],
    codes_prescription_plafond: ["pc12"],
  });
  const regime = computeRegimePerDay(periodes, {});
  assert.strictEqual(
    regime.filter((r) => r === "autorisation_sous_condition").length,
    0,
    "aucun jour ASC ne doit subsister sur une règle 100% plafond"
  );
  assert.strictEqual(
    regime.filter((r) => r === "libre").length,
    TOTAL_JOURS,
    "toute l'année doit être libre (verte)"
  );
});

test("CR 2026-08 : règle plafond MIXTE (tous_plafonds=false) conserve la période ASC orange", () => {
  const periodes = [
    { du: "01/09", au: "31/01", regime: "autorisation_sous_condition" },
  ];
  cal.setData({
    type: "calculatrice",
    periodes,
    tous_plafonds: false,
    codes_prescription: ["pc12", "pc1"],
    codes_prescription_plafond: ["pc12"],
  });
  const regime = computeRegimePerDay(periodes, {});
  assert.ok(
    regime.filter((r) => r === "autorisation_sous_condition").length > 0,
    "la période ASC doit rester (règle mixte, pas 100% plafond)"
  );
});

// ─── #186 : fermeture des zones adossees aux bords de la barre ────────────
// La metier a signale des "contours gauche/droite absents" sur le calendrier.
// Une zone collee a un bord dessinait un angle droit debordant l'arrondi de la
// barre, sans rien pour refermer le segment (les bordures laterales ont ete
// retirees en #132/#134 : chaque frontiere INTERNE est portee par le tic de sa
// borne, mais aux extremites de l'annee agricole il n'y a pas de borne).
// Ces classes doivent rester alignees sur le calendrier statique (Python
// nitrates_tags._flags_bord) : meme nom, meme semantique.

test("#186 zone demarrant au 1er juillet -> classe bord gauche", () => {
  const classes = cal.classesBordZone({ du: 0, au: 100 });
  assert.ok(classes.includes("calendrier-epandage__zone--bord-gauche"));
  assert.ok(!classes.includes("calendrier-epandage__zone--bord-droit"));
});

test("#186 zone finissant au 30 juin -> classe bord droit", () => {
  const classes = cal.classesBordZone({ du: 100, au: TOTAL_JOURS - 1 });
  assert.ok(classes.includes("calendrier-epandage__zone--bord-droit"));
  assert.ok(!classes.includes("calendrier-epandage__zone--bord-gauche"));
});

test("#186 zone pleine annee -> fermee des deux cotes", () => {
  const classes = cal.classesBordZone({ du: 0, au: TOTAL_JOURS - 1 });
  assert.ok(classes.includes("calendrier-epandage__zone--bord-gauche"));
  assert.ok(classes.includes("calendrier-epandage__zone--bord-droit"));
});

test("#186 zone interne -> aucune classe de bord (non-regression #132/#134)", () => {
  // Une bordure laterale sur une frontiere interne reintroduirait le
  // double-trait (bordure de zone + tic de borne, jamais pile alignes).
  assert.deepStrictEqual(cal.classesBordZone({ du: 1, au: TOTAL_JOURS - 2 }), []);
});

// ─── #703 : périodes `surcharge` posées par un post-traitement de l'arbre ───
// Un post-traitement SURCHARGE : sur les jours qu'elle couvre, la période
// posée remplace ce que le calendrier disait (principales et masques), sans
// arbitrage de sévérité ; la période existante garde ses jours de part et
// d'autre.

test("#703 surcharge : remplace une principale plus severe sur le chevauchement", () => {
  cal.setData({ type: "calculatrice" });
  const r = computeRegimePerDay(
    [
      { du: "01/09", au: "31/01", regime: "interdiction" },
      { du: "01/12", au: "15/02", regime: "autorisation_sous_condition", surcharge: "pt_a" },
    ],
    {}
  );
  assert.strictEqual(r[J("30/11")], "interdiction");
  assert.strictEqual(r[J("01/12")], "autorisation_sous_condition");
  assert.strictEqual(r[J("31/01")], "autorisation_sous_condition");
  assert.strictEqual(r[J("15/02")], "autorisation_sous_condition");
  assert.strictEqual(r[J("16/02")], "libre");
});

test("#703 surcharge : `libre` ouvre une fenetre dans une interdiction", () => {
  cal.setData({ type: "calculatrice" });
  const r = computeRegimePerDay(
    [
      { du: "01/09", au: "31/01", regime: "interdiction" },
      { du: "01/10", au: "31/10", regime: "libre", surcharge: "pt_a" },
    ],
    {}
  );
  assert.strictEqual(r[J("30/09")], "interdiction");
  assert.strictEqual(r[J("15/10")], "libre");
  assert.strictEqual(r[J("01/11")], "interdiction");
});

test("#703 surcharge : passe apres les masques et s'applique hors principale", () => {
  cal.setData({ type: "calculatrice" });
  const r = computeRegimePerDay(
    [
      { du: "01/09", au: "31/01", regime: "autorisation_sous_condition" },
      { du: "01/11", au: "31/12", regime: "interdiction", masque: true },
      { du: "15/12", au: "28/02", regime: "plafonnement", surcharge: "pt_a" },
    ],
    {}
  );
  assert.strictEqual(r[J("01/12")], "interdiction"); // masque
  assert.strictEqual(r[J("20/12")], "plafonnement"); // surcharge > masque
  assert.strictEqual(r[J("15/02")], "plafonnement"); // hors de toute principale
  assert.strictEqual(r[J("01/03")], "libre");
});

test("#703 surcharge : entre deux surcharges, la derniere de la liste gagne", () => {
  cal.setData({ type: "calculatrice" });
  const r = computeRegimePerDay(
    [
      { du: "01/09", au: "31/10", regime: "interdiction", surcharge: "pt_a" },
      { du: "15/10", au: "15/11", regime: "plafonnement", surcharge: "pt_b" },
    ],
    {}
  );
  assert.strictEqual(r[J("14/10")], "interdiction");
  assert.strictEqual(r[J("15/10")], "plafonnement");
  assert.strictEqual(r[J("15/11")], "plafonnement");
});

test("#703 surcharge : borne sur date saisie et condition, comme une periode de calculatrice", () => {
  cal.setData({ type: "calculatrice" });
  const periodes = [
    { du: "01/09", au: "27/02", regime: "interdiction" },
    {
      du: "date_semis_culture-15jours",
      au: "date_semis_culture",
      regime: "interdiction",
      condition: "28/02 < date_semis_culture-15jours",
      surcharge: "pt_a",
    },
  ];
  const r = computeRegimePerDay(periodes, { date_semis_culture: "15/04" });
  assert.strictEqual(r[J("15/03")], "libre");
  assert.strictEqual(r[J("31/03")], "interdiction");
  assert.strictEqual(r[J("15/04")], "interdiction");
  assert.strictEqual(r[J("16/04")], "libre");
  // Condition fausse (semis trop tot) : la surcharge ne s'applique pas.
  const r2 = computeRegimePerDay(periodes, { date_semis_culture: "05/03" });
  assert.strictEqual(r2[J("01/03")], "libre");
});

test("#703 textes du bloc de dates : un couvert garde sa formulation", () => {
  const t = cal.textesDates([
    { id: "date_semis_couvert" },
    { id: "date_destruction_couvert" },
  ]);
  assert.strictEqual(
    t.intro,
    "Pour ce type d'interculture, la réglementation définit la période " +
      "d'épandage autorisée en fonction des dates de semis et de fin du couvert."
  );
  assert.strictEqual(
    t.titre,
    "Jouer avec les dates du couvert fait évoluer le calendrier d'épandage"
  );
  assert.match(
    cal.textesDates([{ id: "date_semis_couvert" }]).intro,
    /de la date de semis du couvert\.$/
  );
});

test("#703 textes du bloc de dates : une date de culture principale ne parle ni d'interculture ni de couvert", () => {
  const t = cal.textesDates([{ id: "date_semis_culture" }]);
  assert.strictEqual(
    t.intro,
    "Pour cette culture, la réglementation définit la période " +
      "d'épandage autorisée en fonction de la date de semis."
  );
  assert.strictEqual(t.titre, "Modifier la date fait évoluer le calendrier d'épandage");
  assert.doesNotMatch(t.intro + t.titre, /couvert|interculture/);
  // Une date de culture ajoutée à une feuille de couvert : formulation du couvert.
  const mixte = cal.textesDates([
    { id: "date_semis_couvert" },
    { id: "date_semis_culture" },
  ]);
  assert.match(mixte.intro, /^Pour ce type d'interculture/);
});

test("#703 textes du bloc de dates : une date de fin de couvert sans « couvert » dans son id reste un couvert", () => {
  // ZAR Grand Est : feuilles CINE dont la seule date est `date_destruction_prevue`.
  const t = cal.textesDates([
    { id: "date_destruction_prevue", label: "Date prévue de fin du couvert" },
  ]);
  assert.strictEqual(
    t.intro,
    "Pour ce type d'interculture, la réglementation définit la période " +
      "d'épandage autorisée en fonction de la date de fin du couvert."
  );
  assert.strictEqual(
    t.titre,
    "Jouer avec les dates du couvert fait évoluer le calendrier d'épandage"
  );
  // Sans label, l'id « destruction » suffit.
  assert.match(
    cal.textesDates([{ id: "date_destruction_prevue" }]).intro,
    /^Pour ce type d'interculture/
  );
  // Une date de semis de colza (PAR Grand Est) est une date de culture.
  assert.match(
    cal.textesDates([{ id: "date_semis_colza", label: "Date de semis du colza" }]).intro,
    /^Pour cette culture.*de la date de semis\.$/
  );
});

test("#703 lien des conditions hors période : seulement pour une prescription de post-traitement sans période sous condition", () => {
  const lien = cal.lienConditionsHorsPeriode(0, true, true);
  assert.match(lien, /data-drawer-open="drawer-conditions"/);
  assert.match(lien, /Voir les conditions d'épandage spécifiques<\/a>/);
  // Une période sous condition porte déjà le lien.
  assert.strictEqual(cal.lienConditionsHorsPeriode(1, true, true), "");
  // Tiroir vide, ou feuille sans post-traitement : affichage inchangé.
  assert.strictEqual(cal.lienConditionsHorsPeriode(0, false, true), "");
  assert.strictEqual(cal.lienConditionsHorsPeriode(0, true, false), "");
  assert.strictEqual(cal.lienConditionsHorsPeriode(0, true, undefined), "");
});

// ─── #729 : prescriptions posées sur une période ─────────────────────────────

const ASC_729 = "autorisation_sous_condition";

function segmentsDe(regimeParJour) {
  const segments = [];
  let cur = { regime: regimeParJour[0], du: 0, au: 0 };
  for (let i = 1; i < cal.TOTAL_JOURS; i++) {
    if (regimeParJour[i] === cur.regime) cur.au = i;
    else {
      segments.push(cur);
      cur = { regime: regimeParJour[i], du: i, au: i };
    }
  }
  segments.push(cur);
  return segments;
}

function recapAsc(periodes, valeurs) {
  cal.setData({ type: "calculatrice", periodes });
  const regimes = cal.computeRegimePerDay(periodes, valeurs);
  const codes = cal.codesParJour(periodes, valeurs, regimes);
  return cal
    .decouperParCodes(segmentsDe(regimes), codes)
    .filter((s) => s.regime === ASC_729)
    .map((s) => [cal.jourAgricoleToJJMM(s.du), cal.jourAgricoleToJJMM(s.au), s.codes]);
}

test("#729 : chaque période sous condition garde sa prescription", () => {
  // Cas du ZAR Auvergne-Rhône-Alpes (fertirrigation et digestat liquide) :
  // l'interdiction coupe la longue période d'hiver, les deux périodes qui se
  // suivent avec la même prescription ne font qu'une ligne.
  const periodes = [
    { du: "01/07", au: "31/08", regime: ASC_729, codes_prescription: ["pc6"] },
    { du: "01/09", au: "27/02", regime: ASC_729, codes_prescription: ["pc_sol_nu"] },
    {
      du: "28/02",
      au: "date_semis_culture-15jours",
      regime: ASC_729,
      condition: "28/02 < date_semis_culture-15jours",
      codes_prescription: ["pc_sol_nu"],
    },
    { du: "31/08", au: "31/01", regime: "interdiction" },
  ];
  assert.deepEqual(recapAsc(periodes, { date_semis_culture: "15/04" }), [
    ["01/07", "30/08", "pc6"],
    ["01/02", "31/03", "pc_sol_nu"],
  ]);
  // Semis précoce : la dernière période ne s'applique plus.
  assert.deepEqual(recapAsc(periodes, { date_semis_culture: "05/03" }), [
    ["01/07", "30/08", "pc6"],
    ["01/02", "27/02", "pc_sol_nu"],
  ]);
});

test("#729 : deux périodes voisines de prescriptions différentes restent deux lignes", () => {
  const periodes = [
    { du: "01/07", au: "31/07", regime: ASC_729, codes_prescription: ["pc_a"] },
    { du: "01/08", au: "31/08", regime: ASC_729, codes_prescription: ["pc_b"] },
    { du: "01/09", au: "30/09", regime: ASC_729 },
  ];
  assert.deepEqual(recapAsc(periodes, {}), [
    ["01/07", "31/07", "pc_a"],
    ["01/08", "31/08", "pc_b"],
    ["01/09", "30/09", ""],
  ]);
});

test("#729 : sans prescription de période, les segments ne bougent pas", () => {
  const periodes = [
    { du: "01/07", au: "31/07", regime: ASC_729 },
    { du: "01/08", au: "31/08", regime: ASC_729 },
  ];
  assert.deepEqual(recapAsc(periodes, {}), [["01/07", "31/08", ""]]);
});

test("#729 : deux périodes qui se recouvrent cumulent leurs prescriptions", () => {
  const periodes = [
    { du: "01/07", au: "31/08", regime: ASC_729, codes_prescription: ["pc_b"] },
    { du: "01/08", au: "30/09", regime: ASC_729, codes_prescription: ["pc_a"] },
  ];
  assert.deepEqual(recapAsc(periodes, {}), [
    ["01/07", "31/07", "pc_b"],
    ["01/08", "31/08", "pc_a,pc_b"],
    ["01/09", "30/09", "pc_a"],
  ]);
});

test("#729 : une période repeinte par un post-traitement perd sa prescription", () => {
  const periodes = [
    { du: "01/07", au: "31/08", regime: ASC_729, codes_prescription: ["pc_a"] },
    { du: "01/08", au: "31/08", regime: ASC_729, surcharge: "pt_x" },
  ];
  assert.deepEqual(recapAsc(periodes, {}), [
    ["01/07", "31/07", "pc_a"],
    ["01/08", "31/08", ""],
  ]);
});

test("#729 : le lien d'une période porte sa clé et ses prescriptions", () => {
  const html = cal.lienConditionsPeriode("asc-2", "pc_a,pc_b");
  assert.match(html, /data-drawer-open="drawer-conditions"/);
  assert.match(html, /data-drawer-periode="asc-2"/);
  assert.match(html, /data-drawer-codes="pc_a,pc_b"/);
  assert.match(html, /pour cette période/);
});

test("#729 : le lien d'une période échappe ses attributs", () => {
  const html = cal.lienConditionsPeriode("asc-1", 'pc_a"><img src=x>');
  assert.doesNotMatch(html, /<img/);
  assert.match(html, /data-drawer-codes="pc_a&quot;&gt;&lt;img src=x&gt;"/);
});

test("#750 : les PC rendues sous le calendrier ne vont pas au tiroir", () => {
  // pc12 = plafond, pc6 = toujours affichée : rendues sous le calendrier.
  const data = {
    codes_prescription: ["pc1", "pc12", "pc6"],
    codes_prescription_sous_calendrier: ["pc12", "pc6"],
    codes_prescription_plafond: ["pc12"],
  };
  assert.deepStrictEqual(cal.codesPrescriptionTiroir(data), ["pc1"]);
  // Que des PC sous le calendrier : rien pour le tiroir, donc pas de lien.
  assert.deepStrictEqual(
    cal.codesPrescriptionTiroir({
      codes_prescription: ["pc6"],
      codes_prescription_sous_calendrier: ["pc6"],
    }),
    []
  );
  assert.deepStrictEqual(
    cal.codesPrescriptionTiroir({ codes_prescription: ["pc1"] }),
    ["pc1"]
  );
  assert.deepStrictEqual(cal.codesPrescriptionTiroir({}), []);
});

// ─── #755 : précision posée sur une période d'interdiction ─────────────────

function recapComplet(periodes, valeurs, affichage) {
  cal.setData({ type: "calculatrice", periodes, affichage_pc_periodes: affichage || {} });
  const regimes = cal.computeRegimePerDay(periodes, valeurs);
  const codes = cal.codesParJour(periodes, valeurs, regimes);
  return cal
    .decouperParCodes(segmentsDe(regimes), codes)
    .filter((s) => s.regime !== "libre")
    .map((s) => [s.regime, cal.jourAgricoleToJJMM(s.du), cal.jourAgricoleToJJMM(s.au), s.codes]);
}

test("#755 : une interdiction garde sa précision, les autres périodes n'en héritent pas", () => {
  const periodes = [
    { du: "01/07", au: "31/08", regime: ASC_729, codes_prescription: ["pc_ete"] },
    { du: "01/09", au: "31/01", regime: "interdiction", codes_prescription: ["pc_sols"] },
    { du: "01/02", au: "28/02", regime: ASC_729 },
  ];
  assert.deepEqual(recapComplet(periodes, {}), [
    [ASC_729, "01/07", "31/08", "pc_ete"],
    ["interdiction", "01/09", "31/01", "pc_sols"],
    [ASC_729, "01/02", "28/02", ""],
  ]);
});

test("#755 : deux interdictions qui se suivent sans la même précision font deux lignes", () => {
  const periodes = [
    { du: "01/09", au: "31/10", regime: "interdiction", codes_prescription: ["pc_sols"] },
    { du: "01/11", au: "31/01", regime: "interdiction" },
  ];
  assert.deepEqual(recapComplet(periodes, {}), [
    ["interdiction", "01/09", "31/10", "pc_sols"],
    ["interdiction", "01/11", "31/01", ""],
  ]);
});

test("#755 : la précision d'une interdiction ne déborde pas sur un jour sous condition", () => {
  // La période sous condition est déclarée après : elle repeint le début de
  // l'interdiction, qui n'y porte plus sa précision.
  const periodes = [
    { du: "01/09", au: "31/01", regime: "interdiction", codes_prescription: ["pc_sols"] },
    { du: "01/09", au: "15/09", regime: ASC_729, masque: false },
  ];
  const lignes = recapComplet(periodes, {});
  const asc = lignes.filter((l) => l[0] === ASC_729);
  const interdit = lignes.filter((l) => l[0] === "interdiction");
  assert.ok(asc.every((l) => l[3] === ""), JSON.stringify(lignes));
  assert.ok(interdit.every((l) => l[3] === "pc_sols"), JSON.stringify(lignes));
});

test("#755 : les codes d'une période sont rangés par mode d'affichage", () => {
  cal.setData({
    type: "calculatrice",
    affichage_pc_periodes: { pc_a: "sous_periode", pc_b: "sous_calendrier", pc_x: "inconnu" },
  });
  assert.deepEqual(cal.codesParAffichage("pc_a,pc_b,pc_c,pc_x"), {
    tiroir: ["pc_c", "pc_x"],
    sous_periode: ["pc_a"],
    sous_calendrier: ["pc_b"],
  });
  assert.deepEqual(cal.codesParAffichage(""), { tiroir: [], sous_periode: [], sous_calendrier: [] });
  // sans le dict du back (ancien gabarit en cache) : tout au tiroir
  cal.setData({ type: "calculatrice" });
  assert.deepEqual(cal.codesParAffichage("pc_a").tiroir, ["pc_a"]);
});

test("#755 : lien d'une interdiction et emplacement du texte sous la période", () => {
  const lien = cal.lienPrecisionsPeriode("int-1", "pc_sols");
  assert.match(lien, /data-drawer-periode="int-1"/);
  assert.match(lien, /data-drawer-codes="pc_sols"/);
  assert.match(lien, /data-drawer-sans-general/);
  assert.match(lien, /Voir les précisions pour cette période/);
  assert.doesNotMatch(lien, /conditions d'épandage/);
  const place = cal.emplacementPrecisions("int-1", "pc_a,pc_b");
  assert.match(place, /<li class="periodes-precision" data-periode-precision="int-1" data-pc-precision-codes="pc_a,pc_b"><\/li>/);
  // une clé ou un code ne peut pas sortir de son attribut
  assert.doesNotMatch(cal.emplacementPrecisions('"><img>', "x"), /<img>/);
});

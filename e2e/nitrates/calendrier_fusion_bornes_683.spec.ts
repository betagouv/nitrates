/**
 * #683 - Non-régression : deux périodes qui s'enchaînent ne posent qu'UN tic.
 *
 * Quand une période sous condition finit le 15/11 et que l'interdiction
 * commence le 16/11, les deux bornes tombent sur le même bord de la barre.
 * Le calendrier statique dédoublonnait seulement les labels identiques : on
 * voyait « 15/11 » et « 16/11 » l'un sur l'autre. Ce bug, déjà corrigé une
 * fois, est remonté en prod sans que rien ne le signale.
 *
 * Règle métier : un seul tic, qui porte la date externe de l'interdiction
 * (« 16/11 » ici ; « 31/01 » pour un interdit jusqu'au 31/01 suivi d'une
 * période sous condition dès le 01/02).
 *
 * On mesure la position réelle des tics (bord de la boîte + offset du
 * ::before), pas les styles inline : c'est ce que voit l'utilisateur, et le
 * même contrat vaut pour le calendrier dynamique (calculatrice).
 */
import { test, expect, Locator } from '@playwright/test';

/** PAN, couvert CINE après le 01/01, type II, ICPE E/D, effluent peu chargé :
 *  sous condition 15/10 -> 15/11 puis interdit 16/11 -> 31/01. */
const URL_CONTIGUES =
  '/simulateur/?lat=49.2583&lng=4.0345&code_insee=51454&occupation_sol=couvert_intercultures&sous_culture=cine_apres_0101&type_fertilisant=type_II&plan_epandage=icpe_ed&sous_fertilisant=effluents_peu_charges_elevage';

/** Calendrier dynamique (calculatrice), même contrat. */
const URL_DYNAMIQUE =
  '/simulateur/?lat=49.2583&lng=4.0345&code_insee=51454&categorie_culture=couvert_intercultures_longue&sous_culture_form=couvert_recolte_plus_en_place_apres_3112&occupation_sol=couvert_intercultures&sous_culture=cie_avant_3112&type_fertilisant=type_III&categorie_fertilisant=engrais_mineral&sous_fertilisant=engrais_azote_mineral&date_semis_couvert=15/08';

type Tic = { label: string; x: number };

async function lireTics(cal: Locator): Promise<Tic[]> {
  return cal.evaluate((el) =>
    [...el.querySelectorAll('.calendrier-epandage__period-date')].map((b) => {
      const off = parseFloat(getComputedStyle(b, '::before').left) || 0;
      return {
        label: (b.textContent || '').trim(),
        x: b.getBoundingClientRect().left + off,
      };
    })
  );
}

function verifierUnTicParPosition(tics: Tic[]) {
  const tries = [...tics].sort((a, b) => a.x - b.x);
  for (let i = 1; i < tries.length; i++) {
    expect(
      tries[i].x - tries[i - 1].x,
      `tics superposés : « ${tries[i - 1].label} » et « ${tries[i].label} »`
    ).toBeGreaterThan(1);
  }
}

test.beforeEach(async ({ page }) => {
  // La carte n'est pas utile ici et son GeoJSON charge lourdement Postgres.
  await page.route('**/geojson/**', (r) => r.abort());
});

test('#683 statique : 15/11 et 16/11 fusionnés en un seul tic « 16/11 »', async ({
  page,
}) => {
  await page.goto(URL_CONTIGUES);
  const cal = page
    .locator('.calendrier-epandage:not(.calc-cal .calendrier-epandage)')
    .first();
  await expect(cal.locator('.calendrier-epandage__period-date').first()).toBeVisible();

  const tics = await lireTics(cal);
  const labels = tics.map((t) => t.label);
  // Le cas d'espèce doit bien être la feuille attendue, sinon le test
  // passerait à vide sur une autre règle.
  expect(labels).toContain('15/10');
  expect(labels).toContain('31/01');
  // Date externe de l'interdiction gardée, fin de la période sous condition
  // absorbée.
  expect(labels).toContain('16/11');
  expect(labels).not.toContain('15/11');
  verifierUnTicParPosition(tics);
});

test('#683 dynamique : jamais deux tics au même endroit', async ({ page }) => {
  await page.goto(URL_DYNAMIQUE);
  const cal = page.locator('.calc-cal .calendrier-epandage').first();
  await expect(cal.locator('.calendrier-epandage__period-date').first()).toBeVisible();
  verifierUnTicParPosition(await lireTics(cal));
});

const assert = require('node:assert/strict');
const { randomUUID } = require('node:crypto');
const { createRequire } = require('node:module');
const { resolve } = require('node:path');

async function testCitizenReports(browser, {
  root,
  fixtureToken,
  categoryLabel,
  categoryCode,
} = {}) {
  if (!root || !fixtureToken) {
    throw new Error('Provide a disposable portal origin and its fixture token before running the write smoke test.');
  }
  const origin = new URL(root);
  if (origin.protocol !== 'http:' || !['localhost', '127.0.0.1', '[::1]'].includes(origin.hostname) ||
      Number(origin.port) < 1024 || ['4200', '4201', '8080'].includes(origin.port) || origin.href !== origin.origin + '/') {
    throw new Error('Use a disposable loopback origin on a separate port from the development apps.');
  }
  const marker = await fetch(new URL('/_civicsignal-smoke-fixture', origin), {
    redirect: 'error', signal: AbortSignal.timeout(5000),
  });
  if (!marker.ok || await marker.text() !== fixtureToken) {
    throw new Error('The disposable proxy did not return the expected smoke fixture token.');
  }
  root = origin.origin;
  const context = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true });
  try {
    const page = await context.newPage();
    await page.route('**/api/**', route => new URL(route.request().url()).origin === root
      ? route.continue() : route.abort());
    const email = randomUUID() + '@example.test';
    const password = randomUUID();
    await page.route('https://tile.openstreetmap.org/**', route => route.abort());
    await page.goto(root + '/signaler');
    await page.waitForURL('**/connexion?*');
    await page.getByRole('link', { name:'Créer un compte citoyen' }).click();
    await page.getByLabel('Prénom', { exact:true }).fill('Test');
    await page.getByLabel('Nom', { exact:true }).fill('Citoyen');
    await page.getByLabel('Adresse e-mail').fill(email);
    await page.getByLabel('Mot de passe').fill(password);
    await page.getByRole('button', { name:'Créer mon compte' }).click();
    await page.getByText('Votre compte a été créé. Connectez-vous pour continuer.').waitFor();
    await page.getByLabel('Adresse e-mail').fill(email);
    await page.getByLabel('Mot de passe').fill(password);
    await page.getByRole('button', { name:'Me connecter' }).click();
    await page.waitForURL('**/signaler');
    if (categoryLabel) {
      await page.getByRole('combobox', { name: 'Catégorie indicative' }).click();
      await page.getByRole('option', { name: categoryLabel, exact: true }).click();
    }
    const description = 'Chaussée endommagée près de la place.';
    await page.getByLabel('Description').fill(description);
    await page.getByRole('button', { name:'Sélectionner le centre de la carte' }).click();
    await page.getByRole('button', { name:'Confirmer l’emplacement' }).click();

    const original = await page.evaluate(async () => {
      const canvas = document.createElement('canvas');
      canvas.width = 4200;
      canvas.height = 3000;
      const context = canvas.getContext('2d');
      const image = context.createImageData(canvas.width, canvas.height);
      let random = 123456;
      for (let offset = 0; offset < image.data.length; offset += 4) {
        random ^= random << 13;
        random ^= random >>> 17;
        random ^= random << 5;
        image.data[offset] = random & 255;
        image.data[offset + 1] = (random >>> 8) & 255;
        image.data[offset + 2] = (random >>> 16) & 255;
        image.data[offset + 3] = 255;
      }
      context.putImageData(image, 0, 0);
      const big = await new Promise(resolve => canvas.toBlob(resolve, 'image/jpeg', 0.99));
      canvas.width = canvas.height = 32;
      const small = await new Promise(resolve => canvas.toBlob(resolve, 'image/png'));
      const transfer = new DataTransfer();
      transfer.items.add(new File([big], 'smartphone.jpg', {type:'image/jpeg'}));
      transfer.items.add(new File([small], 'à-retirer.png', {type:'image/png'}));
      const input = document.querySelector('#photos');
      input.files = transfer.files;
      input.dispatchEvent(new Event('change', { bubbles: true }));
      return big.size;
    });
    assert.ok(original > 5 * 1024 * 1024);
    await page.getByText('Compressée', { exact:true }).waitFor();
    await page.getByRole('button', {name:'Retirer à-retirer.png'}).click();
    await page.getByText('1 / 5 photos').waitFor();
    const posting = page.waitForResponse(r => r.url().endsWith('/api/reports') && r.request().method() === 'POST');
    await page.getByRole('button', {name:'Envoyer le signalement'}).click();
    const posted = await posting;
    assert.equal(posted.status(), 201);
    const report = await posted.json();
    assert.equal(report.description, description);
    assert.equal(report.categoryCode ?? null, categoryCode ?? null);
    assert.ok(Math.abs(report.latitude - 33.5731) < 0.000001);
    assert.ok(Math.abs(report.longitude + 7.5898) < 0.000001);
    assert.equal(report.attachments.length, 1);
    assert.ok(report.attachments[0].sizeBytes <= 5 * 1024 * 1024);
    assert.ok(report.attachments[0].sizeBytes < original);
    await page.getByText('Votre signalement a été enregistré.').waitFor();
    await page.getByRole('link', {name:'Consulter le signalement'}).click();
    await page.waitForURL('**/mes-signalements/' + report.id);
    await page.waitForFunction(() => {
      const photo = document.querySelector('.report-photo');
      return photo?.complete && photo.naturalWidth > 0;
    });
    assert.ok(await page.locator('.report-photo').evaluate(photo => photo.naturalWidth >= 1800));
    const authorized = new URL(report.attachments[0].downloadUrl);
    authorized.search = '';
    assert.equal((await fetch(authorized)).status, 403);
    await page.getByRole('link', {name:'Retour à mes signalements'}).click();
    await page.waitForURL(url => url.pathname === '/mes-signalements');
    await page.getByText(description, {exact:true}).waitFor();
    await page.reload();
    await page.getByText(description, {exact:true}).waitFor();
    await page.getByRole('combobox', {name:'Filtrer par statut'}).click();
    await page.getByRole('option', {name:'Résolu',exact:true}).click();
    await page.getByText('Aucun signalement avec ce statut').waitFor();
    await page.getByRole('button', {name:'Voir tous les statuts'}).click();
    await page.getByText(description, {exact:true}).waitFor();
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
    const reportsList = url => url.pathname === '/api/reports/my';
    await page.route(reportsList, route => route.abort());
    await page.reload();
    await page.getByText('Vérifiez votre connexion, puis réessayez.').waitFor();
    await page.unroute(reportsList);
    await page.getByRole('button', {name:'Réessayer'}).click();
    await page.getByText(description, {exact:true}).waitFor();
    await context.clearCookies();
    await page.goto(root + '/mes-signalements/' + report.id);
    await page.waitForURL(url => url.pathname === '/connexion' && url.searchParams.get('retour') === '/mes-signalements/' + report.id);
  } finally {
    await context.close();
  }
}

async function main() {
  const packageRoot = process.env.CIVICSIGNAL_PLAYWRIGHT_DIR;
  const load = packageRoot ? createRequire(resolve(packageRoot, 'package.json')) : require;
  const { chromium } = load('playwright-core');
  const browser = await chromium.launch({
    executablePath: process.env.CIVICSIGNAL_BROWSER_EXECUTABLE,
    headless: true,
  });
  try {
    await testCitizenReports(browser, {
      root: process.env.CIVICSIGNAL_PORTAL_URL,
      fixtureToken: process.env.CIVICSIGNAL_SMOKE_FIXTURE_TOKEN,
      categoryLabel: process.env.CIVICSIGNAL_SMOKE_CATEGORY_LABEL,
      categoryCode: process.env.CIVICSIGNAL_SMOKE_CATEGORY_CODE,
    });
    console.log('Mobile reports smoke passed: compression, upload, reload, private photos, filtering, retry and session guard.');
  } finally {
    await browser.close();
  }
}

module.exports = { testCitizenReports };
if (require.main === module) {
  main().catch(error => {
    console.error(error.message);
    process.exitCode = 1;
  });
}

const assert = require('node:assert/strict');
const { readFile } = require('node:fs/promises');
const { createRequire } = require('node:module');
const { extname, resolve, sep } = require('node:path');

const origin = 'http://127.0.0.1:19131';
const dist = resolve(__dirname, '../dist/portal/browser');
const tiles = 'https://tile.openstreetmap.org';
const photon = 'https://photon.komoot.io';
const mime = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.png': 'image/png',
  '.svg': 'image/svg+xml', '.webp': 'image/webp', '.woff2': 'font/woff2' };

async function fixture(browser, viewport, mobile = false) {
  const context = await browser.newContext({ viewport, isMobile: mobile, hasTouch: mobile, serviceWorkers: 'block',
    geolocation: { latitude: 33.59, longitude: -7.61 }, permissions: ['geolocation'] });
  const page = await context.newPage();
  const lookups = [];
  const submissions = [];
  await context.route('**/*', async route => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.origin === tiles) return route.abort();
    if (url.origin === photon) {
      const headers = await request.allHeaders();
      assert.equal(headers.authorization, undefined);
      assert.equal(headers.cookie, undefined);
      lookups.push(url);
      const cors = { 'Access-Control-Allow-Origin': origin };
      if (url.pathname === '/reverse' || url.searchParams.get('q') === 'Indisponible') {
        return route.fulfill({ status: 503, headers: cors, json: {} });
      }
      return route.fulfill({ headers: cors, json: { features: [{ geometry: { type: 'Point', coordinates: [-9.14, 38.72] },
        properties: { name: 'Rossio', city: 'Lisbonne', country: 'Portugal' } }] } });
    }
    if (url.origin !== origin) return route.abort();
    switch (url.pathname) {
      case '/api/auth/refresh': return route.fulfill({ json: { accessToken: 'fixture', tokenType: 'Bearer', expiresIn: 900 } });
      case '/api/users/me': return route.fulfill({ json: { id: 'fixture-user', firstName: 'Test', lastName: 'Citoyen',
        enabled: true, roles: ['CITIZEN'] } });
      case '/api/categories': return route.fulfill({ json: [{ code: 'POTHOLE', label: 'Nid-de-poule', active: true }] });
      case '/api/reports': {
        assert.equal(request.method(), 'POST');
        const body = await new Response(request.postDataBuffer(), { headers: { 'Content-Type': request.headers()['content-type'] } }).formData();
        const metadata = JSON.parse(await body.get('report').text());
        submissions.push(metadata);
        assert.equal(body.getAll('photos').length, 1);
        return route.fulfill({ status: 201, json: { ...metadata, id: 'fixture-report', status: 'SUBMITTED' } });
      }
    }
    if (url.pathname.startsWith('/api/')) return route.abort();
    const file = resolve(dist, extname(url.pathname) ? '.' + decodeURIComponent(url.pathname) : 'index.html');
    assert.ok(file.startsWith(dist + sep));
    try {
      return route.fulfill({ body: await readFile(file), contentType: mime[extname(file)] ?? 'application/octet-stream' });
    } catch (error) {
      if (error.code !== 'ENOENT') throw error;
      return route.fulfill({ status: 404 });
    }
  });
  return { page, context, lookups, submissions };
}

async function mobile(browser, width) {
  const { page, context, lookups, submissions } = await fixture(browser, { width, height: 844 }, true);
  try {
    await page.goto(origin + '/signaler');
    const map = page.getByRole('region', { name: 'Carte de sélection de l’emplacement' });
    await page.getByRole('button', { name: 'Ma position', exact: true }).tap();
    await page.getByText('33.59000, -7.61000').waitFor();
    await map.tap({ position: { x: 90, y: 220 } });
    await page.waitForFunction(() => document.querySelector('.coordinates span')?.textContent !== '33.59000, -7.61000');
    await page.getByRole('searchbox').fill('Rossio');
    assert.equal(lookups.length, 0);
    await page.getByRole('searchbox').press('Enter');
    await page.getByRole('button', { name: 'Rossio, Lisbonne, Portugal' }).tap();
    assert.equal(lookups[0].searchParams.get('lang'), 'fr');
    assert.equal(lookups[0].searchParams.has('bbox'), false);
    await page.getByText('38.72000, -9.14000').waitFor();
    await page.getByRole('button', { name: 'Trouver l’adresse' }).tap();
    await page.getByText('Adresse indisponible.', { exact: false }).waitFor();
    await page.getByLabel('Adresse indicative').fill('Repère corrigé par le citoyen');
    await page.getByRole('combobox', { name: 'Catégorie indicative' }).click();
    await page.getByRole('option', { name: 'Nid-de-poule' }).click();
    await page.getByLabel('Description').fill('Fissure observée près de la place.');
    await page.locator('#photos').evaluate(async input => {
      const canvas = document.createElement('canvas');
      canvas.width = canvas.height = 64;
      const file = await new Promise(resolve => canvas.toBlob(resolve, 'image/png'));
      const transfer = new DataTransfer();
      transfer.items.add(new File([file], 'map-test.png', { type: 'image/png' }));
      input.files = transfer.files;
      input.dispatchEvent(new Event('change', { bubbles: true }));
    });
    await page.getByText('1 / 5 photos').waitFor();
    await page.getByRole('button', { name: 'Envoyer le signalement' }).click();
    await page.getByText('Confirmez un emplacement valide', { exact: false }).waitFor();
    assert.equal(submissions.length, 0);
    await page.getByRole('button', { name: 'Confirmer l’emplacement' }).tap();
    await page.getByText('Confirmez un emplacement valide', { exact: false }).waitFor({ state: 'hidden' });
    if (process.env.CIVICSIGNAL_MAP_SCREENSHOTS) {
      await page.screenshot({ path: resolve(process.env.CIVICSIGNAL_MAP_SCREENSHOTS, `citizen-map-${width}.png`), fullPage: true });
    }
    await page.getByRole('button', { name: 'Envoyer le signalement' }).tap();
    await page.getByText('Votre signalement a été enregistré.', { exact: false }).waitFor();
    assert.deepEqual(submissions, [{ description: 'Fissure observée près de la place.', latitude: 38.72, longitude: -9.14,
      categoryCode: 'POTHOLE' }]);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    console.log(`Mobile ${width}px passed touch selection, geolocation, search, reverse failure, confirmation and multipart coordinates.`);
  } finally { await context.close(); }
}

async function desktop(browser) {
  const { page, context } = await fixture(browser, { width: 1280, height: 900 });
  try {
    await page.addInitScript(() => Object.defineProperty(navigator, 'geolocation', {
      configurable: true, value: { getCurrentPosition: (_success, error) => error({ code: 1 }) },
    }));
    await page.goto(origin + '/signaler');
    await page.getByRole('button', { name: 'Ma position', exact: true }).click();
    await page.getByText('L’accès à votre position a été refusé.', { exact: false }).waitFor();
    await page.getByRole('searchbox').fill('Indisponible');
    await page.getByRole('button', { name: 'Rechercher', exact: true }).click();
    await page.getByText('Recherche indisponible.', { exact: false }).waitFor();
    const map = page.getByRole('region', { name: 'Carte de sélection de l’emplacement' });
    await map.focus();
    await map.press('ArrowRight');
    await page.waitForFunction(() => !document.querySelector('.leaflet-pan-anim'));
    const select = page.getByRole('button', { name: 'Sélectionner le centre de la carte' });
    await select.press('Enter');
    const original = await page.locator('.coordinates span').textContent();
    const marker = page.locator('.incident-pin');
    await marker.scrollIntoViewIfNeeded();
    const box = await marker.boundingBox();
    assert.ok(box && box.width >= 32);
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    await page.mouse.down();
    await page.mouse.move(box.x + box.width / 2 + 50, box.y + box.height / 2 - 30, { steps: 8 });
    await page.mouse.up();
    await page.waitForFunction(previous => document.querySelector('.coordinates span')?.textContent !== previous, original);
    await page.getByRole('button', { name: 'Recentrer la carte' }).click();
    await page.getByRole('button', { name: 'Confirmer l’emplacement' }).press('Enter');
    await page.getByText('Emplacement confirmé', { exact: true }).waitFor();
    if (process.env.CIVICSIGNAL_MAP_SCREENSHOTS) {
      await page.screenshot({ path: resolve(process.env.CIVICSIGNAL_MAP_SCREENSHOTS, 'citizen-map-desktop.png'), fullPage: true });
    }
    console.log('Desktop passed denied permission, provider failure, keyboard map selection, marker drag and confirmation.');
  } finally { await context.close(); }
}

async function main() {
  const [playwrightPath, executablePath] = process.argv.slice(2);
  assert.ok(playwrightPath && executablePath, 'Supply an existing Playwright package directory and Chromium executable.');
  const { chromium } = createRequire(resolve(playwrightPath, 'package.json'))('playwright-core');
  const browser = await chromium.launch({ executablePath, headless: true });
  try {
    await desktop(browser);
    for (const width of [320, 390]) await mobile(browser, width);
  } finally { await browser.close(); }
}

if (require.main === module) main().catch(error => { console.error(error); process.exitCode = 1; });

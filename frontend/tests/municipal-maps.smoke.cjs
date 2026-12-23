const assert = require('node:assert/strict');
const { readFile } = require('node:fs/promises');
const { createRequire } = require('node:module');
const { extname, resolve, sep } = require('node:path');

const origin = 'http://127.0.0.1:19132';
const dist = resolve(__dirname, '../dist/dashboard/browser');
const mime = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.woff2': 'font/woff2' };
const road = { reportId: '00000000-0000-4000-8000-000000000001', latitude: 33.5731, longitude: -7.5898,
  status: 'ASSIGNED', categoryCode: 'POTHOLE', priority: 'P2' };
const nearby = { ...road, reportId: '00000000-0000-4000-8000-000000000002', categoryCode: 'WASTE', status: 'IN_PROGRESS' };
const pageOf = items => ({ items, page: 0, size: 100, totalItems: items.length, totalPages: items.length ? 1 : 0 });

async function fixture(browser, role, width, touch = false) {
  const context = await browser.newContext({ viewport: { width, height: 870 }, isMobile: touch, hasTouch: touch, serviceWorkers: 'block' });
  const mapQueries = [];
  let tileRequests = 0;
  await context.route('**/*', async route => {
    const req = route.request(), url = new URL(req.url());
    if (url.origin === 'https://tile.openstreetmap.org') { tileRequests++; return route.abort(); }
    if (url.origin === 'https://photon.komoot.io') {
      const headers = await req.allHeaders();
      assert.equal(headers.authorization, undefined);
      assert.equal(headers.cookie, undefined);
      return route.fulfill({ headers: { 'Access-Control-Allow-Origin': origin }, json: { features: [{
        geometry: { type: 'Point', coordinates: [road.longitude, road.latitude] }, properties: { name: 'Rue de test', city: 'Casablanca' },
      }] } });
    }
    if (url.origin !== origin) return route.abort();
    switch (url.pathname) {
      case '/api/auth/refresh': return route.fulfill({ json: { accessToken: 'fixture-token' } });
      case '/api/users/me': return route.fulfill({ json: { id: 'fixture-staff', enabled: true, firstName: 'Test', lastName: 'Municipal', roles: [role] } });
      case '/api/categories': return route.fulfill({ json: [{ code: 'POTHOLE', label: 'Nid-de-poule', active: true }] });
      case '/api/departments':
        assert.notEqual(role, 'AGENT');
        return route.fulfill({ json: pageOf([{ id: 'dept-demo', name: 'Voirie', active: true }]) });
      case '/api/reports/map': {
        assert.equal(req.headers().authorization, 'Bearer fixture-token');
        mapQueries.push(url.searchParams);
        assert.ok(['west','south','east','north'].every(key => Number.isFinite(Number(url.searchParams.get(key))) && url.searchParams.has(key)));
        const result = url.searchParams.has('categoryCode') || role === 'AGENT' ? [road] : [road, nearby];
        return route.fulfill({ json: result });
      }
      case '/api/workflow/cases': return route.fulfill({ json: pageOf([{ detail: { id: 'case-a', reportId: road.reportId,
        categoryCode: 'POTHOLE', status: 'ASSIGNED', priority: 'P2' }, createdAt: '2026-12-15T09:00:00Z' }]) });
      case '/api/reports/' + road.reportId: return route.fulfill({ json: { description: 'Nid-de-poule synthétique', ...road, attachments: [] } });
      case '/api/workflow/cases/case-a/comments': return route.fulfill({ json: pageOf([]) });
      case '/api/workflow/cases/case-a/duplicates': return route.fulfill({ json: { candidates: [] } });
    }
    if (url.pathname.startsWith('/api/')) return route.abort();
    const file = resolve(dist, extname(url.pathname) ? '.' + decodeURIComponent(url.pathname) : 'index.html');
    assert.ok(file.startsWith(dist + sep));
    try { return route.fulfill({ body: await readFile(file), contentType: mime[extname(file)] ?? 'application/octet-stream' }); }
    catch (error) { if (error.code !== 'ENOENT') throw error; return route.fulfill({ status: 404 }); }
  });
  return { context, page: await context.newPage(), mapQueries, tileRequests: () => tileRequests };
}

async function manager(browser) {
  const { context, page, mapQueries, tileRequests } = await fixture(browser, 'MANAGER', 1280);
  try {
    await page.goto(origin + '/carte');
    await page.getByRole('heading', { name: 'Carte des signalements' }).waitFor();
    await page.getByText('Fond de carte indisponible.', { exact: false }).waitFor();
    assert.ok(tileRequests() > 0);
    await page.getByLabel('2 signalements regroupés').click();
    await page.getByRole('heading', { name: 'Signalements regroupés' }).waitFor();
    await page.getByRole('button', { name: /Nid-de-poule · Affecté/ }).click();
    await page.getByRole('heading', { name: 'Aperçu du signalement' }).waitFor();
    await page.getByRole('button', { name: 'Rechercher l’adresse' }).click();
    await page.getByText('Rue de test, Casablanca', { exact: true }).waitFor();
    const query = page.getByRole('searchbox');
    await query.fill('Rue de test');
    await query.press('Enter');
    await page.getByRole('button', { name: 'Rue de test, Casablanca' }).click();
    await page.getByLabel('Catégorie', { exact: true }).selectOption('POTHOLE');
    await page.getByLabel('Statut', { exact: true }).selectOption('ASSIGNED');
    await page.getByLabel('Priorité', { exact: true }).selectOption('P2');
    await page.getByLabel('Service', { exact: true }).selectOption('dept-demo');
    await page.getByLabel('Du', { exact: true }).fill('2026-12-01');
    await page.getByLabel('Au', { exact: true }).fill('2026-12-24');
    const response = page.waitForResponse(r => r.url().includes('/api/reports/map?') && new URL(r.url()).searchParams.has('departmentId'));
    await page.getByRole('button', { name: 'Appliquer' }).click();
    await response;
    const filtered = mapQueries.find(p => p.has('departmentId'));
    for (const [key, value] of Object.entries({ categoryCode: 'POTHOLE', status: 'ASSIGNED', priority: 'P2', departmentId: 'dept-demo',
      from: '2026-12-01', to: '2026-12-24' })) assert.equal(filtered.get(key), value);
    await page.getByLabel('Voirie · Affecté').click();
    await page.getByRole('link', { name: 'Ouvrir le dossier' }).click();
    await page.getByRole('region', { name: 'Carte de l’emplacement du signalement' }).waitFor();
    assert.equal(await page.getByRole('link', { name: /Ouvrir l’itinéraire/ }).count(), 0);
    console.log('Desktop manager passed clustering, explicit lookup and search, six filters, preview, and detail map.');
  } finally { await context.close(); }
}

async function mobile(browser, width) {
  const { context, page, mapQueries } = await fixture(browser, 'AGENT', width, true);
  try {
    await page.goto(origin + '/carte');
    await page.getByRole('heading', { name: 'Carte des signalements' }).waitFor();
    assert.equal(await page.getByLabel('Service', { exact: true }).count(), 0);
    await page.getByLabel('Voirie · Affecté').tap();
    assert.ok(mapQueries.length && mapQueries.every(q => !q.has('departmentId')));
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
    if (process.env.CIVICSIGNAL_MAP_SCREENSHOTS) await page.screenshot({ path: resolve(process.env.CIVICSIGNAL_MAP_SCREENSHOTS,
      `municipal-map-agent-${width}.png`), fullPage: true });
    await page.getByRole('link', { name: 'Ouvrir le dossier' }).tap();
    await page.getByRole('region', { name: 'Carte de l’emplacement du signalement' }).waitFor();
    const link = page.getByRole('link', { name: /Ouvrir l’itinéraire/ });
    const url = new URL(await link.getAttribute('href'));
    assert.equal(url.searchParams.get('destination'), '33.5731,-7.5898');
    assert.equal(await link.getAttribute('target'), '_blank');
    assert.equal(await link.getAttribute('rel'), 'noopener noreferrer');
    console.log(`Mobile agent ${width}px passed scoped map, touch preview and itinerary link.`);
  } finally { await context.close(); }
}

async function main() {
  const [playwrightPath, executablePath] = process.argv.slice(2);
  assert.ok(playwrightPath && executablePath, 'Supply the Playwright package directory and Chromium executable.');
  const { chromium } = createRequire(resolve(playwrightPath, 'package.json'))('playwright-core');
  const browser = await chromium.launch({ executablePath, headless: true });
  try { await manager(browser); for (const width of [320, 390]) await mobile(browser, width); }
  finally { await browser.close(); }
}

if (require.main === module) main().catch(error => { console.error(error); process.exitCode = 1; });

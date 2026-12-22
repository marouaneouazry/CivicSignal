const assert = require('node:assert/strict');
const { randomUUID } = require('node:crypto');
const { readFileSync } = require('node:fs');
const { createRequire } = require('node:module');
const { join } = require('node:path');

const fixture = JSON.parse(readFileSync(0, 'utf8'));
const [portal, dashboard] = fixture.origins;
const storage = 'http://127.0.0.1:' + fixture.minioPort;
const privateComment = 'Commentaire municipal confidentiel de la répétition';
const publicNote = 'Chaussée réparée lors de la répétition';

async function assertFixture() {
  for (const origin of [...fixture.origins, storage]) {
    const url = new URL(origin);
    assert.equal(url.origin, origin);
    assert.equal(url.protocol, 'http:');
    assert.equal(url.hostname, '127.0.0.1');
    assert.ok(Number(url.port) > 9001);
  }
  for (const origin of fixture.origins) {
    const response = await fetch(origin + '/_civicsignal-smoke-fixture',
      { redirect: 'error', signal: AbortSignal.timeout(5000) });
    assert.ok(response.ok);
    assert.equal(await response.text(), fixture.marker);
  }
}

async function pageFor(browser, origin, mobile = false) {
  const context = await browser.newContext({
    viewport: mobile ? { width: 390, height: 844 } : { width: 1280, height: 900 },
    isMobile: mobile,
  });
  await context.route('**/*', route => [origin, storage].includes(new URL(route.request().url()).origin)
    ? route.continue() : route.abort());
  return context.newPage();
}

async function login(page, email, staff) {
  await page.getByLabel('Adresse e-mail').fill(email);
  await page.getByLabel('Mot de passe').fill(fixture.password);
  const response = page.waitForResponse(r => r.url().endsWith('/api/auth/login') && r.request().method() === 'POST');
  await page.getByRole('button', { name: staff ? 'Se connecter' : 'Me connecter' }).click();
  const result = await response;
  assert.equal(result.status(), 200);
  return (await result.json()).accessToken;
}

async function respondTo(page, suffix, button, status, method = 'POST') {
  const response = page.waitForResponse(r => r.url().endsWith(suffix) && r.request().method() === method);
  await page.getByRole('button', { name: button, exact: true }).click();
  const result = await response;
  assert.equal(result.status(), status, suffix);
  return result;
}

async function openManualReview(page, suffix) {
  for (let attempt = 0; attempt < 4; attempt++) {
    const pending = page.waitForResponse(r => r.url().endsWith(suffix) && r.request().method() === 'POST');
    await page.getByRole('button', { name: 'Ouvrir la revue manuelle', exact: true }).click();
    const response = await pending;
    if (response.status() === 200) return;
    assert.equal(response.status(), 409);
    assert.equal((await response.json()).code, 'ANALYSIS_TIMEOUT_NOT_ELAPSED');
    await new Promise(resolve => setTimeout(resolve, 500));
  }
  throw new Error('Disposable manual review did not become available');
}

async function submit(page) {
  await page.goto(portal + '/signaler');
  await page.getByRole('link', { name: 'Créer un compte citoyen' }).click();
  const email = randomUUID() + '@example.test';
  await page.getByLabel('Prénom', { exact: true }).fill('Camille');
  await page.getByLabel('Nom', { exact: true }).fill('Fixture');
  await page.getByLabel('Adresse e-mail').fill(email);
  await page.getByLabel('Mot de passe').fill(fixture.password);
  await page.getByRole('button', { name: 'Créer mon compte' }).click();
  await page.getByText('Votre compte a été créé. Connectez-vous pour continuer.').waitFor();
  const token = await login(page, email, false);
  await page.waitForURL('**/signaler');
  await page.getByLabel('Description').fill('Nid-de-poule de la répétition isolée');
  await page.getByRole('button', { name: 'Sélectionner le centre de la carte' }).click();
  await page.getByRole('button', { name: 'Confirmer l’emplacement' }).click();
  await page.locator('#photos').evaluate(async input => {
    const canvas = document.createElement('canvas');
    canvas.width = canvas.height = 128;
    const painter = canvas.getContext('2d');
    painter.fillStyle = '#1e4758';
    painter.fillRect(0, 0, 128, 128);
    const blob = await new Promise(resolve => canvas.toBlob(resolve, 'image/png'));
    const transfer = new DataTransfer();
    transfer.items.add(new File([blob], 'fixture.png', { type: 'image/png' }));
    input.files = transfer.files;
    input.dispatchEvent(new Event('change', { bubbles: true }));
  });
  await page.getByText('1 / 5 photos').waitFor();
  const report = await (await respondTo(page, '/api/reports', 'Envoyer le signalement', 201)).json();
  await page.getByRole('link', { name: 'Consulter le signalement' }).click();
  await page.waitForURL('**/mes-signalements/' + report.id);
  await page.waitForFunction(() => document.querySelector('.report-photo')?.naturalWidth > 0);
  return { report, token };
}

async function api(origin, path, token) {
  return fetch(origin + '/api' + path, {
    headers: { Authorization: 'Bearer ' + token }, redirect: 'error', signal: AbortSignal.timeout(5000),
  });
}

async function findCase(report, token) {
  for (let attempt = 0; attempt < 35; attempt++) {
    const response = await api(dashboard, '/workflow/cases?reportId=' + report, token);
    if (response.ok) {
      const result = await response.json();
      if (result.id) return result.id;
    }
    await new Promise(resolve => setTimeout(resolve, 500));
  }
  throw new Error('Workflow case did not appear');
}

async function inbox(browser, user) {
  const page = await pageFor(browser, dashboard);
  await page.goto(dashboard + '/connexion');
  const token = await login(page, user.email, true);
  await page.waitForURL(dashboard + '/');
  await page.goto(dashboard + '/notifications');
  await page.getByText('Aucune notification.', { exact: true }).waitFor();
  await page.getByText('Connexion temps réel en attente.').waitFor({ state: 'hidden' });
  return { page, token };
}

async function main() {
  await assertFixture();
  const load = createRequire(join(fixture.playwright, 'package.json'));
  const browser = await load('playwright-core').chromium.launch({ executablePath: fixture.browser, headless: true });
  try {
    const citizen = await pageFor(browser, portal, true);
    const { report, token: citizenToken } = await submit(citizen);
    const signed = new URL(report.attachments[0].downloadUrl);
    assert.equal(signed.origin, storage);
    assert.equal((await fetch(signed)).status, 200);
    signed.search = '';
    assert.equal((await fetch(signed)).status, 403);
    console.log('Citizen submitted a real report and rendered a private signed photo.');

    const manager = await pageFor(browser, dashboard);
    await manager.goto(dashboard + '/connexion');
    const managerToken = await login(manager, fixture.users.manager.email, true);
    await manager.waitForURL(dashboard + '/');
    const caseId = await findCase(report.id, managerToken);
    const detail = '/signalements/' + report.id;
    await manager.goto(dashboard + detail);
    await manager.waitForFunction(() => document.querySelector('dashboard-report-photos img')?.naturalWidth > 0);
    await manager.getByRole('button', { name: /Agrandir/ }).click();
    await manager.getByRole('dialog').waitFor();
    await manager.keyboard.press('Escape');
    const base = '/api/workflow/cases/' + caseId;
    await openManualReview(manager, base + '/manual-review');
    const validation = manager.locator('article').filter({ has: manager.getByRole('heading', { name: 'Validation', exact: true }) });
    await validation.locator('label').filter({ hasText: /^Catégorie/ }).locator('select').selectOption('POTHOLE');
    await validation.locator('label').filter({ hasText: /^Gravité/ }).locator('select').selectOption('HIGH');
    await respondTo(manager, base + '/validate', 'Valider', 200, 'PUT');
    await manager.locator('textarea[name="comment"]').fill(privateComment);
    await respondTo(manager, base + '/comments', 'Ajouter un commentaire', 201);
    await manager.getByText(privateComment, { exact: true }).waitFor();

    const [agent, outsider] = await Promise.all([
      inbox(browser, fixture.users.agent), inbox(browser, fixture.users.outsider),
    ]);
    const streamUpdate = agent.page.waitForResponse(r => new URL(r.url()).pathname === '/api/notifications' && r.ok());
    const assignment = manager.locator('article').filter({ has: manager.getByRole('heading', { name: 'Affecter un agent' }) });
    await assignment.locator('label').filter({ hasText: /^Service/ }).locator('select').selectOption(fixture.department);
    await assignment.getByRole('radio', { name: 'Synthetic agent', exact: true }).check();
    await respondTo(manager, base + '/assign', 'Enregistrer l’affectation', 201);
    await streamUpdate;
    await agent.page.getByText('Nouvelle intervention', { exact: true }).waitFor();
    const received = await (await api(dashboard, '/notifications', agent.token)).json();
    assert.equal(received.items.length, 1);
    assert.equal((await api(dashboard, '/reports/' + report.id, outsider.token)).status, 403);
    assert.equal((await (await api(dashboard, '/notifications', outsider.token)).json()).items.length, 0);
    assert.equal((await fetch(dashboard + '/api/notifications/stream', {
      headers: { Authorization: 'Bearer ' + outsider.token, 'Last-Event-ID': received.items[0].id },
      signal: AbortSignal.timeout(5000),
    })).status, 409);
    console.log('Assignment reached only the assigned agent and refreshed the inbox over live SSE.');

    await agent.page.goto(dashboard + detail);
    await agent.page.waitForFunction(() => document.querySelector('dashboard-report-photos img')?.naturalWidth > 0);
    await respondTo(agent.page, base + '/status', 'Commencer', 200, 'PUT');
    await agent.page.locator('article').filter({ has: agent.page.getByRole('heading', { name: 'Intervention' }) })
      .locator('textarea').fill(publicNote);
    await respondTo(agent.page, base + '/status', 'Résoudre', 200, 'PUT');
    for (let attempt = 0; attempt < 25; attempt++) {
      const response = citizen.waitForResponse(r => r.url().endsWith('/api/reports/' + report.id) && r.ok());
      await citizen.getByRole('button', { name: 'Actualiser le signalement' }).click();
      if ((await (await response).json()).status === 'RESOLVED') break;
      await new Promise(resolve => setTimeout(resolve, 400));
    }
    await citizen.locator('.report-card-meta .pill').getByText('Résolu', { exact: true }).waitFor();
    await citizen.getByText(publicNote, { exact: true }).waitFor();
    assert.equal(await citizen.getByText(privateComment, { exact: true }).count(), 0);
    assert.equal(await citizen.getByText(fixture.users.agent.id, { exact: true }).count(), 0);
    let ownerNotice = false;
    for (let attempt = 0; attempt < 25 && !ownerNotice; attempt++) {
      const ownerInbox = await (await api(portal, '/notifications', citizenToken)).json();
      ownerNotice = ownerInbox.items.some(item => item.message === 'Nouveau statut : Résolu');
      if (!ownerNotice) await new Promise(resolve => setTimeout(resolve, 400));
    }
    assert.ok(ownerNotice, 'The owner should receive the resolution notification');

    const otherCitizen = await pageFor(browser, portal);
    await otherCitizen.goto(portal + '/connexion');
    const otherToken = await login(otherCitizen, fixture.users.citizen2.email, false);
    assert.equal((await api(portal, '/reports/' + report.id, otherToken)).status, 404);
    assert.equal((await (await api(portal, '/notifications', otherToken)).json()).items.length, 0);
    console.log('Agent resolved the report. Citizen history shows only the public note and rejects cross-citizen access.');
  } catch (error) {
    for (const [index, context] of browser.contexts().entries()) {
      await context.pages()[0]?.screenshot({ path: 'browser-failure-' + index + '.png', timeout: 3000 }).catch(() => {});
    }
    throw error;
  } finally {
    await browser.close();
  }
}

if (require.main === module) {
  main().catch(error => {
    console.error(error.stack);
    process.exitCode = 1;
  });
}

module.exports = { fixture, assertFixture, pageFor, login, respondTo, openManualReview, submit, api, findCase };

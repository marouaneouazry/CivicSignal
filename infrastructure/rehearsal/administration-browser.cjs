const assert = require('node:assert/strict');
const { randomUUID } = require('node:crypto');
const { createRequire } = require('node:module');
const { join } = require('node:path');
const { fixture, assertFixture, pageFor, login, respondTo, openManualReview, submit, api, findCase } = require('./projection-browser.cjs');

const [portal, dashboard] = fixture.origins;
const departName = 'Voirie municipale';
const agentName = 'Élodie Intervention';

async function staffPage(browser, email) {
  const page = await pageFor(browser, dashboard, true);
  await page.goto(dashboard + '/connexion');
  const token = await login(page, email, true);
  await page.waitForURL(dashboard + '/');
  return { page, token };
}

async function setFault(state) {
  const relay = new URL(fixture.relay);
  assert.equal(relay.hostname, '127.0.0.1');
  assert.ok(Number(relay.port) > 9001);
  const response = await fetch(relay + 'fixture-fault', {
    method: 'PUT', body: state, headers: { 'X-Fixture-Marker': fixture.marker },
    redirect: 'error', signal: AbortSignal.timeout(5000),
  });
  assert.equal(response.status, 204);
}

async function setUpInvite(admin, browser, role, firstName, lastName, exerciseReissue = false) {
  const email = randomUUID() + '@example.test';
  await admin.getByRole('link', { name: 'Invitations', exact: true }).click();
  await admin.getByLabel('Adresse e-mail du personnel').fill(email);
  await admin.getByLabel('Rôle invité').selectOption(role);
  const invite = await (await respondTo(admin, '/api/users/invitations', 'Créer l’invitation', 201)).json();
  let token = invite.token;
  const invitee = await pageFor(browser, dashboard, true);
  await invitee.goto(dashboard + '/connexion');
  await invitee.getByRole('link', { name: 'J’ai reçu une invitation' }).click();
  const redeem = async (value, status) => {
    try {
      await invitee.getByLabel('Code d’invitation', { exact: true }).fill(value);
    } catch {
      throw new Error('The invitation code input was unavailable');
    }
    await invitee.getByLabel('Prénom', { exact: true }).fill(firstName);
    await invitee.getByLabel('Nom', { exact: true }).fill(lastName);
    await invitee.getByLabel('Mot de passe', { exact: true }).fill(fixture.password);
    await invitee.getByLabel('Confirmer le mot de passe').fill(fixture.password);
    await respondTo(invitee, '/api/auth/invitations/accept', 'Accepter l’invitation', status);
  };
  if (exerciseReissue) {
    const row = admin.getByRole('listitem').filter({ hasText: email });
    const revoke = admin.waitForResponse(r => r.url().endsWith('/api/users/invitations/' + invite.invitation.id)
      && r.request().method() === 'DELETE');
    await row.getByRole('button', { name: 'Révoquer' }).click();
    assert.equal((await revoke).status(), 204);
    await redeem(token, 400);
    await invitee.getByRole('alert').getByText(/invalide, expirée ou déjà utilisée/).waitFor();
    const reissue = admin.waitForResponse(r => r.url().endsWith('/reissue') && r.request().method() === 'POST');
    await row.getByRole('button', { name: 'Réémettre' }).click();
    const result = await reissue;
    assert.equal(result.status(), 200);
    token = (await result.json()).token;
  }
  assert.equal(await admin.getByLabel('Code d’invitation à transmettre').inputValue() === token, true);
  await redeem(token, 204);
  await invitee.getByText('Invitation acceptée.', { exact: false }).waitFor();
  for (const page of [admin, invitee]) {
    assert.ok(!page.url().includes(token));
    assert.equal(await page.evaluate(secret => [localStorage, sessionStorage].some(storage =>
      Object.values(storage).some(value => value.includes(secret))), token), false);
  }
  await invitee.context().close();
  return email;
}

async function setupStaff(admin, email, department, testUnavailable) {
  await admin.getByRole('link', { name: 'Personnel', exact: true }).click();
  const row = admin.getByRole('listitem').filter({ hasText: email });
  await row.getByRole('button', { name: 'Gérer' }).click();
  await admin.getByLabel('Service du compte').selectOption(department);
  if (testUnavailable) {
    await setFault('reserve');
    await respondTo(admin, '/department', 'Enregistrer le service', 503, 'PUT');
    await admin.getByRole('alert').getByText(/service est indisponible/).waitFor();
    assert.equal(await admin.getByRole('button', { name: 'Activer le compte' }).isEnabled(), false);
    await setFault('none');
  }
  const saved = await (await respondTo(admin, '/department', 'Enregistrer le service', 200, 'PUT')).json();
  return saved.id;
}

async function main() {
  await assertFixture();
  const load = createRequire(join(fixture.playwright, 'package.json'));
  const browser = await load('playwright-core').chromium.launch({ executablePath: fixture.browser, headless: true });
  try {
    const { page: admin, token: adminToken } = await staffPage(browser, fixture.administrator);
    await admin.getByRole('link', { name: 'Administration', exact: true }).click();
    await admin.getByLabel('Nom', { exact: true }).fill(departName);
    const department = (await (await respondTo(admin, '/api/departments', 'Enregistrer', 201)).json()).id;
    await admin.getByRole('link', { name: 'Catégories', exact: true }).click();
    const initial = await (await respondTo(admin, '/api/categories/import', 'Importer le catalogue initial', 200)).json();
    assert.equal(initial.created, 3);
    const waste = admin.getByRole('listitem').filter({ hasText: 'WASTE' });
    await waste.getByRole('button', { name: 'Modifier' }).click();
    await admin.getByLabel('Nom', { exact: true }).fill('Collecte des déchets');
    await admin.getByRole('checkbox', { name: 'Actif' }).uncheck();
    const categorySaved = admin.waitForResponse(r => /\/api\/categories\/[a-f0-9-]+$/.test(r.url()) && r.request().method() === 'PUT');
    await admin.getByRole('button', { name: 'Enregistrer', exact: true }).click();
    assert.equal((await categorySaved).status(), 200);
    const repeated = await (await respondTo(admin, '/api/categories/import', 'Importer le catalogue initial', 200)).json();
    assert.equal(repeated.existing, 3);
    await waste.getByText('Collecte des déchets').waitFor();
    await waste.getByText('Inactif', { exact: true }).waitFor();
    const managerEmail = await setUpInvite(admin, browser, 'MANAGER', 'Samir', 'Responsable');
    const managerId = await setupStaff(admin, managerEmail, department, false);
    await respondTo(admin, '/api/users/' + managerId, 'Activer le compte', 200, 'PUT');
    const manager = await staffPage(browser, managerEmail);
    await manager.page.goto(dashboard + '/administration/personnel');
    await manager.page.waitForURL(dashboard + '/');
    assert.equal(await manager.page.getByRole('link', { name: 'Administration' }).count(), 0);
    assert.equal((await api(dashboard, '/users', manager.token)).status, 403);
    assert.equal((await api(dashboard, '/categories/admin', manager.token)).status, 403);

    const agentEmail = await setUpInvite(admin, browser, 'AGENT', 'Élodie', 'Intervention', true);
    const agentId = await setupStaff(admin, agentEmail, department, true);
    await admin.getByLabel('Téléphone').fill('0600000000');
    const profile = await (await respondTo(admin, '/api/users/' + agentId, 'Enregistrer le profil', 200, 'PUT')).json();
    assert.equal(profile.phone, '0600000000');
    await admin.getByLabel('Rôle du compte').selectOption('MANAGER');
    const role = await (await respondTo(admin, '/roles', 'Modifier le rôle', 200, 'PUT')).json();
    assert.deepEqual(role.roles, ['MANAGER']);
    await admin.getByLabel('Rôle du compte').selectOption('AGENT');
    await respondTo(admin, '/roles', 'Modifier le rôle', 200, 'PUT');
    await setFault('outcome');
    await respondTo(admin, '/api/users/' + agentId, 'Activer le compte', 200, 'PUT');
    const candidates = '/departments/' + department + '/eligible-agents';
    assert.equal((await (await api(dashboard, candidates, manager.token)).json()).totalItems, 0);
    await setFault('none');
    let directoryReady = false;
    for (let attempt = 0; attempt < 45; attempt++) {
      const response = await api(dashboard, candidates, manager.token);
      if (response.ok && (await response.json()).items.some(item => item.id === agentId)) {
        directoryReady = true;
        break;
      }
      await new Promise(resolve => setTimeout(resolve, 1000));
    }
    assert.equal(directoryReady, true, 'Committed Auth operation released by durable retry');
    console.log('Admin bootstrap, catalog import, invitations, role denial and real reservation recovery passed.');

    const citizen = await pageFor(browser, portal, true);
    const { report, token: citizenToken } = await submit(citizen);
    assert.equal((await api(dashboard, candidates, citizenToken)).status, 403);
    const caseId = await findCase(report.id, manager.token);
    const detail = dashboard + '/signalements/' + report.id;
    const casePath = '/api/workflow/cases/' + caseId;
    await manager.page.goto(detail);
    await openManualReview(manager.page, casePath + '/manual-review');
    const validation = manager.page.locator('article').filter({
      has: manager.page.getByRole('heading', { name: 'Validation', exact: true }),
    });
    await validation.locator('label').filter({ hasText: /^Catégorie/ }).locator('select').selectOption('POTHOLE');
    await validation.locator('label').filter({ hasText: /^Gravité/ }).locator('select').selectOption('HIGH');
    await respondTo(manager.page, casePath + '/validate', 'Valider', 200, 'PUT');
    const assignment = manager.page.locator('article').filter({
      has: manager.page.getByRole('heading', { name: 'Affecter un agent', exact: true }),
    });
    await assignment.locator('label').filter({ hasText: /^Service/ }).locator('select').selectOption(department);
    await assignment.getByLabel('Rechercher un agent').fill('elodie');
    await assignment.getByRole('button', { name: 'Rechercher', exact: true }).click();
    await assignment.getByRole('radio', { name: agentName }).check();
    await respondTo(manager.page, casePath + '/assign', 'Enregistrer l’affectation', 201);
    await admin.getByRole('link', { name: 'Services', exact: true }).click();
    await admin.getByRole('listitem').filter({ hasText: departName }).getByRole('button', { name: 'Modifier' }).click();
    await admin.getByRole('checkbox', { name: 'Actif' }).uncheck();
    await respondTo(admin, '/api/departments/' + department, 'Enregistrer', 409, 'PUT');
    await admin.getByRole('alert').getByText(/interventions sont encore affectées/).waitFor();
    const agent = await staffPage(browser, agentEmail);
    assert.equal((await api(dashboard, candidates, agent.token)).status, 403);
    assert.equal((await api(dashboard, '/internal/auth/eligibility/' + randomUUID(), adminToken)).status, 403);
    await agent.page.goto(detail);
    await respondTo(agent.page, casePath + '/status', 'Commencer', 200, 'PUT');
    const resolved = await (await respondTo(agent.page, casePath + '/status', 'Résoudre', 200, 'PUT')).json();
    assert.equal(resolved.status, 'RESOLVED');
    await respondTo(admin, '/api/departments/' + department, 'Enregistrer', 200, 'PUT');
    await admin.getByRole('checkbox', { name: 'Actif' }).check();
    await admin.getByLabel('Description', { exact: true }).fill('Service de la chaussée');
    const restored = await (await respondTo(admin, '/api/departments/' + department, 'Enregistrer', 200, 'PUT')).json();
    assert.equal(restored.description, 'Service de la chaussée');
    console.log('Mobile assignment, conflict handling, intervention and department reactivation passed.');
  } finally {
    await browser.close();
  }
}

main().catch(error => {
  console.error(error.stack);
  process.exitCode = 1;
});

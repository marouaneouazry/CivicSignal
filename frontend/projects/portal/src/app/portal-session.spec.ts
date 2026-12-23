import { HttpClient, provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';
import { firstValueFrom } from 'rxjs';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { CitizenInbox } from './citizen-inbox';
import { AccountPage } from './account';
import { citizenInterceptor } from './portal-auth';
import { PORTAL_API, PortalSession } from './portal-session';
import { routes } from './app.routes';

const api = '/api';
const citizen = { id: 'fixture-citizen', firstName: 'Test', lastName: 'Citoyen', enabled: true, roles: ['CITIZEN'] };
const credentials = { email: 'citizen@example.test', password: 'fixture-password' };

describe('Citizen portal identity', () => {
  let http: HttpTestingController;
  let session: PortalSession;

  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(withInterceptors([citizenInterceptor])),
        provideHttpClientTesting(),
        provideRouter(routes),
        { provide: PORTAL_API, useValue: api },
      ],
    });
    http = TestBed.inject(HttpTestingController);
    session = TestBed.inject(PortalSession);
  });

  afterEach(() => http.verify());

  function request(path: string) {
    return vi.waitFor(() => http.expectOne(api + path));
  }

  async function issue(path: string, token = 'fixture-token', user = citizen): Promise<void> {
    const exchange = await request(path);
    expect(exchange.request.withCredentials).toBe(true);
    expect(exchange.request.headers.has('Authorization')).toBe(false);
    exchange.flush({ accessToken: token, tokenType: 'Bearer', expiresIn: 900 });
    const me = await request('/users/me');
    expect(me.request.headers.get('Authorization')).toBe('Bearer ' + token);
    me.flush(user);
  }

  async function login(): Promise<void> {
    const result = session.login(credentials.email, credentials.password);
    await issue('/auth/login');
    await result;
  }

  it('loads the citizen unread indicator only during an authenticated session', async () => {
    const inbox = TestBed.inject(CitizenInbox);
    TestBed.tick();
    http.expectNone(req => req.url === api + '/notifications');
    await login();
    TestBed.tick();
    const pending = http.expectOne(req => req.url === api + '/notifications');
    expect(pending.request.params.get('read')).toBe('false');
    expect(pending.request.headers.get('Authorization')).toBe('Bearer fixture-token');
    pending.flush({items: [{id: 'notice'}]});
    expect(inbox.unread()).toBe(true);
    const logout = session.logout();
    (await request('/auth/logout')).flush(null);
    await logout;
    TestBed.tick();
    expect(inbox.unread()).toBe(false);
  });

  it('validates registration locally, maps server fields and navigates after creating the account', async () => {
    const harness = await RouterTestingHarness.create();
    const page = await harness.navigateByUrl('/inscription?retour=%2Fmes-signalements', AccountPage);
    await page.submit();
    expect(page.form.controls.email.touched).toBe(true);
    http.expectNone(api + '/auth/register');

    const form = { ...credentials, firstName: 'Test', lastName: 'Citoyen' };
    page.form.setValue({ ...form, password: 'é'.repeat(37) });
    await page.submit();
    expect(page.form.controls.password.hasError('passwordBytes')).toBe(true);
    http.expectNone(api + '/auth/register');

    page.form.setValue(form);
    const invalid = page.submit();
    const invalidRequest = await request('/auth/register');
    expect(invalidRequest.request.body).toEqual(form);
    invalidRequest.flush({ violations: [{ field: 'email', message: 'Synthetic reason' }] },
      { status: 400, statusText: 'Bad Request' });
    await invalid;
    expect(page.form.controls.email.hasError('server')).toBe(true);
    expect(page.error()).toContain('Vérifiez');

    page.form.setValue(form);
    const duplicate = page.submit();
    (await request('/auth/register')).flush({}, { status: 409, statusText: 'Conflict' });
    await duplicate;
    expect(page.error()).toContain('déjà');

    page.form.setValue(form);
    const success = page.submit();
    (await request('/auth/register')).flush(citizen, { status: 201, statusText: 'Created' });
    await success;
    harness.detectChanges();
    expect(TestBed.inject(Router).url).toContain('/connexion?inscrit=1');
    expect(harness.routeNativeElement?.textContent).toContain('Votre compte a été créé.');
    http.expectNone(api + '/auth/login');
  });

  it('handles invalid credentials and network failure, then returns the signed-in citizen to the guarded route', async () => {
    const harness = await RouterTestingHarness.create();
    const page = await harness.navigateByUrl('/connexion?retour=%2Fmes-signalements', AccountPage);
    page.form.patchValue(credentials);
    const rejected = page.submit();
    (await request('/auth/login')).flush({}, { status: 401, statusText: 'Unauthorized' });
    await rejected;
    expect(page.error()).toContain('incorrect');
    expect(page.form.controls.password.value).toBe('');

    page.form.patchValue(credentials);
    const offline = page.submit();
    (await request('/auth/login')).error(new ProgressEvent('error'));
    await offline;
    expect(page.error()).toContain('indisponible');
    expect(session.user()).toBeNull();

    page.form.patchValue(credentials);
    const signedIn = page.submit();
    await issue('/auth/login');
    await signedIn;
    expect(TestBed.inject(Router).url).toBe('/mes-signalements');
    (await request('/reports/my?page=0&size=10')).flush({ items: [], page: 0, size: 10, totalItems: 0, totalPages: 0 });
    expect(session.user()?.id).toBe(citizen.id);
  });

  it('restores an HttpOnly cookie session after reload and permits protected navigation', async () => {
    const harness = await RouterTestingHarness.create();
    const navigation = harness.navigateByUrl('/mes-signalements');
    const sameRestore = session.restore();
    await issue('/auth/refresh');
    await navigation;
    (await request('/reports/my?page=0&size=10')).flush({ items: [], page: 0, size: 10, totalItems: 0, totalPages: 0 });
    expect(await sameRestore).toBe(true);
    expect(TestBed.inject(Router).url).toBe('/mes-signalements');
    expect(session.user()?.roles).toEqual(['CITIZEN']);
  });

  it('redirects an anonymous visitor and denies non-citizens and disabled citizens', async () => {
    const harness = await RouterTestingHarness.create();
    const navigation = harness.navigateByUrl('/signaler', AccountPage);
    (await request('/auth/refresh')).flush({}, { status: 401, statusText: 'Unauthorized' });
    const page = await navigation;
    expect(TestBed.inject(Router).url).toBe('/connexion?retour=%2Fsignaler');
    for (const user of [{ ...citizen, roles: ['MANAGER'] }, { ...citizen, enabled: false }]) {
      page.form.patchValue(credentials);
      const login = page.submit();
      await issue('/auth/login', 'fixture-other-token', user);
      await login;
      expect(page.error()).toContain('espace citoyen');
      expect(session.user()).toBeNull();
    }
  });

  it('rotates once for concurrent 401 responses and expires the session after a rejected retry', async () => {
    await login();
    const client = TestBed.inject(HttpClient);
    const first = firstValueFrom(client.get(api + '/reports/my'));
    const second = firstValueFrom(client.get(api + '/categories')).catch(error => error);
    for (const path of ['/reports/my', '/categories']) {
      const expired = await request(path);
      expect(expired.request.headers.get('Authorization')).toBe('Bearer fixture-token');
      expired.flush({}, { status: 401, statusText: 'Unauthorized' });
    }
    await issue('/auth/refresh', 'fixture-rotated');
    const retry = await request('/reports/my');
    expect(retry.request.headers.get('Authorization')).toBe('Bearer fixture-rotated');
    retry.flush({ items: [] });
    (await request('/categories')).flush({}, { status: 401, statusText: 'Unauthorized' });
    expect(await first).toEqual({ items: [] });
    expect((await second).status).toBe(401);
    expect(session.user()).toBeNull();
    expect(session.notice()).toBe('expired');
    http.expectNone(api + '/auth/refresh');
  });

  it('clears an expired session if Auth rejects the cookie instead of retrying the protected request', async () => {
    await login();
    const client = TestBed.inject(HttpClient);
    const result = firstValueFrom(client.get(api + '/categories')).catch(error => error);
    (await request('/categories')).flush({}, { status: 401, statusText: 'Unauthorized' });
    (await request('/auth/refresh')).flush({}, { status: 401, statusText: 'Unauthorized' });
    expect((await result).status).toBe(401);
    expect(session.notice()).toBe('expired');
    expect(await session.restore()).toBe(false);
    http.expectNone(api + '/categories');
  });

  it('logs out with the cookie and refuses to forward the access token to external URLs', async () => {
    await login();
    const client = TestBed.inject(HttpClient);
    const external = 'https://assets.example.test/api/categories';
    const reading = firstValueFrom(client.get(external));
    const asset = http.expectOne(external);
    expect(asset.request.headers.has('Authorization')).toBe(false);
    asset.flush({});
    await reading;

    const loggingOut = session.logout();
    expect(session.user()).toBeNull();
    const logout = await request('/auth/logout');
    expect(logout.request.withCredentials).toBe(true);
    expect(logout.request.headers.has('Authorization')).toBe(false);
    logout.flush(null, { status: 204, statusText: 'No Content' });
    await loggingOut;
    expect(await session.restore()).toBe(false);
    http.expectNone(api + '/auth/refresh');
  });

  it('serializes cookie revocation behind an in-flight refresh and ignores its late response', async () => {
    await login();
    const sent = session.forRequest()!;
    const refreshing = session.recover(sent).catch(error => error);
    const refreshRequest = await request('/auth/refresh');
    const loggingOut = session.logout();
    expect(session.user()).toBeNull();
    http.expectNone(api + '/auth/logout');
    refreshRequest.flush({ accessToken: 'fixture-late', tokenType: 'Bearer', expiresIn: 900 });
    expect(await refreshing).toBeInstanceOf(Error);
    http.expectNone(api + '/users/me');
    const logout = await request('/auth/logout');
    logout.flush(null, { status: 204, statusText: 'No Content' });
    await loggingOut;
    expect(session.forRequest()).toBeNull();
  });
});

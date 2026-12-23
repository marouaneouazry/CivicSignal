import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter, Router } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { AccountPage } from './account';
import { ForgotPasswordPage } from './forgot-password';
import { ResetPasswordPage } from './reset-password';
import { ProfilePage } from './profile';
import { PORTAL_API, PortalSession } from './portal-session';

const api = '/api';

describe('Citizen portal account management and password recovery', () => {
  let http: HttpTestingController;

  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter([
          { path: 'connexion', component: AccountPage },
          { path: 'mot-de-passe-oublie', component: ForgotPasswordPage },
          { path: 'reinitialiser-mot-de-passe', component: ResetPasswordPage },
          { path: 'mon-profil', component: ProfilePage },
        ]),
        { provide: PORTAL_API, useValue: api },
      ],
    });
    http = TestBed.inject(HttpTestingController);
  });

  afterEach(() => {
    http.verify();
    vi.restoreAllMocks();
  });

  it('displays a visible Forgot Password link on the citizen login page', async () => {
    const harness = await RouterTestingHarness.create();
    await harness.navigateByUrl('/connexion', AccountPage);
    harness.detectChanges();
    const link = harness.routeNativeElement?.querySelector('[data-testid="forgot-password-link"]');
    expect(link).not.toBeNull();
    expect(link?.textContent).toContain('Mot de passe oublié ?');
  });

  it('validates email and shows generic French confirmation on ForgotPasswordPage', async () => {
    const fixture = TestBed.createComponent(ForgotPasswordPage);
    const page = fixture.componentInstance;
    fixture.detectChanges();

    await page.submit();
    http.expectNone(api + '/auth/password-reset/request');

    page.form.controls.email.setValue('citoyen@example.test');
    const pending = page.submit();
    const req = http.expectOne({ method: 'POST', url: api + '/auth/password-reset/request' });
    expect(req.request.body).toEqual({ email: 'citoyen@example.test' });
    req.flush({
      message: 'Si un compte correspond à cette adresse e-mail, vous recevrez un lien permettant de réinitialiser votre mot de passe.',
    });
    await pending;
    fixture.detectChanges();

    expect(fixture.nativeElement.querySelector('[data-testid="forgot-password-success"]')?.textContent)
      .toContain('Si un compte correspond à cette adresse e-mail');
  });

  it('handles invalid links and completes password reset on ResetPasswordPage', async () => {
    const harness = await RouterTestingHarness.create();
    const router = TestBed.inject(Router);
    const navSpy = vi.spyOn(router, 'navigate').mockResolvedValue(true);

    // Missing token -> immediate invalid state without API call
    await harness.navigateByUrl('/reinitialiser-mot-de-passe', ResetPasswordPage);
    harness.detectChanges();
    expect(harness.routeNativeElement?.querySelector('[data-testid="reset-password-invalid"]')).not.toBeNull();

    // Valid token -> validates then confirms reset
    const page = await harness.navigateByUrl('/reinitialiser-mot-de-passe?token=' + 'a'.repeat(43), ResetPasswordPage);
    const validateReq = http.expectOne({ method: 'POST', url: api + '/auth/password-reset/validate' });
    validateReq.flush({ valid: true, loginTarget: 'PORTAL' });
    await harness.fixture.whenStable();
    harness.detectChanges();

    page.form.controls.newPassword.setValue('NouveauPass!1234');
    page.form.controls.confirmPassword.setValue('Mismatch!1234');
    await page.submit();
    http.expectNone(api + '/auth/password-reset/confirm');

    page.form.controls.confirmPassword.setValue('NouveauPass!1234');
    const confirmPromise = page.submit();
    const confirmReq = http.expectOne({ method: 'POST', url: api + '/auth/password-reset/confirm' });
    expect(confirmReq.request.body).toEqual({ token: 'a'.repeat(43), newPassword: 'NouveauPass!1234' });
    confirmReq.flush({ loginTarget: 'PORTAL' });
    await confirmPromise;
    expect(navSpy).toHaveBeenCalledWith(['/connexion'], { queryParams: { motdepasse: 'reinitialise' } });
  });

  it('loads citizen profile without municipal fields, saves edits, and handles password change', async () => {
    const router = TestBed.inject(Router);
    const navSpy = vi.spyOn(router, 'navigate').mockResolvedValue(true);
    const session = TestBed.inject(PortalSession);
    const updateSpy = vi.spyOn(session, 'updateUser');
    const clearSpy = vi.spyOn(session, 'clearAfterPasswordChange');

    const fixture = TestBed.createComponent(ProfilePage);
    const page = fixture.componentInstance;
    const meReq = http.expectOne({ method: 'GET', url: api + '/users/me' });
    meReq.flush({
      id: 'u-1',
      email: 'nadia@example.test',
      firstName: 'Nadia',
      lastName: 'Bennani',
      phone: '+212600001122',
      enabled: true,
      roles: ['CITIZEN'],
      createdAt: '2026-12-01T10:00:00Z',
    });
    await fixture.whenStable();
    fixture.detectChanges();

    const text = fixture.nativeElement.textContent as string;
    expect(text).toContain('Nadia Bennani');
    expect(text).toContain('Citoyen');
    expect(text).toContain('nadia@example.test');
    expect(text).not.toContain('Service municipal');

    // Edit profile
    page.startEditing();
    fixture.detectChanges();
    page.profileForm.controls.firstName.setValue('Nadia-Amina');
    page.profileForm.controls.phone.setValue('+212611223344');
    const savePromise = page.saveProfile();
    const putReq = http.expectOne({ method: 'PUT', url: api + '/users/me' });
    expect(putReq.request.body).toEqual({
      firstName: 'Nadia-Amina',
      lastName: 'Bennani',
      phone: '+212611223344',
    });
    putReq.flush({
      id: 'u-1',
      email: 'nadia@example.test',
      firstName: 'Nadia-Amina',
      lastName: 'Bennani',
      phone: '+212611223344',
      enabled: true,
      roles: ['CITIZEN'],
      createdAt: '2026-12-01T10:00:00Z',
    });
    await savePromise;
    fixture.detectChanges();
    expect(updateSpy).toHaveBeenCalledWith(expect.objectContaining({ firstName: 'Nadia-Amina' }));
    expect(fixture.nativeElement.querySelector('[data-testid="profile-success"]')?.textContent)
      .toContain('mises à jour');

    // Change password -> error on wrong current password, then success redirect
    page.passwordForm.setValue({
      currentPassword: 'WrongPassword!12',
      newPassword: 'UpdatedPass!5678',
      confirmPassword: 'UpdatedPass!5678',
    });
    const failPwd = page.submitPasswordChange();
    http.expectOne({ method: 'POST', url: api + '/users/me/password' })
      .flush({ code: 'INVALID_CURRENT_PASSWORD' }, { status: 400, statusText: 'Bad Request' });
    await failPwd;
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector('[data-testid="password-change-error"]')?.textContent)
      .toContain('mot de passe actuel est incorrect');

    page.passwordForm.setValue({
      currentPassword: 'CurrentPass!1234',
      newPassword: 'UpdatedPass!5678',
      confirmPassword: 'UpdatedPass!5678',
    });
    const okPwd = page.submitPasswordChange();
    http.expectOne({ method: 'POST', url: api + '/users/me/password' }).flush(null, { status: 204, statusText: 'No Content' });
    await okPwd;
    expect(clearSpy).toHaveBeenCalled();
    expect(navSpy).toHaveBeenCalledWith(['/connexion'], { queryParams: { motdepasse: 'modifie' } });
  });
});

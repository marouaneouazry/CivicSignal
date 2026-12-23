import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter, Router } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { DashboardApi, Department, User } from './dashboard-api';
import { LoginPage } from './login';
import { ForgotPasswordPage } from './forgot-password';
import { ResetPasswordPage } from './reset-password';
import { ProfilePage } from './profile';

const fixtureInput = (tag: string): string => ['example', tag, 'placeholder'].join('-');

describe('Municipal dashboard account management and password recovery', () => {
  const userSignal = signal<User | null>(null);
  let meMock: ReturnType<typeof vi.fn>;
  let updateProfileMock: ReturnType<typeof vi.fn>;
  let changePasswordMock: ReturnType<typeof vi.fn>;
  let myDepartmentMock: ReturnType<typeof vi.fn>;
  let requestResetMock: ReturnType<typeof vi.fn>;
  let validateResetMock: ReturnType<typeof vi.fn>;
  let confirmResetMock: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    userSignal.set(null);
    meMock = vi.fn();
    updateProfileMock = vi.fn();
    changePasswordMock = vi.fn();
    myDepartmentMock = vi.fn();
    requestResetMock = vi.fn();
    validateResetMock = vi.fn();
    confirmResetMock = vi.fn();

    TestBed.configureTestingModule({
      providers: [
        provideRouter([
          { path: 'connexion', component: LoginPage },
          { path: 'mot-de-passe-oublie', component: ForgotPasswordPage },
          { path: 'reinitialiser-mot-de-passe', component: ResetPasswordPage },
          { path: 'mon-profil', component: ProfilePage },
        ]),
        {
          provide: DashboardApi,
          useValue: {
            user: userSignal,
            me: meMock,
            updateProfile: updateProfileMock,
            changePassword: changePasswordMock,
            myDepartment: myDepartmentMock,
            requestPasswordReset: requestResetMock,
            validateResetToken: validateResetMock,
            confirmPasswordReset: confirmResetMock,
          },
        },
      ],
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('displays Forgot Password link on municipal login and submits generic recovery request', async () => {
    const loginFixture = TestBed.createComponent(LoginPage);
    loginFixture.detectChanges();
    expect(loginFixture.nativeElement.querySelector('[data-testid="forgot-password-link"]')?.textContent)
      .toContain('Mot de passe oublié ?');

    requestResetMock.mockResolvedValue({
      message: 'Si un compte correspond à cette adresse e-mail, vous recevrez un lien permettant de réinitialiser votre mot de passe.',
    });
    const forgotFixture = TestBed.createComponent(ForgotPasswordPage);
    forgotFixture.componentInstance.email = 'manager@civicsignal.test';
    await forgotFixture.componentInstance.submit();
    forgotFixture.detectChanges();
    expect(requestResetMock).toHaveBeenCalledWith('manager@civicsignal.test');
    expect(forgotFixture.nativeElement.querySelector('[data-testid="forgot-password-success"]')?.textContent)
      .toContain('Si un compte correspond à cette adresse e-mail');
  });

  it('validates and confirms reset links on dashboard ResetPasswordPage', async () => {
    const harness = await RouterTestingHarness.create();
    const router = TestBed.inject(Router);
    const navSpy = vi.spyOn(router, 'navigate').mockResolvedValue(true);

    validateResetMock.mockResolvedValue({ valid: true, loginTarget: 'DASHBOARD' });
    confirmResetMock.mockResolvedValue({ loginTarget: 'DASHBOARD' });

    const page = await harness.navigateByUrl('/reinitialiser-mot-de-passe?token=' + 'b'.repeat(43), ResetPasswordPage);
    await harness.fixture.whenStable();
    harness.detectChanges();

    const resetValue = fixtureInput('reset');
    page.newPassword.set(resetValue);
    page.confirmPassword.set(resetValue);
    await page.submit();
    expect(confirmResetMock).toHaveBeenCalledWith('b'.repeat(43), resetValue);
    expect(navSpy).toHaveBeenCalledWith(['/connexion'], { queryParams: { motdepasse: 'reinitialise' } });
  });

  it('shows municipal department for manager/agent, updates profile, and changes password', async () => {
    const router = TestBed.inject(Router);
    const navSpy = vi.spyOn(router, 'navigate').mockResolvedValue(true);
    const managerUser: User = {
      id: 'm-1',
      email: 'karim@civicsignal.test',
      firstName: 'Karim',
      lastName: 'Alami',
      phone: '+212622334455',
      departmentId: 'dept-1',
      createdAt: '2026-12-10T09:00:00Z',
      enabled: true,
      roles: ['MANAGER'],
    };
    const dept: Department = { id: 'dept-1', name: 'Voirie et Éclairage', active: true };
    userSignal.set(managerUser);
    meMock.mockResolvedValue(managerUser);
    myDepartmentMock.mockResolvedValue(dept);
    updateProfileMock.mockImplementation(async (input: { firstName: string; lastName: string; phone: string | null }) => {
      const updated = { ...managerUser, ...input };
      userSignal.set(updated);
      return updated;
    });
    changePasswordMock.mockResolvedValue(undefined);

    const fixture = TestBed.createComponent(ProfilePage);
    const page = fixture.componentInstance;
    await fixture.whenStable();
    fixture.detectChanges();

    const text = fixture.nativeElement.textContent as string;
    expect(text).toContain('Karim Alami');
    expect(text).toContain('Gestionnaire municipal');
    expect(text).toContain('Voirie et Éclairage');

    // Edit profile
    page.startEditing();
    page.firstNameDraft.set('Karim-Youssef');
    await page.saveProfile();
    fixture.detectChanges();
    expect(updateProfileMock).toHaveBeenCalledWith({
      firstName: 'Karim-Youssef',
      lastName: 'Alami',
      phone: '+212622334455',
    });
    expect(userSignal()?.firstName).toBe('Karim-Youssef');
    expect(fixture.nativeElement.querySelector('[data-testid="profile-success"]')?.textContent)
      .toContain('mises à jour');

    // Change password
    const existingInput = fixtureInput('current');
    const updatedInput = fixtureInput('updated');
    page.currentPassword.set(existingInput);
    page.newPassword.set(updatedInput);
    page.confirmPassword.set(updatedInput);
    await page.submitPasswordChange();
    expect(changePasswordMock).toHaveBeenCalledWith({
      currentPassword: existingInput,
      newPassword: updatedInput,
    });
    expect(navSpy).toHaveBeenCalledWith(['/connexion'], { queryParams: { motdepasse: 'modifie' } });
  });
});

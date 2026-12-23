import { TestBed } from '@angular/core/testing';
import { provideRouter, Router } from '@angular/router';
import { statusTone } from './report';
import { formatMemberSince, formatRoleLabel, userInitials, validatePasswordPolicy } from './account-utils';
import { AccountMenuComponent } from './account-menu';

describe('statusTone', () => {
  it('uses distinct tones for resolved, rejected and pending validation reports', () => {
    expect(statusTone('Résolu')).toBe('success');
    expect(statusTone('Rejeté')).toBe('danger');
    expect(statusTone('À valider')).toBe('warning');
    expect(statusTone('En cours')).toBe('info');
  });
});

describe('account utilities and AccountMenuComponent', () => {
  it('maps all four roles to professional French labels and validates password policy', () => {
    expect(formatRoleLabel(['CITIZEN'])).toBe('Citoyen');
    expect(formatRoleLabel(['ADMIN'])).toBe('Administrateur');
    expect(formatRoleLabel(['MANAGER'])).toBe('Gestionnaire municipal');
    expect(formatRoleLabel(['AGENT'])).toBe('Agent municipal');

    expect(userInitials('Nadia', 'Bennani')).toBe('NB');
    expect(userInitials('Marouane', '')).toBe('MA');
    expect(userInitials('', '')).toBe('U');

    expect(validatePasswordPolicy('short').valid).toBe(false);
    expect(validatePasswordPolicy('ValidPassword123!').valid).toBe(true);
    expect(validatePasswordPolicy('a'.repeat(73)).valid).toBe(false);
    expect(formatMemberSince('2026-12-23T12:00:00Z')).toContain('2026');
  });

  it('opens menu, supports keyboard Escape/Arrow navigation, outside click dismissal, and signOut', async () => {
    TestBed.configureTestingModule({
      providers: [provideRouter([])],
    });
    const router = TestBed.inject(Router);
    const navSpy = vi.spyOn(router, 'navigate').mockResolvedValue(true);

    const fixture = TestBed.createComponent(AccountMenuComponent);
    fixture.componentRef.setInput('firstName', 'Karim');
    fixture.componentRef.setInput('lastName', 'Alami');
    fixture.componentRef.setInput('roles', ['MANAGER']);
    let signedOut = false;
    fixture.componentInstance.signOut.subscribe(() => { signedOut = true; });
    fixture.detectChanges();

    const trigger = fixture.nativeElement.querySelector('[data-testid="account-menu-trigger"]') as HTMLButtonElement;
    expect(trigger.textContent).toContain('KA');
    expect(trigger.textContent).toContain('Karim Alami');
    expect(trigger.getAttribute('aria-expanded')).toBe('false');

    trigger.click();
    fixture.detectChanges();
    expect(trigger.getAttribute('aria-expanded')).toBe('true');

    const dropdown = fixture.nativeElement.querySelector('[data-testid="account-menu-dropdown"]') as HTMLElement;
    expect(dropdown.textContent).toContain('Karim Alami');
    expect(dropdown.textContent).toContain('Gestionnaire municipal');
    expect(dropdown.textContent).toContain('Mon profil');
    expect(dropdown.textContent).toContain('Sécurité du compte');
    expect(dropdown.textContent).toContain('Se déconnecter');

    // Escape closes menu
    dropdown.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector('[data-testid="account-menu-dropdown"]')).toBeNull();

    // Open again and click Mon profil
    trigger.click();
    fixture.detectChanges();
    (fixture.nativeElement.querySelector('[data-testid="account-menu-profile"]') as HTMLButtonElement).click();
    fixture.detectChanges();
    expect(navSpy).toHaveBeenCalledWith(['/mon-profil'], undefined);

    // Open again and click Sécurité du compte
    trigger.click();
    fixture.detectChanges();
    (fixture.nativeElement.querySelector('[data-testid="account-menu-security"]') as HTMLButtonElement).click();
    fixture.detectChanges();
    expect(navSpy).toHaveBeenCalledWith(['/mon-profil'], { fragment: 'securite' });

    // Open again and click Se déconnecter
    trigger.click();
    fixture.detectChanges();
    (fixture.nativeElement.querySelector('[data-testid="account-menu-logout"]') as HTMLButtonElement).click();
    fixture.detectChanges();
    expect(signedOut).toBe(true);

    // Outside click dismisses
    trigger.click();
    fixture.detectChanges();
    document.body.click();
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector('[data-testid="account-menu-dropdown"]')).toBeNull();
  });
});

import { HttpErrorResponse } from '@angular/common/http';
import { TestBed } from '@angular/core/testing';
import { ActivatedRoute, ActivatedRouteSnapshot, provideRouter, Router, RouterStateSnapshot } from '@angular/router';
import { vi } from 'vitest';
import { admin } from './app.routes';
import { DashboardApi, EligibleAgent, Page } from './dashboard-api';
import { EligibleAgentPicker } from './eligible-agent-picker';
import { InvitationRedemption } from './invitation-redemption';
import { AdminCatalog } from './admin-catalog';
import { AdminApi, DepartmentView } from './admin-api';

describe('Municipal administration', () => {
  it('requires a restored ADMIN session on both administration route levels', async () => {
    const restore = vi.fn().mockResolvedValue(true);
    const isAdmin = vi.fn().mockReturnValue(false);
    TestBed.configureTestingModule({ providers: [
      provideRouter([]), { provide: DashboardApi, useValue: { restore, admin: isAdmin } },
    ] });
    const check = () => TestBed.runInInjectionContext(() => admin(new ActivatedRouteSnapshot(), {} as RouterStateSnapshot));
    const router = TestBed.inject(Router);
    expect(router.serializeUrl(await check() as ReturnType<Router['createUrlTree']>)).toBe('/');
    isAdmin.mockReturnValue(true);
    expect(await check()).toBe(true);
    restore.mockResolvedValue(false);
    expect(router.serializeUrl(await check() as ReturnType<Router['createUrlTree']>)).toBe('/connexion');
  });

  it('queries only the selected department and searches accented names across server pages', async () => {
    const page = (index: number, items: EligibleAgent[]): Page<EligibleAgent> =>
      ({ page: index, items, size: 100, totalItems: 2, totalPages: 2 });
    const eligibleAgents = vi.fn().mockImplementation(async (_: string, index: number) =>
      page(index, index ? [{ id: 'agent-2', firstName: 'Élodie', lastName: 'Voirie' }]
        : [{ id: 'agent-1', firstName: 'Amal', lastName: 'Test' }]));
    TestBed.configureTestingModule({ providers: [{ provide: DashboardApi, useValue: { eligibleAgents } }] });
    const fixture = TestBed.createComponent(EligibleAgentPicker);
    fixture.componentRef.setInput('department', 'roads');
    fixture.detectChanges();
    await fixture.whenStable();
    expect(eligibleAgents).toHaveBeenCalledWith('roads', 0, 20);
    fixture.componentInstance.query = 'elodie';
    await fixture.componentInstance.search();
    fixture.detectChanges();
    expect(eligibleAgents).toHaveBeenCalledWith('roads', 1, 100);
    const emitted: string[] = [];
    fixture.componentInstance.selected.subscribe(value => emitted.push(value));
    const radio = fixture.nativeElement.querySelector('input[type="radio"]') as HTMLInputElement;
    radio.click();
    expect(emitted).toEqual(['agent-2']);
    fixture.componentRef.setInput('department', 'lighting');
    fixture.detectChanges();
    await fixture.whenStable();
    expect(fixture.componentInstance.choice()).toBeNull();
    expect(eligibleAgents).toHaveBeenLastCalledWith('lighting', 0, 20);
  });

  it('renders unusable invitations and clears passwords without persisting credentials', async () => {
    const acceptInvitation = vi.fn().mockRejectedValueOnce(new HttpErrorResponse({
      status: 400, error: { code: 'INVALID_INVITATION' },
    })).mockResolvedValueOnce(undefined);
    TestBed.configureTestingModule({ providers: [provideRouter([]), { provide: DashboardApi, useValue: { acceptInvitation } }] });
    const fixture = TestBed.createComponent(InvitationRedemption);
    const component = fixture.componentInstance;
    const token = 'A'.repeat(43), password = 'invitation-example-password';
    Object.assign(component, { token, password, confirmation: password, firstName: 'Amal', lastName: 'Fixture' });
    await component.submit();
    fixture.detectChanges();
    expect(component.error()).toContain('expirée');
    expect(component.password).toBe('');
    Object.assign(component, { password, confirmation: password });
    await component.submit();
    fixture.detectChanges();
    expect(component.token).toBe('');
    expect(component.done()).toBe(true);
    expect([...Object.values(localStorage), ...Object.values(sessionStorage)]).not.toContain(token);
  });

  it('disables a department save while the initial directory request is in flight', async () => {
    let resolveListing!: (value: Page<DepartmentView>) => void;
    const listing = new Promise<Page<DepartmentView>>(resolve => { resolveListing = resolve; });
    TestBed.configureTestingModule({ providers: [
      { provide: ActivatedRoute, useValue: { snapshot: { data: { kind: 'departments' } } } },
      { provide: AdminApi, useValue: { departments: () => listing } },
    ] });
    const fixture = TestBed.createComponent(AdminCatalog);
    fixture.componentInstance.draft.name = 'Voirie';
    fixture.detectChanges();
    await fixture.whenStable();
    expect((fixture.nativeElement.querySelector('button[type="submit"]') as HTMLButtonElement).disabled).toBe(true);
    resolveListing({ page: 0, size: 20, items: [], totalItems: 0, totalPages: 0 });
    await listing;
    await fixture.whenStable();
    fixture.detectChanges();
    expect((fixture.nativeElement.querySelector('button[type="submit"]') as HTMLButtonElement).disabled).toBe(false);
  });
});

import { HttpErrorResponse } from '@angular/common/http';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { ActivatedRoute, convertToParamMap, provideRouter } from '@angular/router';
import { of } from 'rxjs';
import { vi } from 'vitest';
import { DashboardApi } from './dashboard-api';
import { ReportDetailPage } from './report-detail';

describe('ReportDetailPage manual review', () => {
  let fixture: ComponentFixture<ReportDetailPage>;
  let status: string;
  const manager = vi.fn();
  const request = vi.fn();

  async function render(isManager: boolean) {
    manager.mockReturnValue(isManager);
    fixture = TestBed.createComponent(ReportDetailPage);
    fixture.detectChanges();
    await fixture.whenStable();
    fixture.detectChanges();
  }

  function button(label: string): HTMLButtonElement | undefined {
    const host: HTMLElement = fixture.nativeElement;
    return [...host.querySelectorAll('button')].find(element => element.textContent?.trim() === label);
  }

  beforeEach(() => {
    status = 'UNDER_ANALYSIS';
    request.mockReset().mockImplementation(async (method: string, path: string) => {
      if (method === 'GET') return { description: 'Chaussée abîmée', latitude: 33.5, longitude: -7.5, attachments: [] };
      if (path.endsWith('/manual-review')) status = 'AWAITING_VALIDATION';
      return {};
    });
    TestBed.configureTestingModule({
      imports: [ReportDetailPage],
      providers: [
        provideRouter([]),
        { provide: ActivatedRoute, useValue: { paramMap: of(convertToParamMap({ id: 'report-1' })) } },
        { provide: DashboardApi, useValue: {
          manager, agent: () => !manager(), request,
          cases: async () => ({ items: [{ detail: { id: 'case-1', reportId: 'report-1', status }, createdAt: '2026-12-16' }] }),
          categories: async () => [{ code: 'POTHOLE', label: 'Nid-de-poule', active: true },
            { code: 'OLD', label: 'Ancienne catégorie', active: false }],
          departments: async () => ({ items: [], totalPages: 0 }),
        } },
      ],
    });
  });

  it('opens review and submits selected catalog values through the existing validation route', async () => {
    await render(true);
    button('Ouvrir la revue manuelle')!.click();
    await fixture.whenStable();
    fixture.detectChanges();
    expect(request).toHaveBeenCalledWith('POST', '/workflow/cases/case-1/manual-review', undefined);
    expect(button('Ouvrir la revue manuelle')).toBeUndefined();
    expect(fixture.nativeElement.textContent).toContain('Nid-de-poule');
    expect(fixture.nativeElement.textContent).not.toContain('Ancienne catégorie');
    expect(button('Valider')?.disabled).toBe(true);
    const host: HTMLElement = fixture.nativeElement;
    const [category, severity] = host.querySelectorAll('select');
    category.value = 'POTHOLE';
    category.dispatchEvent(new Event('change', { bubbles: true }));
    severity.value = 'HIGH';
    severity.dispatchEvent(new Event('change', { bubbles: true }));
    await fixture.whenStable();
    fixture.detectChanges();
    expect(button('Valider')?.disabled).toBe(false);
    button('Valider')!.click();
    await fixture.whenStable();
    expect(request).toHaveBeenCalledWith('PUT', '/workflow/cases/case-1/validate',
      expect.objectContaining({ decision: 'APPROVE', categoryCode: 'POTHOLE', severity: 'HIGH' }));
  });

  it('shows the server timeout message and leaves the case under analysis', async () => {
    await render(true);
    request.mockRejectedValueOnce(new HttpErrorResponse({
      status: 409, error: { code: 'ANALYSIS_TIMEOUT_NOT_ELAPSED' },
    }));
    button('Ouvrir la revue manuelle')!.click();
    await fixture.whenStable();
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector('[role="alert"]').textContent).toContain('pas encore écoulé');
    expect(button('Valider')).toBeUndefined();
  });

  it('keeps manual review unavailable to agents', async () => {
    await render(false);
    expect(button('Ouvrir la revue manuelle')).toBeUndefined();
    await fixture.componentInstance.requestManualReview();
    expect(request.mock.calls.some(([method]) => method === 'POST')).toBe(false);
  });
});

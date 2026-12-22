import { HttpErrorResponse } from '@angular/common/http';
import { signal } from '@angular/core';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { ActivatedRoute, convertToParamMap, provideRouter } from '@angular/router';
import { of } from 'rxjs';
import { vi } from 'vitest';
import { CaseComment, DashboardApi } from './dashboard-api';
import { ReportDetailPage } from './report-detail';

describe('ReportDetailPage manual review', () => {
  let fixture: ComponentFixture<ReportDetailPage>;
  let status: string;
  const manager = vi.fn();
  const request = vi.fn();
  const comments = vi.fn();
  const addComment = vi.fn();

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
    const items: CaseComment[] = [];
    comments.mockReset().mockImplementation(async () => ({
      items: [...items], page: 0, size: 20, totalItems: items.length, totalPages: items.length ? 1 : 0,
    }));
    addComment.mockReset().mockImplementation(async (_caseId: string, message: string) => {
      const comment = { id: 'comment-1', authorId: 'staff-1', createdAt: '2026-12-16T17:00:00Z', message };
      items.push(comment);
      return comment;
    });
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
          manager, agent: () => !manager(), request, comments, addComment,
          user: signal({ id: 'staff-1', firstName: 'Amal', lastName: 'Test' }),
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

  it('refreshes the history after posting and displays municipal markup as text', async () => {
    await render(true);
    const host: HTMLElement = fixture.nativeElement;
    const note = host.querySelector<HTMLTextAreaElement>('textarea[name="comment"]')!;
    note.value = '<img src=x onerror=alert(1)>';
    note.dispatchEvent(new Event('input', { bubbles: true }));
    fixture.detectChanges();
    button('Ajouter un commentaire')!.click();
    await fixture.whenStable();
    fixture.detectChanges();
    expect(addComment).toHaveBeenCalledWith('case-1', '<img src=x onerror=alert(1)>');
    expect(comments).toHaveBeenCalledTimes(2);
    const history = host.querySelector('dashboard-report-comments')!;
    expect(history.textContent).toContain('Vous · Amal Test');
    expect(history.textContent).toContain('<img src=x onerror=alert(1)>');
    expect(history.querySelector('img')).toBeNull();
    expect(history.querySelector('time')?.getAttribute('datetime')).toBe('2026-12-16T17:00:00Z');
  });

  it('keeps the municipal draft out of the citizen-visible status update', async () => {
    status = 'ASSIGNED';
    await render(false);
    const host: HTMLElement = fixture.nativeElement;
    const note = host.querySelector<HTMLTextAreaElement>('textarea[name="comment"]')!;
    note.value = 'Note interne à conserver dans le dossier';
    note.dispatchEvent(new Event('input', { bubbles: true }));
    fixture.detectChanges();
    button('Commencer')!.click();
    await fixture.whenStable();
    expect(request).toHaveBeenCalledWith('PUT', '/workflow/cases/case-1/status',
      { status: 'IN_PROGRESS', comment: undefined });
    expect(addComment).not.toHaveBeenCalled();
  });

  it('displays citizen category, AI disagreement, Gemini severity, and indicative MAD cost disclaimer', async () => {
    status = 'AWAITING_VALIDATION';
    const apiMock = TestBed.inject(DashboardApi) as unknown as { cases: () => Promise<unknown> };
    apiMock.cases = async () => ({
      items: [{
        detail: {
          id: 'case-1',
          reportId: 'report-1',
          status,
          analysis: {
            predictedCategory: { code: 'POTHOLE', confidence: 0.94 },
            predictedSeverity: { level: 'HIGH', confidence: null, calibrated: false, provider: 'gemini' },
            similarReports: [],
            modelVersion: 'efficientnet_b0_cls_v1',
            analysisDate: '2026-12-22T16:00:00Z',
            citizenCategoryCode: 'WASTE',
            categoryDisagreement: {
              hasCitizenSelection: true,
              citizenCategoryCode: 'WASTE',
              predictedCategoryCode: 'POTHOLE',
              disagreement: true,
              disagreementType: 'CATEGORY_MISMATCH',
            },
            severityAssessment: {
              severity: 'HIGH',
              status: 'ASSESSED',
              observableDamage: 'Cavité profonde sur voie circulée',
              justification: 'Risque pour les véhicules et piétons',
              recommendedIntervention: 'Rebouchage en enrobé à froid',
              missingInformation: ['Profondeur exacte en cm'],
            },
            costEstimate: {
              available: true,
              currency: 'MAD',
              minimum: '650.00',
              maximum: '1200.00',
              catalogVersion: 'ma-demo-synthetic-2026.1',
              isDemonstrationEstimate: true,
              approvedBudget: false,
              itemizedBreakdown: [{
                costCategory: 'materials', itemCode: 'asphalt_cold_mix_bag_25kg', label: 'Enrobé à froid',
                unit: 'bag', quantityMin: 3, quantityMax: 5, unitPriceMin: '65.00', unitPriceMax: '110.00',
                subtotalMin: '195.00', subtotalMax: '550.00',
              }],
              informationRequiringConfirmation: ['Mesure terrain requise'],
            },
          },
        },
        createdAt: '2026-12-22',
      }],
    });
    await render(true);
    const text = fixture.nativeElement.textContent as string;
    expect(text).toContain('WASTE');
    expect(text).toContain('POTHOLE (94 %)');
    expect(text).toContain('Désaccord entre la catégorie citoyenne et la prédiction IA');
    expect(text).toContain('Élevée');
    expect(text).toContain('Estimation assistée (non calibrée');
    expect(text).toContain('Cavité profonde sur voie circulée');
    expect(text).toContain('Rebouchage en enrobé à froid');
    expect(text).toContain('650.00 – 1200.00 MAD');
    expect(text).toContain('ne constitue pas un budget approuvé');
  });

  it('requires manual category and severity selection when AI predicts OTHER and severity is null', async () => {
    status = 'AWAITING_VALIDATION';
    const apiMock = TestBed.inject(DashboardApi) as unknown as { cases: () => Promise<unknown> };
    apiMock.cases = async () => ({
      items: [{
        detail: {
          id: 'case-1',
          reportId: 'report-1',
          status,
          analysis: {
            predictedCategory: { code: 'OTHER', confidence: 0.82 },
            predictedSeverity: null,
            similarReports: [],
            modelVersion: 'efficientnet_b0_cls_v1',
            analysisDate: '2026-12-22T16:00:00Z',
            costEstimate: { available: false, currency: 'MAD', informationRequiringConfirmation: ['Inspection requise'] },
          },
        },
        createdAt: '2026-12-22',
      }],
    });
    await render(true);
    const text = fixture.nativeElement.textContent as string;
    expect(text).toContain('Hors catalogue municipal');
    expect(text).toContain('Indisponible — sélection manuelle requise');
    expect(text).toContain('Estimation indisponible');
    expect(fixture.componentInstance.category).toBe('');
    expect(fixture.componentInstance.severity).toBe('');
    expect(button('Valider')?.disabled).toBe(true);
  });
});

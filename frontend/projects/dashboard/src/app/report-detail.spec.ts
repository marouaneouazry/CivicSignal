import { unitName } from './report-detail-text';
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
      if (method === 'GET' && path.endsWith('/duplicates')) return { caseId: 'case-1', reportId: 'report-1', candidates: [] };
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
    expect(text).toContain('Déchets');
    expect(text).toContain('Nid-de-poule (94 %)');
    expect(text).toContain('Désaccord entre la catégorie citoyenne et la prédiction IA');
    expect(text).toContain('Élevée');
    expect(text).toContain('Estimation assistée (non calibrée');
    expect(text).toContain('Cavité profonde sur voie circulée');
    expect(text).toContain('Rebouchage en enrobé à froid');
    expect(text.replace(/\s/g, '')).toContain('650,00–1200,00MAD');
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

  it('displays duplicate candidates in French and allows managers to confirm or dismiss while hiding from agents', async () => {
    status = 'AWAITING_VALIDATION';
    let dupStatus: 'PENDING_REVIEW' | 'CONFIRMED_DUPLICATE' | 'DISMISSED' = 'PENDING_REVIEW';
    request.mockImplementation(async (method: string, path: string) => {
      if (method === 'GET' && path.endsWith('/duplicates')) {
        return {
          caseId: 'case-1',
          reportId: 'report-1',
          candidates: [{
            id: 'dup-1',
            sourceReportId: 'report-1',
            candidateReportId: 'report-2',
            otherReportId: 'report-2',
            distanceMeters: 18.5,
            timeDifferenceSeconds: 3600,
            exactImageMatch: true,
            matchedHashCount: 1,
            geminiAssessment: 'LIKELY_DUPLICATE',
            geminiStatus: 'ASSESSED',
            geminiEvidence: {
              explanation: 'Même cavité près du trottoir jaune.',
              visibleSimilarities: ['Même bordure peinte en jaune'],
              visibleDifferences: ['Angle de prise de vue différent'],
              uncertaintyNotes: 'Confirmer sur place.',
            },
            modelVersion: 'gemini-3.5-flash-lite',
            detectedAt: '2026-12-22T18:00:00Z',
            reviewStatus: dupStatus,
            auditHistory: dupStatus === 'PENDING_REVIEW' ? [] : [{
              id: 'aud-1', decision: dupStatus, reviewerId: 'staff-1', reviewedAt: '2026-12-22T18:05:00Z', reason: 'Vérifié',
            }],
          }],
        };
      }
      if (method === 'POST' && path.endsWith('/workflow/duplicates/dup-1/merge')) {
        dupStatus = 'CONFIRMED_DUPLICATE';
        return { id: 'dup-1', decision: 'MERGED', canonicalReportId: 'report-2', reviewStatus: 'CONFIRMED_DUPLICATE' };
      }
      if (method === 'GET') return { description: 'Chaussée abîmée', latitude: 33.5, longitude: -7.5, attachments: [] };
      return {};
    });

    await render(true);
    await fixture.whenStable();
    fixture.detectChanges();
    const text = fixture.nativeElement.textContent as string;
    expect(text).toContain('Doublons potentiels');
    expect(text).toContain('Rapport similaire');
    expect(text).toContain('Distance entre les signalements');
    expect(text).toContain('Analyse comparative');
    expect(text).toContain('Éléments similaires');
    expect(text).toContain('Différences observées');
    expect(text).toContain('Même bordure peinte en jaune');
    expect(text).toContain('Angle de prise de vue différent');
    expect(button('Confirmer le doublon')).toBeDefined();
    expect(button('Écarter le doublon')).toBeDefined();

    button('Confirmer le doublon')!.click();
    await fixture.whenStable();
    fixture.detectChanges();
    await fixture.whenStable();
    fixture.detectChanges();
    expect(request).toHaveBeenCalledWith('POST', '/workflow/duplicates/dup-1/merge', { reason: undefined, canonicalReportId: 'report-2' });
    expect(fixture.nativeElement.textContent).toContain('Doublon confirmé');

    // Agents must not see the duplicate review section
    await render(false);
    expect(fixture.nativeElement.querySelector('dashboard-report-duplicates')).toBeNull();
  });

  it('sanitizes legacy English technical fallback strings into professional French without exposing env vars', async () => {
    status = 'AWAITING_VALIDATION';
    const apiMock = TestBed.inject(DashboardApi) as unknown as { cases: () => Promise<unknown> };
    apiMock.cases = async () => ({
      items: [{
        detail: {
          id: 'case-1', reportId: 'report-1', categoryCode: null, severity: null, priority: null, status,
          analysis: {
            predictedCategory: { code: 'POTHOLE', confidence: 1.0 },
            predictedSeverity: null,
            similarReports: [],
            modelVersion: 'efficientnet_b0_cls_v1',
            analysisDate: '2026-12-22T18:00:00Z',
            citizenCategoryCode: 'POTHOLE',
            severityAssessment: {
              severity: null,
              status: 'PROVIDER_DISABLED',
              justification: 'Gemini severity provider is disabled (GEMINI_ENABLED=false).',
              uncertaintyNotes: 'Severity could not be assessed automatically; manual municipal staff review is required.',
              missingInformation: ['Enable GEMINI_ENABLED and configure GEMINI_API_KEY, or assess severity manually.'],
              requiresManualReview: true,
            },
            costEstimate: {
              available: false,
              currency: 'MAD',
              informationRequiringConfirmation: [
                'Enable GEMINI_ENABLED and configure GEMINI_API_KEY, or assess severity manually.',
                'Insufficient visual or measurement evidence to determine a concrete repair intervention; on-site inspection required.',
              ],
            },
          },
          validatedBy: null, validatedAt: null,
        },
        createdAt: '2026-12-22',
      }],
    });
    request.mockImplementation(async (method: string, path: string) => {
      if (method === 'GET' && path.endsWith('/duplicates')) {
        return {
          caseId: 'case-1',
          reportId: 'report-1',
          candidates: [{
            id: 'dup-legacy',
            sourceReportId: 'report-1',
            candidateReportId: 'report-2',
            otherReportId: 'report-2',
            distanceMeters: 10.0,
            timeDifferenceSeconds: 300,
            exactImageMatch: true,
            matchedHashCount: 1,
            geminiAssessment: null,
            geminiStatus: 'PROVIDER_DISABLED',
            geminiEvidence: {
              explanation: 'External Gemini duplicate comparison is disabled (DUPLICATE_GEMINI_ENABLED=false).',
              uncertaintyNotes: 'External multimodal comparison unavailable; review manually.',
              missingInformation: ['External Gemini duplicate comparison is disabled (DUPLICATE_GEMINI_ENABLED=false).'],
            },
            modelVersion: 'local_postgis_sha256_v1',
            detectedAt: '2026-12-22T18:00:00Z',
            reviewStatus: 'PENDING_REVIEW',
            auditHistory: [],
          }],
        };
      }
      if (method === 'GET') return { description: 'Nid-de-poule', latitude: 33.5, longitude: -7.5, attachments: [] };
      return {};
    });

    await render(true);
    await fixture.whenStable();
    fixture.detectChanges();
    const text = fixture.nativeElement.textContent as string;
    expect(text).not.toContain('GEMINI_ENABLED');
    expect(text).not.toContain('GEMINI_API_KEY');
    expect(text).not.toContain('DUPLICATE_GEMINI_ENABLED');
    expect(text).not.toContain('Gemini severity provider is disabled');
    expect(text).toContain('L’évaluation assistée de la gravité n’est pas activée pour ce signalement');
    expect(text).toContain('L’analyse visuelle comparative externe n’est pas activée');
  });

  it('requires explicit staff confirmations to approve external Gemini analysis and hides controls from agents', async () => {
    status = 'AWAITING_VALIDATION';
    let approvalState = 'AWAITING_APPROVAL';
    const apiMock = TestBed.inject(DashboardApi) as unknown as { cases: () => Promise<unknown> };
    apiMock.cases = async () => ({
      items: [{
        detail: {
          id: 'case-1', reportId: 'report-1', categoryCode: null, severity: null, priority: null, status,
          analysis: {
            predictedCategory: { code: 'POTHOLE', confidence: 0.98 },
            predictedSeverity: null,
            similarReports: [],
            modelVersion: 'efficientnet_b0_cls_v1',
            analysisDate: '2026-12-23T12:00:00Z',
            citizenCategoryCode: 'POTHOLE',
            severityAssessment: {
              severity: null,
              status: 'EXTERNAL_PROCESSING_NOT_APPROVED',
              justification: 'Par mesure de confidentialité, ce signalement n’est pas transmis à un service d’analyse externe.',
              requiresManualReview: true,
            },
          },
          validatedBy: null, validatedAt: null,
        },
        createdAt: '2026-12-23',
      }],
    });
    request.mockImplementation(async (method: string, path: string) => {
      if (method === 'GET' && path.endsWith('/external-ai-approval')) {
        return {
          caseId: 'case-1',
          reportId: 'report-1',
          displayState: approvalState,
          canApprove: approvalState === 'AWAITING_APPROVAL',
          canRequestReassessment: false,
          currentPhotoSha256s: ['a'.repeat(64)],
          currentDescriptionSha256: 'b'.repeat(64),
        };
      }
      if (method === 'POST' && path.endsWith('/external-ai-approval')) {
        approvalState = 'PENDING_ANALYSIS';
        return {
          caseId: 'case-1',
          reportId: 'report-1',
          displayState: 'PENDING_ANALYSIS',
          canApprove: false,
          canRequestReassessment: false,
          currentPhotoSha256s: ['a'.repeat(64)],
          currentDescriptionSha256: 'b'.repeat(64),
          approvalId: 'app-1',
        };
      }
      if (method === 'GET' && path.endsWith('/duplicates')) return { caseId: 'case-1', reportId: 'report-1', candidates: [] };
      if (method === 'GET') return { description: 'Nid-de-poule', latitude: 33.5, longitude: -7.5, attachments: [] };
      return {};
    });

    await render(true);
    await fixture.whenStable();
    fixture.detectChanges();

    expect(fixture.nativeElement.textContent).toContain('En attente d’approbation');
    const approveBtn = button('Approuver et lancer l’analyse Gemini');
    expect(approveBtn).toBeDefined();
    expect(approveBtn!.disabled).toBe(true);

    // Check all three required staff confirmations via actual checkbox clicks
    const boxes = Array.from(fixture.nativeElement.querySelectorAll('[data-testid="external-ai-approval-panel"] input[type="checkbox"]')) as HTMLInputElement[];
    expect(boxes.length).toBe(3);
    for (const box of boxes) box.click();
    await fixture.whenStable();
    fixture.detectChanges();
    expect(approveBtn!.disabled).toBe(false);

    approveBtn!.click();
    await fixture.whenStable();
    fixture.detectChanges();
    expect(request).toHaveBeenCalledWith('POST', '/workflow/cases/case-1/external-ai-approval', expect.objectContaining({
      approvalBasis: 'MANUALLY_REVIEWED_NON_SENSITIVE',
      confirmedAllPhotosReviewed: true,
      confirmedDescriptionReviewed: true,
      confirmedNoSensitiveData: true,
      reviewedPhotoSha256s: ['a'.repeat(64)],
      reviewedDescriptionSha256: 'b'.repeat(64),
      requestAnalysis: true,
    }));
    expect(fixture.nativeElement.textContent).toContain('Analyse Gemini en cours');

    // Agents must not see the external AI approval panel
    await render(false);
    await fixture.whenStable();
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector('[data-testid="external-ai-approval-panel"]')).toBeNull();
  });

  it('hides the three-checkbox approval form and displays French automatic states in ACADEMIC_AUTO mode', async () => {
    status = 'AWAITING_VALIDATION';
    let autoState: 'IN_PROGRESS' | 'COMPLETED' | 'PARTIAL' = 'COMPLETED';
    let withAnalysis = true;
    const apiMock = TestBed.inject(DashboardApi) as unknown as { cases: () => Promise<unknown> };
    apiMock.cases = async () => ({
      items: [{
        detail: {
          id: 'case-1', reportId: 'report-1', categoryCode: null, severity: null, priority: null, status,
          analysis: withAnalysis ? {
            predictedCategory: { code: 'POTHOLE', confidence: 0.99 },
            predictedSeverity: autoState === 'COMPLETED' ? { level: 'HIGH', confidence: null, calibrated: false, provider: 'gemini' } : null,
            similarReports: [],
            modelVersion: 'efficientnet_b0_cls_v1',
            analysisDate: '2026-12-23T14:00:00Z',
            citizenCategoryCode: 'POTHOLE',
            externalProcessingMode: 'ACADEMIC_AUTO',
            severityAssessment: autoState === 'COMPLETED'
              ? { severity: 'HIGH', status: 'ASSESSED', justification: 'Cavité profonde sur la voie.' }
              : { severity: null, status: 'EXTERNAL_PROCESSING_NOT_APPROVED', justification: 'Analyse externe non autorisée.' },
          } : undefined,
          validatedBy: null, validatedAt: null,
        },
        createdAt: '2026-12-23',
      }],
    });
    request.mockImplementation(async (method: string, path: string) => {
      if (method === 'GET' && path.endsWith('/external-ai-approval')) {
        return {
          caseId: 'case-1',
          reportId: 'report-1',
          processingMode: 'ACADEMIC_AUTO',
          displayState: autoState,
          canApprove: false,
          canRequestReassessment: false,
          currentPhotoSha256s: [],
          currentDescriptionSha256: null,
        };
      }
      if (method === 'GET' && path.endsWith('/duplicates')) return { caseId: 'case-1', reportId: 'report-1', candidates: [] };
      if (method === 'GET') return { description: 'Nid-de-poule test', latitude: 33.5, longitude: -7.5, attachments: [] };
      return {};
    });

    // 1. COMPLETED + AWAITING_VALIDATION -> "Analyse terminée" + "Validation municipale requise", 0 approval checkboxes!
    await render(true);
    await fixture.whenStable();
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector('[data-testid="external-ai-approval-panel"]')).toBeNull();
    expect(fixture.nativeElement.querySelector('[data-testid="external-ai-auto-status"]')).not.toBeNull();
    expect(fixture.nativeElement.querySelectorAll('input[type="checkbox"]').length).toBe(0);
    expect(fixture.nativeElement.textContent).toContain('Analyse terminée');
    expect(fixture.nativeElement.textContent).toContain('Validation municipale requise');

    // 2. PARTIAL -> "Analyse partiellement disponible"
    autoState = 'PARTIAL';
    await render(true);
    await fixture.whenStable();
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector('[data-testid="external-ai-approval-panel"]')).toBeNull();
    expect(fixture.nativeElement.textContent).toContain('Analyse partiellement disponible');
    expect(fixture.nativeElement.textContent).toContain('Validation municipale requise');

    // 3. IN_PROGRESS (no analysis yet, UNDER_ANALYSIS) -> "Analyse en cours"
    status = 'UNDER_ANALYSIS';
    autoState = 'IN_PROGRESS';
    withAnalysis = false;
    await render(true);
    await fixture.whenStable();
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector('[data-testid="external-ai-auto-in-progress"]')).not.toBeNull();
    expect(fixture.nativeElement.textContent).toContain('Analyse en cours');
  });
});

describe('Municipal cost units', () => {
  it('localizes quantities including fractional equipment rentals', () => {
    expect(unitName('half_day', 1)).toBe('demi-journée');
    expect(unitName('half_day', 2)).toBe('demi-journées');
    expect(unitName('m2', 2)).toBe('m²');
    expect(unitName('trip', 3)).toBe('trajets');
  });
});

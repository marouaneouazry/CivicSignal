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
});

import { categoryName } from 'shared';
import { DatePipe, DecimalPipe } from '@angular/common';
import { Component, DestroyRef, effect, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import {
  CaseDuplicatesResponse,
  DashboardApi,
  DuplicateCandidate,
  ReportDetail,
  errorText,
} from './dashboard-api';
import { isTechnicalFallbackText, reportDetailText } from './report-detail-text';
import { ReportPhotoGallery } from './report-photo-gallery';

@Component({
  selector: 'dashboard-report-duplicates',
  imports: [DatePipe, DecimalPipe, FormsModule, RouterLink, ReportPhotoGallery],
  templateUrl: './report-duplicates.html',
})
export class ReportDuplicates {
  readonly categoryName = categoryName;

  private readonly api = inject(DashboardApi);
  private sequence = 0;
  private active = true;

  readonly current = input<ReportDetail | null>(null);
  readonly prediction = input<string>();
  readonly renew = output<void>();
  readonly caseId = input.required<string>();
  readonly reportId = input.required<string>();
  readonly copy = reportDetailText.duplicates;

  readonly data = signal<CaseDuplicatesResponse | null>(null);
  readonly loading = signal(true);
  readonly loadError = signal('');
  readonly busyId = signal<string | null>(null);
  readonly actionError = signal('');
  readonly feedback = signal('');
  readonly candidateDetails = signal<Record<string, ReportDetail>>({});
  readonly candidateLoading = signal<Record<string, boolean>>({});
  readonly candidateErrors = signal<Record<string, string>>({});
  readonly reasons: Record<string, string> = {};

  constructor() {
    effect(() => {
      const id = this.caseId();
      this.actionError.set('');
      this.feedback.set('');
      void this.load(id);
    });
    inject(DestroyRef).onDestroy(() => { this.active = false; });
  }

  reload(): void {
    void this.load(this.caseId());
  }

  formatDuration(seconds: number): string {
    if (!Number.isFinite(seconds) || seconds < 60) return '< 1 min';
    if (seconds < 3600) return `${Math.round(seconds / 60)} min`;
    if (seconds < 86400) return `${Math.round(seconds / 3600)} h`;
    return `${Math.round(seconds / 86400)} j`;
  }

  assessmentLabel(code: string | null | undefined): string {
    if (!code) return 'Indisponible — revue manuelle requise';
    return this.copy.assessmentLabels[code] || code;
  }

  reviewStatusLabel(status: string): string {
    return this.copy.reviewStatusLabels[status] || status;
  }

  duplicateExplanation(cand: DuplicateCandidate): string | null {
    const status = (cand.geminiStatus || '').toUpperCase();
    const raw = cand.geminiEvidence?.explanation;
    if (status === 'ASSESSED' || (status === 'INSUFFICIENT_EVIDENCE' && raw && !isTechnicalFallbackText(raw))) {
      return raw || null;
    }
    if (status === 'EXTERNAL_PROCESSING_NOT_APPROVED') return this.copy.fallbacks.privacyGate;
    if (status === 'PROVIDER_DISABLED') return this.copy.fallbacks.providerDisabled;
    if (raw && !isTechnicalFallbackText(raw)) return raw;
    return cand.geminiEvidence ? this.copy.fallbacks.unavailable : null;
  }

  duplicateUncertainty(cand: DuplicateCandidate): string | null {
    const status = (cand.geminiStatus || '').toUpperCase();
    const raw = cand.geminiEvidence?.uncertaintyNotes;
    if (status === 'ASSESSED' || status === 'INSUFFICIENT_EVIDENCE') {
      return raw && !isTechnicalFallbackText(raw) ? raw : null;
    }
    return cand.geminiEvidence ? this.copy.fallbacks.uncertainty : null;
  }

  duplicateMissingInfo(cand: DuplicateCandidate): string[] {
    const status = (cand.geminiStatus || '').toUpperCase();
    if (status !== 'ASSESSED' && status !== 'INSUFFICIENT_EVIDENCE') return [];
    return (cand.geminiEvidence?.missingInformation || []).filter(item => !!item && !isTechnicalFallbackText(item));
  }

  async inspectCandidate(candidateReportId: string): Promise<void> {
    if (this.candidateLoading()[candidateReportId]) return;
    this.candidateLoading.update(m => ({ ...m, [candidateReportId]: true }));
    this.candidateErrors.update(m => ({ ...m, [candidateReportId]: '' }));
    try {
      const detail = await this.api.request<ReportDetail>('GET', '/reports/' + encodeURIComponent(candidateReportId));
      if (!this.active) return;
      this.candidateDetails.update(m => ({ ...m, [candidateReportId]: detail }));
    } catch (error) {
      if (this.active) {
        this.candidateErrors.update(m => ({ ...m, [candidateReportId]: errorText(error) }));
      }
    } finally {
      if (this.active) {
        this.candidateLoading.update(m => ({ ...m, [candidateReportId]: false }));
      }
    }
  }

  async confirm(candidate: DuplicateCandidate): Promise<void> {
    if (this.busyId()) return;
    const id = this.caseId();
    this.busyId.set(candidate.id);
    this.actionError.set('');
    this.feedback.set('');
    try {
      const reason = (this.reasons[candidate.id] || '').trim() || undefined;
      const body = { reason, canonicalReportId: candidate.otherReportId };
      if (typeof this.api.mergeDuplicate === 'function') {
        await this.api.mergeDuplicate(candidate.id, body);
      } else {
        await this.api.request('POST', '/workflow/duplicates/' + encodeURIComponent(candidate.id) + '/merge', body);
      }
      if (!this.active || id !== this.caseId()) return;
      this.feedback.set(this.copy.confirmedFeedback);
      await this.load(id);
    } catch (error) {
      if (this.active && id === this.caseId()) this.actionError.set(errorText(error));
    } finally {
      if (this.active) this.busyId.set(null);
    }
  }

  async dismiss(candidate: DuplicateCandidate): Promise<void> {
    if (this.busyId()) return;
    const id = this.caseId();
    this.busyId.set(candidate.id);
    this.actionError.set('');
    this.feedback.set('');
    try {
      const reason = (this.reasons[candidate.id] || '').trim() || undefined;
      const body = { reason };
      if (typeof this.api.dismissDuplicate === 'function') {
        await this.api.dismissDuplicate(candidate.id, body);
      } else {
        await this.api.request('POST', '/workflow/duplicates/' + encodeURIComponent(candidate.id) + '/dismiss', body);
      }
      if (!this.active || id !== this.caseId()) return;
      this.feedback.set(this.copy.dismissedFeedback);
      await this.load(id);
    } catch (error) {
      if (this.active && id === this.caseId()) this.actionError.set(errorText(error));
    } finally {
      if (this.active) this.busyId.set(null);
    }
  }

  private async load(caseId: string): Promise<void> {
    const seq = ++this.sequence;
    this.loading.set(true);
    this.loadError.set('');
    try {
      const result = typeof this.api.caseDuplicates === 'function'
        ? await this.api.caseDuplicates(caseId)
        : await this.api.request<CaseDuplicatesResponse>('GET', '/workflow/cases/' + encodeURIComponent(caseId) + '/duplicates');
      if (this.active && seq === this.sequence) {
        this.data.set(result && Array.isArray(result.candidates) ? result : { caseId, reportId: this.reportId(), candidates: [] });
      }
    } catch (error) {
      if (this.active && seq === this.sequence) {
        this.data.set(null);
        this.loadError.set(errorText(error));
      }
    } finally {
      if (this.active && seq === this.sequence) this.loading.set(false);
    }
  }
}

import { DatePipe } from '@angular/common';
import { Component, DestroyRef, effect, inject, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { CaseComment, DashboardApi, Page, errorText } from './dashboard-api';
import { reportDetailText } from './report-detail-text';

@Component({
  selector: 'dashboard-report-comments',
  imports: [DatePipe, FormsModule],
  templateUrl: './report-comments.html',
  styleUrl: './report-comments.scss',
})
export class ReportComments {
  private readonly api = inject(DashboardApi);
  private sequence = 0;
  private active = true;
  readonly caseId = input.required<string>();
  readonly copy = reportDetailText.comments;
  readonly history = signal<Page<CaseComment> | null>(null);
  readonly loading = signal(true);
  readonly loadError = signal('');
  readonly saving = signal(false);
  readonly submitError = signal('');
  readonly feedback = signal('');
  readonly user = this.api.user;
  draft = '';

  constructor() {
    effect(() => {
      const id = this.caseId();
      this.draft = '';
      this.submitError.set('');
      this.feedback.set('');
      void this.load(id, 0);
    });
    inject(DestroyRef).onDestroy(() => { this.active = false; });
  }

  goTo(page: number): void { void this.load(this.caseId(), page); }

  async submit(): Promise<void> {
    const message = this.draft.trim();
    if (!message || this.saving()) return;
    const id = this.caseId();
    this.saving.set(true);
    this.submitError.set('');
    this.feedback.set('');
    try {
      await this.api.addComment(id, message);
      if (!this.active || id !== this.caseId()) return;
      this.draft = '';
      this.feedback.set(this.copy.saved);
      await this.load(id, this.history()?.page ?? 0, true);
    } catch (error) {
      if (this.active && id === this.caseId()) this.submitError.set(errorText(error));
    } finally {
      if (this.active) this.saving.set(false);
    }
  }

  private async load(id: string, page: number, latest = false): Promise<void> {
    const sequence = ++this.sequence;
    this.loading.set(true);
    this.loadError.set('');
    try {
      let history = await this.api.comments(id, page);
      if (!this.active || sequence !== this.sequence) return;
      if (latest && history.totalPages > 0 && history.page !== history.totalPages - 1) {
        history = await this.api.comments(id, history.totalPages - 1);
      }
      if (this.active && sequence === this.sequence) this.history.set(history);
    } catch (error) {
      if (this.active && sequence === this.sequence) {
        this.history.set(null);
        this.loadError.set(errorText(error));
      }
    } finally {
      if (this.active && sequence === this.sequence) this.loading.set(false);
    }
  }
}

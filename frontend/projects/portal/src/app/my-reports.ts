import { categoryName } from 'shared';
import { Component, DestroyRef, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { RouterLink } from '@angular/router';
import { MatButtonModule } from '@angular/material/button';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatProgressBarModule } from '@angular/material/progress-bar';
import { MatSelectModule } from '@angular/material/select';
import { Subscription } from 'rxjs';
import { PortalReportsApi, ReportPage, ReportStatus, reportDate, reportError, reportStatuses, statusTone } from './portal-reports-api';

@Component({
  imports: [RouterLink, MatButtonModule, MatFormFieldModule, MatProgressBarModule, MatSelectModule],
  templateUrl: './my-reports.html',
})
export class MyReportsPage {
  readonly categoryName = categoryName;

  private readonly api = inject(PortalReportsApi);
  private readonly destroy = inject(DestroyRef);
  private request?: Subscription;
  readonly status = signal<ReportStatus | ''>('');
  readonly page = signal(0);
  readonly result = signal<ReportPage | null>(null);
  readonly error = signal('');
  readonly loading = signal(true);
  readonly labels = reportStatuses;
  readonly statuses = Object.keys(reportStatuses) as ReportStatus[];
  readonly date = reportDate;
  readonly tone = statusTone;

  constructor() {
    this.load();
  }

  filter(status: ReportStatus | ''): void {
    this.status.set(status);
    this.load(0);
  }

  load(page = this.page()): void {
    this.request?.unsubscribe();
    this.page.set(page);
    this.loading.set(true);
    this.error.set('');
    this.result.set(null);
    this.request = this.api.mine(page, this.status()).pipe(takeUntilDestroyed(this.destroy)).subscribe({
      next: result => {
        this.result.set(result);
        this.loading.set(false);
      },
      error: error => {
        this.error.set(reportError(error));
        this.loading.set(false);
      },
    });
  }
}

import { categoryName } from 'shared';
import { Component, DestroyRef, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { ActivatedRoute, RouterLink } from '@angular/router';
import { MatButtonModule } from '@angular/material/button';
import { MatProgressBarModule } from '@angular/material/progress-bar';
import { Subject, startWith, switchMap, catchError, of, tap } from 'rxjs';
import { PortalReportsApi, ReportDetail, reportDate, reportError, reportStatuses, statusTone } from './portal-reports-api';

@Component({
  imports: [RouterLink, MatButtonModule, MatProgressBarModule],
  templateUrl: './citizen-report-detail.html',
})
export class CitizenReportDetailPage {
  readonly categoryName = categoryName;

  private readonly api = inject(PortalReportsApi);
  private readonly route = inject(ActivatedRoute);
  private readonly destroy = inject(DestroyRef);
  private readonly reload = new Subject<void>();
  readonly report = signal<ReportDetail | null>(null);
  readonly error = signal('');
  readonly failedPhotos = signal<ReadonlySet<string>>(new Set());
  readonly loading = signal(true);
  readonly labels = reportStatuses;
  readonly severities = { LOW: 'Faible', MEDIUM: 'Moyenne', HIGH: 'Élevée', CRITICAL: 'Critique' };
  readonly tone = statusTone;
  readonly date = reportDate;

  constructor() {
    this.route.paramMap.pipe(
      switchMap(params => this.reload.pipe(
        startWith(undefined),
        tap(() => {
          this.loading.set(true);
          this.error.set('');
          this.report.set(null);
          this.failedPhotos.set(new Set());
        }),
        switchMap(() => this.api.detail(params.get('id') ?? '').pipe(
          catchError(error => {
            this.error.set(reportError(error));
            return of(null);
          }),
        )),
      )),
      takeUntilDestroyed(this.destroy),
    ).subscribe(report => {
      this.report.set(report);
      this.loading.set(false);
    });
  }

  refresh(): void {
    this.reload.next();
  }

  photoFailed(id: string): void {
    this.failedPhotos.update(ids => new Set([...ids, id]));
  }
}

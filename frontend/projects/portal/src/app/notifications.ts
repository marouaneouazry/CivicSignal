import { DatePipe } from '@angular/common';
import { Component, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { MatButtonModule } from '@angular/material/button';
import { Subject, switchMap, catchError, of } from 'rxjs';
import { CitizenInbox, NoticePage } from './citizen-inbox';

@Component({
  imports: [DatePipe, MatButtonModule],
  template: `
    <section class="container block stack">
      <div class="page-heading">
        <h1>Notifications</h1>
        <button mat-stroked-button (click)="load(page())" [disabled]="busy()">Actualiser</button>
      </div>
      @if (error()) { <p role="alert">{{error()}}</p> }
      @if (busy()) { <p role="status">Chargement…</p> }
      @if (result(); as data) {
        @for (notice of data.items; track notice.id) {
          <article class="card stack">
            <h2>{{notice.title}}</h2>
            <time [attr.datetime]="notice.createdAt">{{notice.createdAt | date:'dd/MM/yyyy HH:mm'}}</time>
            <p>{{notice.message}}</p>
            @if (!notice.read) {
              <button mat-stroked-button [disabled]="busy()" (click)="load(page(), notice.id)">Marquer comme lue</button>
            }
          </article>
        } @empty { <p>Aucune notification.</p> }
        @if (data.totalPages > 1) {
          <nav class="report-pagination" aria-label="Pages des notifications">
            <button mat-button [disabled]="busy() || !data.page" (click)="load(data.page - 1)">Précédente</button>
            <span>{{data.page + 1}} / {{data.totalPages}}</span>
            <button mat-button [disabled]="busy() || data.page + 1 >= data.totalPages" (click)="load(data.page + 1)">Suivante</button>
          </nav>
        }
      }
    </section>`,
})
export class NotificationsPage {
  private readonly inbox = inject(CitizenInbox);
  private readonly requests = new Subject<string | null>();
  readonly result = signal<NoticePage | null>(null);
  readonly error = signal('');
  readonly busy = signal(false);
  readonly page = signal(0);

  constructor() {
    this.requests.pipe(
      switchMap(id => (id ? this.inbox.markRead(id) : of<void>(undefined)).pipe(
        switchMap(() => this.inbox.list(this.page())),
        catchError(() => of(null)),
      )),
      takeUntilDestroyed(),
    ).subscribe(data => {
      this.busy.set(false);
      if (data) {
        this.result.set(data);
        this.inbox.refreshIndicator();
      } else {
        this.error.set('Notifications indisponibles. Actualisez la liste.');
      }
    });
    this.load(0);
  }

  load(page: number, id: string | null = null) {
    this.page.set(page);
    this.busy.set(true);
    this.error.set('');
    this.requests.next(id);
  }
}

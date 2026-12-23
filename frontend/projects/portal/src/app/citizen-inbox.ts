import { HttpClient } from '@angular/common/http';
import { Injectable, effect, inject, signal } from '@angular/core';
import { PORTAL_API, PortalSession } from './portal-session';

interface Notice {
  id: string;
  title: string;
  message: string;
  read: boolean;
  createdAt: string;
}

export interface NoticePage {
  items: Notice[];
  page: number;
  totalPages: number;
}

@Injectable({ providedIn: 'root' })
export class CitizenInbox {
  private readonly http = inject(HttpClient);
  private readonly url = inject(PORTAL_API) + '/notifications';
  private readonly session = inject(PortalSession);
  private readonly revision = signal(0);
  readonly unread = signal(false);

  constructor() {
    effect(cleanup => {
      this.revision();
      this.unread.set(false);
      if (!this.session.user()) return;
      const request = this.http.get<NoticePage>(this.url, {params: {read: false, size: 1}})
        .subscribe({next: page => this.unread.set(page.items.length > 0), error: () => this.unread.set(false)});
      cleanup(() => request.unsubscribe());
    });
  }

  refreshIndicator() {
    this.revision.update(value => value + 1);
  }

  list(page: number) {
    return this.http.get<NoticePage>(this.url, {params: {page}});
  }

  markRead(id: string) {
    return this.http.put<void>(this.url + '/' + encodeURIComponent(id) + '/read', null);
  }
}

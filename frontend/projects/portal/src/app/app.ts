import { Component, effect, inject, signal } from '@angular/core';
import { Router, RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { MatButtonModule } from '@angular/material/button';
import { MatIconModule } from '@angular/material/icon';
import { AccountMenuComponent } from 'shared';
import { protectedDestination } from './portal-auth';
import { CitizenInbox } from './citizen-inbox';
import { PortalSession } from './portal-session';

@Component({
  selector: 'app-root',
  imports: [RouterOutlet, RouterLink, RouterLinkActive, MatButtonModule, MatIconModule, AccountMenuComponent],
  templateUrl: './app.html',
})
export class App {
  readonly inbox = inject(CitizenInbox);
  readonly session = inject(PortalSession);
  private readonly router = inject(Router);
  readonly signingOut = signal(false);
  readonly logoutFailed = signal(false);

  constructor() {
    void this.session.restore();
    effect(() => {
      if (this.session.user()) this.logoutFailed.set(false);
      if (!this.session.notice()) return;
      const destination = protectedDestination(this.router.url);
      if (destination) void this.router.navigate(['/connexion'], { queryParams: { retour: destination } });
    });
  }

  async signOut(): Promise<void> {
    this.signingOut.set(true);
    this.logoutFailed.set(false);
    try {
      const logout = this.session.logout();
      void this.router.navigate(['/connexion']);
      await logout;
    } catch {
      this.logoutFailed.set(true);
    } finally {
      this.signingOut.set(false);
    }
  }
}

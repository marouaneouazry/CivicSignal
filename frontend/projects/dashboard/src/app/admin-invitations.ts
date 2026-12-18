import { DatePipe } from '@angular/common';
import { Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { AdminApi, adminError, Invitation, IssuedInvitation, invitationStateNames, StaffRole, staffRoleNames } from './admin-api';
import { AdminPager } from './admin-pager';

@Component({
  imports: [DatePipe, FormsModule, AdminPager],
  template: `
    <div class="admin-grid">
      <section class="card stack" [attr.aria-busy]="loading()">
        <h2 i18n>Invitations du personnel</h2>
        @if(loadError()){<p role="alert">{{loadError()}}</p><button type="button" (click)="load(page())" i18n>Réessayer</button>}
        @else if(loading()){<p role="status" i18n>Chargement…</p>}
        @else if(!items().length){<p i18n>Aucune invitation enregistrée.</p>}
        <ul class="admin-list">
          @for(item of items(); track item.id){
            <li>
              <div><strong>{{item.email}}</strong><small>{{roles[item.role]}} · {{states[item.state]}}</small>
                <small i18n>Expire le {{item.expiresAt | date:'dd/MM/yyyy HH:mm'}}</small>
              </div>
              @if(item.state!=='ACCEPTED'){
                <div class="admin-actions">
                  @if(item.state==='PENDING'){
                    <button type="button" [disabled]="busy() || loading()" (click)="revoke(item.id)" i18n>Révoquer</button>
                  }
                  <button type="button" [disabled]="busy() || loading()" (click)="reissue(item.id)" i18n>Réémettre</button>
                </div>
              }
            </li>
          }
        </ul>
        <dashboard-admin-pager [page]="page()" [total]="total()" [busy]="loading() || busy()" (choose)="load($event)" />
      </section>
      <section class="card stack">
        <h2 i18n>Envoyer une invitation</h2>
        <form class="stack" #form="ngForm" (ngSubmit)="issue()">
          <label><span i18n>Adresse e-mail du personnel</span>
            <input name="email" type="email" [(ngModel)]="email" required email maxlength="254"></label>
          <label><span i18n>Rôle invité</span><select name="role" [(ngModel)]="role">
            <option value="AGENT" i18n>Agent</option><option value="MANAGER" i18n>Responsable</option>
          </select></label>
          @if(form.dirty && form.invalid){<p role="status" i18n>Saisissez une adresse e-mail valide.</p>}
          <button type="submit" class="admin-primary" [disabled]="busy() || loading() || form.invalid" i18n>Créer l’invitation</button>
        </form>
        @if(error()){<p role="alert">{{error()}}</p>}
        @if(revoked()){<p role="status" i18n>Invitation révoquée.</p>}
        @if(issued(); as current){
          <div class="stack admin-inset">
            <p role="status" i18n>Invitation prête pour {{current.invitation.email}}.</p>
            <p i18n>Communiquez ce code par un canal privé. L’invité le saisira dans « J’ai reçu une invitation ». Le code disparaît lorsque vous quittez cette page.</p>
            <label><span i18n>Code d’invitation à transmettre</span>
              <input readonly autocomplete="off" spellcheck="false" dir="ltr" [value]="current.token"></label>
            <button type="button" (click)="issued.set(null)" i18n>Masquer le code</button>
          </div>
        }
      </section>
    </div>
  `,
})
export class AdminInvitations {
  private readonly api = inject(AdminApi);
  readonly roles = staffRoleNames;
  readonly states = invitationStateNames;
  readonly items = signal<Invitation[]>([]);
  readonly page = signal(0);
  readonly total = signal(0);
  readonly loading = signal(false);
  readonly loadError = signal('');
  readonly busy = signal(false);
  readonly error = signal('');
  readonly revoked = signal(false);
  readonly issued = signal<IssuedInvitation | null>(null);
  email = '';
  role: StaffRole = 'AGENT';

  constructor() { void this.load(0); }
  async load(page: number) {
    if (this.loading()) return;
    this.loading.set(true); this.loadError.set('');
    try {
      const result = await this.api.invitations(page);
      this.items.set(result.items); this.page.set(result.page); this.total.set(result.totalPages);
    } catch (error) { this.loadError.set(adminError(error)); }
    finally { this.loading.set(false); }
  }
  issue() { return this.change(0, async () => { this.issued.set(await this.api.issue(this.email.trim(), this.role)); this.email = ''; }); }
  reissue(id: string) { return this.change(0, async () => this.issued.set(await this.api.reissue(id))); }
  revoke(id: string) { return this.change(this.page(), async () => { await this.api.revokeInvitation(id); this.revoked.set(true); }); }

  private async change(page: number, action: () => Promise<void>) {
    if (this.busy() || this.loading()) return;
    this.busy.set(true); this.error.set(''); this.issued.set(null); this.revoked.set(false);
    try { await action(); await this.load(page); }
    catch (error) { this.error.set(adminError(error)); }
    finally { this.busy.set(false); }
  }
}

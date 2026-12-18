import { Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { AdminApi, adminError, DepartmentView, StaffAccount, StaffRole, staffRoleNames } from './admin-api';
import { AdminPager } from './admin-pager';

@Component({
  imports: [FormsModule, RouterLink, AdminPager],
  template: `
    <div class="admin-grid">
      <section class="card stack" [attr.aria-busy]="loading()">
        <div class="admin-actions admin-heading"><h2 i18n>Personnel municipal</h2>
          <a routerLink="../invitations" i18n>Inviter un membre</a>
        </div>
        <div class="admin-actions">
          <label><span i18n>Filtrer par rôle</span><select [ngModel]="filterRole" (ngModelChange)="filterRole=$event; load(0)">
            <option value="" i18n>Tous les rôles</option><option value="MANAGER" i18n>Responsables</option><option value="AGENT" i18n>Agents</option>
          </select></label>
          <label><span i18n>Filtrer par état</span><select [ngModel]="filterEnabled" (ngModelChange)="filterEnabled=$event; load(0)">
            <option value="" i18n>Tous les états</option><option value="true" i18n>Actifs</option><option value="false" i18n>Inactifs</option>
          </select></label>
        </div>
        @if(loadError()){<p role="alert">{{loadError()}}</p><button type="button" (click)="load(page())" i18n>Réessayer</button>}
        @else if(loading()){<p role="status" i18n>Chargement…</p>}
        @else if(!items().length){<p i18n>Aucun membre du personnel pour ces filtres.</p>}
        <ul class="admin-list">
          @for(item of items(); track item.id){
            <li><div><strong>{{item.firstName}} {{item.lastName}}</strong><small>{{item.email}}</small>
              <span>{{roles[item.roles[0]]}}</span>
              @if(item.enabled){<span class="admin-state" i18n>Actif</span>}
              @else{<span class="admin-state inactive" i18n>Inactif</span>}
            </div>
            <button type="button" (click)="edit(item)" [disabled]="busy()" i18n>Gérer</button></li>
          }
        </ul>
        <dashboard-admin-pager [page]="page()" [total]="total()" [busy]="loading() || busy()" (choose)="load($event)" />
      </section>
      <section class="card stack">
        @if(selected(); as user){
          <h2>{{user.firstName}} {{user.lastName}}</h2>
          <p>{{user.email}}</p>
          <form class="stack" #form="ngForm" (ngSubmit)="saveProfile(user)">
            <h3 i18n>Profil</h3>
            <label><span i18n>Prénom</span><input name="firstName" [(ngModel)]="firstName" maxlength="100" required></label>
            <label><span i18n>Nom</span><input name="lastName" [(ngModel)]="lastName" maxlength="100" required></label>
            <label><span i18n>Téléphone</span><input name="phone" type="tel" [(ngModel)]="phone" maxlength="32" [pattern]="phonePattern"></label>
            @if(form.dirty && form.invalid){<p role="status" i18n>Vérifiez le nom, le prénom et le format du téléphone.</p>}
            <button class="admin-primary" type="submit" [disabled]="busy() || form.invalid || !firstName.trim() || !lastName.trim()" i18n>Enregistrer le profil</button>
          </form>
          <div class="stack admin-inset">
            <h3 i18n>Rôle et service</h3>
            <label><span i18n>Rôle du compte</span><select [(ngModel)]="role">
              <option value="MANAGER" i18n>Responsable</option><option value="AGENT" i18n>Agent</option>
            </select></label>
            <button type="button" [disabled]="busy() || role===user.roles[0]" (click)="saveRole(user)" i18n>Modifier le rôle</button>
            @if(departmentError()){<p role="alert">{{departmentError()}}</p>
              <button type="button" (click)="loadDepartments()" [disabled]="departmentsLoading()" i18n>Recharger les services</button>}
            @if(departmentsLoading()){<p role="status" i18n>Chargement des services…</p>}
            <label><span i18n>Service du compte</span><select [(ngModel)]="department" [disabled]="departmentsLoading()">
              <option value="" i18n>Choisir un service actif</option>
              @if(user.departmentId && !hasActiveDepartment(user.departmentId)){
                <option [value]="user.departmentId" i18n>Service actuel indisponible</option>
              }
              @for(item of departments(); track item.id){<option [value]="item.id">{{item.name}}</option>}
            </select></label>
            @if(!departmentsLoading() && !departmentError() && !departments().length){<p i18n>Aucun service actif.</p>}
            <button type="button" [disabled]="busy() || !department || department===user.departmentId" (click)="saveDepartment(user)" i18n>Enregistrer le service</button>
          </div>
          <div class="stack admin-inset">
            @if(user.enabled){
              <button type="button" [disabled]="busy()" (click)="setEnabled(user, false)" i18n>Désactiver le compte</button>
            }@else{
              @if(!hasActiveDepartment(user.departmentId)){<p i18n>Enregistrez un service actif avant d’activer ce compte.</p>}
              <button type="button" [disabled]="busy() || !hasActiveDepartment(user.departmentId)" (click)="setEnabled(user, true)" i18n>Activer le compte</button>
            }
            <button type="button" [disabled]="busy()" (click)="revokeSessions(user)" i18n>Révoquer les sessions</button>
          </div>
          @if(error()){<p role="alert">{{error()}}</p>}
          @if(saved()){<p role="status" i18n>Modification enregistrée.</p>}
        }@else{<p i18n>Sélectionnez un membre du personnel pour gérer son compte.</p>}
      </section>
    </div>
  `,
})
export class AdminStaff {
  private readonly api = inject(AdminApi);
  readonly roles = staffRoleNames;
  readonly phonePattern = '\\+?[0-9][0-9 .()\\-]*';
  readonly items = signal<StaffAccount[]>([]);
  readonly selected = signal<StaffAccount | null>(null);
  readonly departments = signal<DepartmentView[]>([]);
  readonly departmentsLoading = signal(false);
  readonly departmentError = signal('');
  readonly page = signal(0);
  readonly total = signal(0);
  readonly loading = signal(false);
  readonly loadError = signal('');
  readonly busy = signal(false);
  readonly error = signal('');
  readonly saved = signal(false);
  private loadVersion = 0;
  filterRole = ''; filterEnabled = '';
  firstName = ''; lastName = ''; phone = ''; department = '';
  role: StaffRole = 'AGENT';

  constructor() { void this.load(0); void this.loadDepartments(); }

  async load(page: number) {
    const version = ++this.loadVersion;
    this.loading.set(true); this.loadError.set('');
    const filters: Record<string, string> = {};
    if (this.filterRole) filters['role'] = this.filterRole;
    if (this.filterEnabled) filters['enabled'] = this.filterEnabled;
    try {
      const result = await this.api.staff(page, filters);
      if (version === this.loadVersion) {
        this.items.set(result.items); this.page.set(result.page); this.total.set(result.totalPages);
      }
    } catch (error) { if (version === this.loadVersion) this.loadError.set(adminError(error)); }
    finally { if (version === this.loadVersion) this.loading.set(false); }
  }

  async loadDepartments() {
    this.departmentsLoading.set(true); this.departmentError.set('');
    try {
      const items: DepartmentView[] = [];
      let page = 0, result;
      do {
        result = await this.api.departments(page++, 100);
        items.push(...result.items.filter(item => item.active));
      } while (page < result.totalPages);
      this.departments.set(items);
    } catch (error) {
      this.departments.set([]); this.departmentError.set(adminError(error));
    } finally { this.departmentsLoading.set(false); }
  }

  hasActiveDepartment(id?: string | null) { return this.departments().some(item => item.id === id); }
  edit(user: StaffAccount) { this.show(user); this.error.set(''); this.saved.set(false); }
  private show(user: StaffAccount) {
    this.selected.set(user); this.firstName = user.firstName; this.lastName = user.lastName;
    this.phone = user.phone ?? ''; this.role = user.roles[0]; this.department = user.departmentId ?? '';
  }

  saveProfile(user: StaffAccount) {
    return this.change(() => this.api.profile(user.id, {
      firstName: this.firstName.trim(), lastName: this.lastName.trim(), phone: this.phone.trim() || null, enabled: user.enabled,
    }));
  }
  saveDepartment(user: StaffAccount) { return this.change(() => this.api.department(user.id, this.department)); }
  saveRole(user: StaffAccount) { return this.change(() => this.api.role(user.id, this.role)); }
  setEnabled(user: StaffAccount, enabled: boolean) {
    return this.change(() => this.api.profile(user.id, {
      firstName: user.firstName, lastName: user.lastName, phone: user.phone ?? null, enabled,
    }));
  }
  revokeSessions(user: StaffAccount) { return this.change(() => this.api.revokeSessions(user.id)); }

  private async change(action: () => Promise<StaffAccount | void>) {
    if (this.busy()) return;
    this.busy.set(true); this.error.set(''); this.saved.set(false);
    try {
      const updated = await action();
      if (updated) this.show(updated);
      this.saved.set(true);
      await this.load(this.page());
    } catch (error) { this.error.set(adminError(error)); }
    finally { this.busy.set(false); }
  }
}

import { Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute } from '@angular/router';
import { AdminApi, adminError } from './admin-api';
import { AdminPager } from './admin-pager';

interface Entry { id?: string; name: string; detail: string; code: string; active: boolean }
const emptyEntry = (): Entry => ({ name: '', detail: '', code: '', active: true });

@Component({
  imports: [FormsModule, AdminPager],
  template: `
    <div class="admin-grid">
      <section class="card stack" [attr.aria-busy]="loading()">
        <div class="admin-actions admin-heading">
          @if(categories){<h2 i18n>Catégories</h2>}@else{<h2 i18n>Services municipaux</h2>}
          <button type="button" (click)="edit()" [disabled]="busy()" i18n>Nouveau</button>
        </div>
        @if(loadError()){
          <p role="alert">{{loadError()}}</p>
          <button type="button" (click)="load(page())" i18n>Réessayer</button>
        }@else if(loading()){<p role="status" i18n>Chargement…</p>}
        @else if(!items().length){<p i18n>Aucun élément enregistré.</p>}
        @else {
          <ul class="admin-list">
            @for(item of items(); track item.id){
              <li>
                <div><strong>{{item.name}}</strong>
                  @if(categories){<small>{{item.code}}</small>}
                  @if(item.active){<span class="admin-state" i18n>Actif</span>}
                  @else{<span class="admin-state inactive" i18n>Inactif</span>}
                </div>
                <button type="button" (click)="edit(item)" [disabled]="busy()" i18n>Modifier</button>
              </li>
            }
          </ul>
        }
        <dashboard-admin-pager [page]="page()" [total]="total()" [busy]="loading() || busy()" (choose)="load($event)" />
      </section>
      <section class="card stack">
        @if(draft.id){<h2 i18n>Modifier la fiche</h2>}@else{<h2 i18n>Créer une fiche</h2>}
        <form class="stack" #form="ngForm" (ngSubmit)="save()">
          @if(categories){
            <label><span i18n>Code</span><input name="code" [(ngModel)]="draft.code"
              required maxlength="64" pattern="[A-Z][A-Z0-9_]*" [readonly]="!!draft.id" spellcheck="false"></label>
            <small i18n>Majuscules, chiffres et tirets bas. Le code reste fixe après création.</small>
          }
          <label><span i18n>Nom</span><input name="name" [(ngModel)]="draft.name" required maxlength="150"></label>
          @if(!categories){
            <label><span i18n>Description</span><textarea name="description" [(ngModel)]="draft.detail" maxlength="1000"></textarea></label>
          }
          <label class="admin-check"><input name="active" type="checkbox" [(ngModel)]="draft.active">
            <span i18n>Actif</span></label>
          @if(form.dirty && form.invalid){<p role="status" i18n>Vérifiez le nom et le format des champs obligatoires.</p>}
          <button class="admin-primary" type="submit" [disabled]="busy() || loading() || form.invalid || !draft.name.trim()" i18n>Enregistrer</button>
        </form>
        @if(categories){
          <aside class="stack admin-inset">
            <h3 i18n>Catalogue initial</h3>
            <p i18n>Ajoute les catégories de départ manquantes. Les fiches existantes conservent leur état et leur libellé.</p>
            <button type="button" [disabled]="busy() || loading()" (click)="importStarter()" i18n>Importer le catalogue initial</button>
          </aside>
        }
        @if(error()){<p role="alert">{{error()}}</p>}
        @if(saved()){<p role="status" i18n>Fiche enregistrée.</p>}
        @if(imported(); as result){<p role="status" i18n>Import terminé. {{result.created}} ajoutées, {{result.existing}} déjà présentes.</p>}
      </section>
    </div>
  `,
})
export class AdminCatalog {
  private readonly api = inject(AdminApi);
  readonly categories = inject(ActivatedRoute).snapshot.data['kind'] === 'categories';
  readonly items = signal<Entry[]>([]);
  readonly loading = signal(false);
  readonly loadError = signal('');
  readonly page = signal(0);
  readonly total = signal(0);
  readonly busy = signal(false);
  readonly error = signal('');
  readonly saved = signal(false);
  readonly imported = signal<{ created: number; existing: number } | null>(null);
  draft = emptyEntry();

  constructor() { void this.load(0); }

  async load(page: number) {
    if (this.loading()) return;
    this.loading.set(true);
    this.loadError.set('');
    try {
      const response = this.categories ? await this.api.categories(page) : await this.api.departments(page);
      this.items.set(response.items.map(item => 'code' in item
        ? { id: item.id, name: item.label, code: item.code, detail: '', active: item.active }
        : { id: item.id, name: item.name, code: '', detail: item.description ?? '', active: item.active }));
      this.page.set(response.page);
      this.total.set(response.totalPages);
    } catch (error) {
      this.loadError.set(adminError(error));
    } finally { this.loading.set(false); }
  }

  edit(item?: Entry) {
    this.draft = item ? { ...item } : emptyEntry();
    this.error.set(''); this.saved.set(false); this.imported.set(null);
  }

  async save() {
    const { id, name, detail, code, active } = this.draft;
    if (this.busy() || !name.trim() || (this.categories && !/^[A-Z][A-Z0-9_]{0,63}$/.test(code))) return;
    await this.change(async () => {
      const result = this.categories
        ? await this.api.saveCategory({ code, label: name.trim(), active }, id)
        : await this.api.saveDepartment({ name: name.trim(), description: detail.trim() || null, active }, id);
      this.draft = { ...this.draft, id: result.id };
      this.saved.set(true);
      await this.load(id ? this.page() : 0);
    });
  }

  importStarter() {
    return this.change(async () => {
      this.imported.set(await this.api.importCategories());
      await this.load(0);
    });
  }

  private async change(action: () => Promise<void>) {
    if (this.busy() || this.loading()) return;
    this.busy.set(true); this.error.set(''); this.saved.set(false); this.imported.set(null);
    try { await action(); } catch (error) { this.error.set(adminError(error)); }
    finally { this.busy.set(false); }
  }
}

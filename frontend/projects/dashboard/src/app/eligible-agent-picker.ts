import { Component, effect, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { adminError } from './admin-api';
import { AdminPager } from './admin-pager';
import { DashboardApi, EligibleAgent } from './dashboard-api';

const pageSize = 20;
const normalize = (value: string) => value.normalize('NFD').replace(/\p{M}/gu, '').toLocaleLowerCase('fr');

@Component({
  selector: 'dashboard-eligible-agent-picker',
  imports: [FormsModule, AdminPager],
  template: `
    @if(department()){
      <div class="stack" [attr.aria-busy]="loading()">
        <form class="admin-actions" (ngSubmit)="search()">
          <label><span i18n>Rechercher un agent</span>
            <input type="search" name="agentSearch" [(ngModel)]="query" maxlength="100" autocomplete="off"></label>
          <button type="submit" i18n>Rechercher</button>
          @if(query || searching()){<button type="button" (click)="clearSearch()" i18n>Effacer la recherche</button>}
        </form>
        @if(loading()){<p role="status" i18n>Chargement des agents…</p>}
        @else if(error()){<p role="alert">{{error()}}</p><button type="button" (click)="load(page())" i18n>Réessayer</button>}
        @else if(!items().length){
          @if(searching()){<p role="status" i18n>Aucun agent ne correspond à cette recherche.</p>}
          @else{<p role="status" i18n>Aucun agent habilité dans ce service.</p>}
        }@else{
          <fieldset class="admin-agent-list">
            <legend i18n>Agents habilités</legend>
            @for(item of items(); track item.id){
              <label class="admin-check"><input name="eligibleAgent" type="radio" [value]="item.id"
                [checked]="choice()?.id===item.id" (change)="select(item)" [disabled]="disabled()">
                <span>{{item.firstName}} {{item.lastName}}</span></label>
            }
          </fieldset>
          <dashboard-admin-pager [page]="page()" [total]="total()" [busy]="loading()" (choose)="load($event)" />
        }
        @if(choice(); as agent){<p role="status" i18n>Agent sélectionné : {{agent.firstName}} {{agent.lastName}}</p>}
      </div>
    }@else{<p i18n>Choisissez un service pour afficher ses agents.</p>}
  `,
})
export class EligibleAgentPicker {
  private readonly api = inject(DashboardApi);
  readonly department = input.required<string>();
  readonly disabled = input(false);
  readonly selected = output<string>();
  readonly choice = signal<EligibleAgent | null>(null);
  readonly items = signal<EligibleAgent[]>([]);
  readonly page = signal(0);
  readonly total = signal(0);
  readonly error = signal('');
  readonly loading = signal(false);
  readonly searching = signal(false);
  private searchText = '';
  private matches: EligibleAgent[] | null = null;
  private version = 0;
  query = '';

  constructor() {
    effect(onCleanup => {
      const department = this.department();
      this.query = ''; this.searchText = ''; this.matches = null;
      this.searching.set(false); this.choice.set(null);
      this.items.set([]); this.total.set(0);
      if (department) void this.load(0);
      onCleanup(() => { this.version++; });
    });
  }

  select(agent: EligibleAgent) {
    this.choice.set(agent);
    this.selected.emit(agent.id);
  }

  search() {
    this.searchText = normalize(this.query.trim());
    this.matches = null;
    this.searching.set(!!this.searchText);
    return this.load(0);
  }

  clearSearch() { this.query = ''; return this.search(); }

  async load(page: number) {
    const department = this.department();
    if (!department) return;
    const version = ++this.version;
    const query = this.searchText;
    const current = () => version === this.version && department === this.department();
    this.loading.set(true);
    this.error.set('');
    this.page.set(page);
    try {
      if (query) {
        if (!this.matches) {
          const matches: EligibleAgent[] = [];
          let index = 0, result;
          do {
            result = await this.api.eligibleAgents(department, index++, 100);
            if (!current()) return;
            matches.push(...result.items.filter(agent =>
              normalize(agent.firstName + ' ' + agent.lastName).includes(query) ||
              normalize(agent.lastName + ' ' + agent.firstName).includes(query)));
          } while (index < result.totalPages);
          this.matches = matches;
        }
        this.items.set(this.matches.slice(page * pageSize, (page + 1) * pageSize));
        this.total.set(Math.ceil(this.matches.length / pageSize));
      } else {
        const result = await this.api.eligibleAgents(department, page, pageSize);
        if (!current()) return;
        this.items.set(result.items); this.total.set(result.totalPages);
      }
    } catch (error) {
      if (current()) { this.items.set([]); this.total.set(0); this.error.set(adminError(error)); }
    } finally { if (current()) this.loading.set(false); }
  }
}

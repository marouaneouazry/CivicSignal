import { Component, DestroyRef, inject, signal, viewChild } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { CASABLANCA, LocationGeocoder, Place } from 'shared';
import { HttpErrorResponse } from '@angular/common/http';
import { Category, DashboardApi, Department, errorText, priorities, statusLabel } from './dashboard-api';
import { MunicipalMap } from './municipal-map';
import { MapBounds, ReportMapPoint, categorySymbols, mapStatuses, reportCoordinate, statusClass } from './municipal-map-data';

type Filters = { categoryCode: string; status: string; priority: string; departmentId: string; from: string; to: string };
const emptyFilters = (): Filters => ({ categoryCode: '', status: '', priority: '', departmentId: '', from: '', to: '' });

@Component({ imports: [FormsModule, RouterLink, MunicipalMap], templateUrl: './reports-map.html', styleUrl: './reports-map.scss' })
export class ReportsMapPage {
  protected readonly api = inject(DashboardApi);
  protected readonly geocoder = inject(LocationGeocoder);
  private readonly map = viewChild.required(MunicipalMap);
  private readonly destroy = inject(DestroyRef);
  private bounds?: MapBounds;
  private activeFilters = emptyFilters();
  private timer?: ReturnType<typeof setTimeout>;
  private sequence = 0;
  private searchController?: AbortController;
  private addressController?: AbortController;
  protected readonly filtersOpen = signal(false);
  protected filters = emptyFilters();
  protected query = '';
  protected readonly statuses = mapStatuses;
  protected readonly statusLabel = statusLabel;
  protected readonly statusClass = statusClass;
  protected readonly priorities = priorities;
  protected readonly categorySymbols = categorySymbols;
  protected readonly categories = signal<Category[]>([]);
  protected readonly departments = signal<Department[]>([]);
  protected readonly optionsProblem = signal(false);
  protected readonly points = signal<ReportMapPoint[]>([]);
  protected readonly group = signal<readonly ReportMapPoint[]>([]);
  protected readonly selection = signal<ReportMapPoint | null>(null);
  protected readonly loading = signal(true);
  protected readonly error = signal('');
  protected readonly filterError = signal('');
  protected readonly places = signal<readonly Place[]>([]);
  protected readonly searchMessage = signal('');
  protected readonly address = signal('');
  protected readonly addressMessage = signal('');
  protected readonly addressLoading = signal(false);

  constructor() {
    this.destroy.onDestroy(() => {
      clearTimeout(this.timer);
      this.sequence++;
      this.searchController?.abort();
      this.addressController?.abort();
    });
    void this.api.categories().then(items => this.categories.set(items.filter(c => c.active)))
      .catch(() => this.optionsProblem.set(true));
    if (this.api.manager()) void this.loadDepartments();
  }

  protected setViewport(bounds: MapBounds): void { this.bounds = bounds; this.queueLoad(); }

  protected apply(): void {
    this.filterError.set('');
    if (this.filters.from && this.filters.to && this.filters.from > this.filters.to) {
      this.filterError.set('La date de fin doit être égale ou postérieure à la date de début.');
      return;
    }
    this.activeFilters = { ...this.filters, departmentId: this.api.manager() ? this.filters.departmentId : '' };
    this.queueLoad();
  }

  protected reset(): void { this.filters = emptyFilters(); this.apply(); }
  protected recenter(): void { this.map().focus(CASABLANCA, 12); }
  protected zoomGroup(): void { this.map().zoomGroup(this.group()); }

  protected setQuery(value: string): void {
    this.query = value;
    this.searchController?.abort();
    this.places.set([]);
    this.searchMessage.set('');
  }

  protected async search(): Promise<void> {
    const query = this.query.trim();
    if (query.length < 3) return;
    this.searchController?.abort();
    const request = this.searchController = new AbortController();
    this.places.set([]);
    this.searchMessage.set('Recherche en cours…');
    try {
      const result = await this.geocoder.search(query, request.signal);
      if (request.signal.aborted) return;
      this.places.set(result);
      this.searchMessage.set(result.length ? '' : 'Aucun lieu trouvé. Précisez le quartier ou la ville.');
    } catch {
      if (!request.signal.aborted) this.searchMessage.set('Recherche indisponible. Déplacez la carte pour poursuivre.');
    }
  }

  protected choose(place: Place): void { this.setQuery(place.label); this.map().focus(place); }

  protected select(points: readonly ReportMapPoint[]): void {
    this.group.set(points.length > 1 ? points : []);
    this.selectReport(points.length === 1 ? points[0] : null);
  }

  protected selectReport(point: ReportMapPoint | null): void {
    this.addressController?.abort();
    this.addressLoading.set(false);
    this.address.set('');
    this.addressMessage.set('');
    this.selection.set(point);
  }

  protected async lookupAddress(selected: ReportMapPoint): Promise<void> {
    const point = reportCoordinate(selected);
    if (!point || this.addressLoading()) return;
    this.addressController?.abort();
    const request = this.addressController = new AbortController();
    this.addressLoading.set(true);
    this.addressMessage.set('Recherche de l’adresse…');
    try {
      const place = await this.geocoder.reverse(point, request.signal);
      if (request.signal.aborted) return;
      this.address.set(place?.label ?? '');
      this.addressMessage.set(place ? '' : 'Aucune adresse trouvée pour ce point.');
    } catch {
      if (!request.signal.aborted) this.addressMessage.set('Adresse indisponible. Les coordonnées restent valides.');
    } finally { if (!request.signal.aborted) this.addressLoading.set(false); }
  }

  protected categoryLabel(code?: string | null): string {
    return this.categories().find(c => c.code === code)?.label ?? categorySymbols.find(c => c.code === code)?.label
      ?? code ?? 'Sans catégorie';
  }

  protected queueLoad(): void {
    if (!this.bounds) return;
    clearTimeout(this.timer);
    const sequence = ++this.sequence;
    const bounds = this.bounds;
    this.select([]);
    this.points.set([]);
    this.error.set('');
    this.loading.set(true);
    this.timer = setTimeout(() => void this.load(bounds, sequence), 180);
  }

  private async load(bounds: MapBounds, sequence: number): Promise<void> {
    if (sequence !== this.sequence) return;
    if (bounds.east - bounds.west > 30 || bounds.north - bounds.south > 30) {
      this.error.set('Zoomez pour afficher les signalements dans cette zone.');
      this.loading.set(false);
      return;
    }
    const filters = Object.fromEntries(Object.entries(this.activeFilters).filter(([, value]) => value));
    const area = Object.fromEntries(Object.entries(bounds).map(([key, value]) => [key, String(value)]));
    try {
      const points = await this.api.request<ReportMapPoint[]>('GET', '/reports/map', undefined, { ...area, ...filters });
      if (sequence === this.sequence) this.points.set(points.filter(point => reportCoordinate(point) !== null));
    } catch (failure) {
      if (sequence === this.sequence) this.error.set(failure instanceof HttpErrorResponse && failure.error?.code === 'MAP_VIEW_TOO_WIDE'
        ? 'Zone trop étendue. Zoomez ou réduisez la période.' : errorText(failure));
    } finally { if (sequence === this.sequence) this.loading.set(false); }
  }

  private async loadDepartments(): Promise<void> {
    try {
      const all: Department[] = [];
      let page = 0, result;
      do { result = await this.api.departments(page++); all.push(...result.items); } while (page < result.totalPages);
      this.departments.set(all);
    } catch { this.optionsProblem.set(true); }
  }
}

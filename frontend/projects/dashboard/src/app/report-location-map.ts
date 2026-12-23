import { Component, computed, input, viewChild } from '@angular/core';
import { MunicipalMap } from './municipal-map';
import { coordinate, itinerary, ReportMapPoint } from './municipal-map-data';

@Component({
  selector: 'dashboard-report-location',
  imports: [MunicipalMap],
  template: `
    <section class="stack report-location-map" aria-labelledby="report-location-title">
      <h3 id="report-location-title" i18n>Emplacement</h3>
      @if (point(); as location) {
        <dashboard-municipal-map [compact]="true" [center]="location" [points]="marker()" />
        <p class="muted" dir="ltr">{{ location.lat.toFixed(5) }}, {{ location.lng.toFixed(5) }}</p>
        <div class="row actions">
          <button type="button" (click)="recenter()" i18n>Recentrer sur le signalement</button>
          @if (agent()) {
            <a [href]="directions()" target="_blank" rel="noopener noreferrer" i18n>Ouvrir l’itinéraire (Google Maps)</a>
          }
        </div>
      } @else {
        <p class="muted" i18n>Coordonnées indisponibles pour ce signalement.</p>
      }
    </section>
  `,
})
export class ReportLocationMap {
  readonly reportId = input.required<string>();
  readonly latitude = input.required<number>();
  readonly longitude = input.required<number>();
  readonly status = input.required<string>();
  readonly category = input<string | null>();
  readonly agent = input(false);
  private readonly map = viewChild(MunicipalMap);
  protected readonly point = computed(() => coordinate(this.latitude(), this.longitude()));
  protected readonly marker = computed<ReportMapPoint[]>(() => {
    const point = this.point();
    return point ? [{ reportId: this.reportId(), latitude: point.lat, longitude: point.lng,
      status: this.status(), categoryCode: this.category() }] : [];
  });
  protected readonly directions = computed(() => {
    const point = this.point();
    return point ? itinerary(point) : '';
  });
  protected recenter(): void { const point = this.point(); if (point) this.map()?.focus(point, 16); }
}

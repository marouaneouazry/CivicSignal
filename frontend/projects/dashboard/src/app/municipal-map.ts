import { AfterViewInit, Component, DestroyRef, ElementRef, effect, inject, input, output, signal, viewChild } from '@angular/core';
import * as L from 'leaflet';
import { CASABLANCA, Coordinates } from 'shared';
import { statusLabel } from './dashboard-api';
import { MapBounds, ReportMapPoint, categorySymbols, clusterReports, statusClass } from './municipal-map-data';

@Component({
  selector: 'dashboard-municipal-map',
  template: `
    <div #host role="region" [attr.aria-label]="compact() ? 'Carte de l’emplacement du signalement' : 'Carte interactive des signalements'"
      class="municipal-map-surface" [class.compact]="compact()"></div>
    @if (tileStatus() === 'loading') { <p class="muted municipal-tile-message" role="status">Chargement du fond de carte…</p> }
    @if (tileStatus() === 'error') { <p class="muted municipal-tile-message" role="status">Fond de carte indisponible. Les signalements restent consultables.</p> }
  `,
})
export class MunicipalMap implements AfterViewInit {
  private readonly host = viewChild.required<ElementRef<HTMLDivElement>>('host');
  private readonly destroy = inject(DestroyRef);
  private map?: L.Map;
  private layer?: L.LayerGroup;
  private tileFailed = false;
  readonly compact = input(false);
  readonly points = input<readonly ReportMapPoint[]>([]);
  readonly center = input<Coordinates | null>(null);
  readonly viewport = output<MapBounds>();
  readonly selected = output<readonly ReportMapPoint[]>();
  protected readonly tileStatus = signal<'loading' | 'ready' | 'error'>('loading');

  constructor() {
    effect(() => this.showMarkers(this.points()));
    effect(() => { const point = this.center(); if (point) this.focus(point, 16); });
  }

  ngAfterViewInit(): void {
    const element = this.host().nativeElement;
    const initial = this.center() ?? CASABLANCA;
    this.map = L.map(element, { scrollWheelZoom: false, zoomControl: false, minZoom: 8, maxZoom: 19,
      maxBounds: [[-85, -180], [85, 180]], maxBoundsViscosity: 1, zoomAnimation: false, fadeAnimation: false })
      .setView(initial, this.center() ? 16 : 12);
    L.control.zoom({ zoomInTitle: 'Zoom avant', zoomOutTitle: 'Zoom arrière' }).addTo(this.map);
    this.map.attributionControl?.setPrefix(false);
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>', maxZoom: 19, noWrap: true,
    }).on('loading', () => { this.tileFailed = false; this.tileStatus.set('loading'); })
      .on('tileerror', () => { this.tileFailed = true; this.tileStatus.set('error'); })
      .on('load', () => this.tileStatus.set(this.tileFailed ? 'error' : 'ready')).addTo(this.map);
    this.layer = L.layerGroup().addTo(this.map);
    this.map.on('moveend', () => { this.showMarkers(this.points()); this.emitBounds(); });
    const resize = typeof ResizeObserver === 'undefined' ? undefined : new ResizeObserver(() =>
      this.map?.invalidateSize({ pan: false, debounceMoveend: true }));
    resize?.observe(element);
    this.destroy.onDestroy(() => { resize?.disconnect(); this.map?.remove(); });
    this.showMarkers(this.points());
    this.emitBounds();
  }

  focus(point: Coordinates, zoom = 15): void {
    this.map?.setView(point, zoom, { animate: false });
  }

  zoomGroup(points: readonly ReportMapPoint[]): void {
    if (!points.length || !this.map) return;
    this.focus({ lat: points.reduce((sum, p) => sum + p.latitude, 0) / points.length,
      lng: points.reduce((sum, p) => sum + p.longitude, 0) / points.length }, Math.min(19, this.map.getZoom() + 2));
  }

  private emitBounds(): void {
    if (this.compact() || !this.map) return;
    const bounds = this.map.getBounds();
    this.viewport.emit({ west: Math.max(-180, bounds.getWest()), east: Math.min(180, bounds.getEast()),
      south: Math.max(-90, bounds.getSouth()), north: Math.min(90, bounds.getNorth()) });
  }

  private showMarkers(points: readonly ReportMapPoint[]): void {
    const map = this.map, layer = this.layer;
    if (!map || !layer) return;
    layer.clearLayers();
    for (const group of clusterReports(points, point => map.project(point))) {
      const first = group[0];
      const multiple = group.length > 1;
      const position: L.LatLngTuple = multiple ? [group.reduce((sum, p) => sum + p.latitude, 0) / group.length,
        group.reduce((sum, p) => sum + p.longitude, 0) / group.length] : [first.latitude, first.longitude];
      const icon = categorySymbols.find(category => category.code === first.categoryCode);
      const label = multiple ? `${group.length} signalements regroupés` :
        `${icon?.label ?? 'Signalement'} · ${statusLabel[first.status] ?? first.status}`;
      const marker = L.marker(position, { title: label, keyboard: !this.compact(),
        icon: L.divIcon({ iconSize: [38, 38], iconAnchor: [19, 19],
          className: 'municipal-marker ' + (multiple ? 'map-cluster' : statusClass(first.status)),
          html: multiple ? String(group.length) : `<span class="material-symbols-outlined" aria-hidden="true">${icon?.icon ?? 'flag'}</span>`,
        }),
      }).addTo(layer);
      marker.getElement()?.setAttribute('aria-label', label);
      if (!this.compact()) marker.on('click', () => this.selected.emit(group));
    }
  }
}

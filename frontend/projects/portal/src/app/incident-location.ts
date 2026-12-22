import { AfterViewInit, Component, DestroyRef, ElementRef, effect, inject, input, model, signal, viewChild } from '@angular/core';
import { MatButtonModule } from '@angular/material/button';
import * as L from 'leaflet';
import { CASABLANCA, LocationGeocoder, Place } from './location-geocoder';

type LookupState = 'idle' | 'loading' | 'ready' | 'empty' | 'error';

@Component({
  selector: 'portal-incident-location',
  imports: [MatButtonModule],
  templateUrl: './incident-location.html',
  styleUrl: './incident-location.scss',
})
export class IncidentLocation implements AfterViewInit {
  private readonly host = viewChild.required<ElementRef<HTMLDivElement>>('mapHost');
  private readonly searchInput = viewChild<ElementRef<HTMLInputElement>>('searchInput');
  private readonly destroy = inject(DestroyRef);
  protected readonly geocoder = inject(LocationGeocoder);
  private map?: L.Map;
  private marker?: L.Marker;
  private searchRequest?: AbortController;
  private reverseRequest?: AbortController;
  private locationRevision = 0;
  private locateAttempt = 0;
  private hasTileError = false;

  readonly location = model<L.LatLng | null>(null);
  readonly confirmed = model(false);
  readonly locked = input(false);
  protected readonly mapStatus = signal<'loading' | 'ready' | 'error'>('loading');
  protected readonly locating = signal(false);
  protected readonly locateMessage = signal('');
  protected readonly devicePoint = signal<L.LatLng | null>(null);
  protected readonly query = signal('');
  protected readonly searchState = signal<LookupState>('idle');
  protected readonly results = signal<readonly Place[]>([]);
  protected readonly address = signal('');
  protected readonly reverseState = signal<LookupState>('idle');

  constructor() {
    effect(() => {
      if (this.locked() || this.confirmed()) this.marker?.dragging?.disable();
      else this.marker?.dragging?.enable();
    });
    this.destroy.onDestroy(() => {
      this.searchRequest?.abort();
      this.reverseRequest?.abort();
      this.map?.remove();
    });
  }

  ngAfterViewInit(): void {
    this.map = L.map(this.host().nativeElement, {
      scrollWheelZoom: false, zoomControl: false, fadeAnimation: false, zoomAnimation: false,
    }).setView([CASABLANCA.lat, CASABLANCA.lng], 13);
    L.control.zoom({ zoomInTitle: 'Zoom avant', zoomOutTitle: 'Zoom arrière' }).addTo(this.map);
    this.map.attributionControl?.setPrefix(false);
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>', maxZoom: 19,
    }).on('loading', () => {
      this.hasTileError = false;
      this.mapStatus.set('loading');
    }).on('tileerror', () => {
      this.hasTileError = true;
      this.mapStatus.set('error');
    }).on('load', () => this.mapStatus.set(this.hasTileError ? 'error' : 'ready')).addTo(this.map);
    this.map.on('click', (event: L.LeafletMouseEvent) => this.select(event.latlng));
  }

  protected locate(): void {
    if (!this.canChoose() || this.locating()) return;
    this.devicePoint.set(null);
    this.locateMessage.set('');
    if (!navigator.geolocation) {
      this.locateMessage.set('La géolocalisation est indisponible. Choisissez un point sur la carte.');
      return;
    }
    const revision = this.locationRevision;
    const attempt = ++this.locateAttempt;
    this.locating.set(true);
    navigator.geolocation.getCurrentPosition(({ coords }) => {
      if (this.destroy.destroyed || this.locateAttempt !== attempt) return;
      this.locating.set(false);
      if (this.locked()) return;
      const point = L.latLng(coords.latitude, coords.longitude);
      if (!this.location() && this.locationRevision === revision && this.canChoose()) {
        this.select(point, { center: true });
      } else if (this.canChoose()) {
        this.devicePoint.set(point);
        this.locateMessage.set('Votre position a été trouvée. Le point du signalement a été conservé.');
        if (this.locationRevision === revision) this.center(point);
      }
    }, failure => {
      if (this.destroy.destroyed || this.locateAttempt !== attempt) return;
      this.locating.set(false);
      const message = failure.code === 1 ? 'L’accès à votre position a été refusé.'
        : failure.code === 3 ? 'La recherche de votre position a expiré.'
          : 'Votre position est indisponible.';
      this.locateMessage.set(`${message} Choisissez un point sur la carte ou recherchez un lieu.`);
    }, { timeout: 9000, maximumAge: 0 });
  }

  protected useDevicePoint(): void {
    const point = this.devicePoint();
    if (point) this.select(point, { center: true });
  }

  protected setQuery(value: string): void {
    this.query.set(value);
    this.searchRequest?.abort();
    this.searchState.set('idle');
    this.results.set([]);
  }

  protected async search(): Promise<void> {
    const query = this.query().trim();
    if (!this.canChoose() || query.length < 3) return;
    this.searchRequest?.abort();
    const request = this.searchRequest = new AbortController();
    this.results.set([]);
    this.searchState.set('loading');
    try {
      const places = await this.geocoder.search(query, request.signal);
      if (request.signal.aborted) return;
      this.results.set(places);
      this.searchState.set(places.length ? 'ready' : 'empty');
    } catch {
      if (!request.signal.aborted) this.searchState.set('error');
    }
  }

  protected chooseResult(place: Place): void {
    if (!this.canChoose()) return;
    this.searchInput()?.nativeElement.focus();
    this.setQuery(place.label.slice(0, 160));
    this.select(L.latLng(place), { center: true, address: place.label });
  }

  protected editAddress(value: string): void {
    this.reverseRequest?.abort();
    this.reverseState.set('idle');
    this.address.set(value);
  }

  protected async findAddress(): Promise<void> {
    const point = this.location();
    if (!point || this.locked() || this.reverseState() === 'loading') return;
    this.reverseRequest?.abort();
    const request = this.reverseRequest = new AbortController();
    this.reverseState.set('loading');
    try {
      const place = await this.geocoder.reverse(point, request.signal);
      if (request.signal.aborted) return;
      if (place) this.address.set(place.label.slice(0, 240));
      this.reverseState.set(place ? 'ready' : 'empty');
    } catch {
      if (!request.signal.aborted) this.reverseState.set('error');
    }
  }

  protected selectCenter(): void {
    if (this.map) this.select(this.map.getCenter());
  }

  protected recenter(): void {
    const point = this.location();
    if (point) this.center(point);
    else this.map?.setView([CASABLANCA.lat, CASABLANCA.lng], 13, { animate: false });
  }

  protected confirm(): void {
    if (this.location() && !this.locked()) {
      this.searchRequest?.abort();
      this.searchState.set('idle');
      this.results.set([]);
      this.confirmed.set(true);
    }
  }

  protected changeLocation(): void {
    if (!this.locked()) this.confirmed.set(false);
  }

  reset(): void {
    this.locationRevision++;
    this.locateAttempt++;
    this.locating.set(false);
    this.setQuery('');
    this.editAddress('');
    this.locateMessage.set('');
    this.devicePoint.set(null);
    this.marker?.remove();
    this.marker = undefined;
    this.location.set(null);
    this.confirmed.set(false);
  }

  private canChoose(): boolean {
    return !this.locked() && !this.confirmed();
  }

  private center(point: L.LatLng): void {
    if (this.map) this.map.setView(point, Math.max(16, this.map.getZoom()), { animate: false });
  }

  private select(point: L.LatLng, options: { center?: boolean; address?: string } = {}): void {
    if (!this.map || !this.canChoose() || !Number.isFinite(point.lat) || !Number.isFinite(point.lng)
      || Math.abs(point.lat) > 90) return;
    const bounded = Math.abs(point.lng) <= 180 ? point : point.wrap();
    this.locationRevision++;
    this.devicePoint.set(null);
    this.locateMessage.set('');
    this.editAddress(options.address?.slice(0, 240) ?? '');
    if (!this.marker) {
      this.marker = L.marker(bounded, {
        draggable: true, autoPan: true, keyboard: false, title: 'Point du signalement',
        icon: L.divIcon({ className: 'incident-pin', iconSize: [34, 34], iconAnchor: [17, 17] }),
      }).addTo(this.map);
      this.marker.on('dragend', () => {
        if (this.canChoose() && this.marker) this.select(this.marker.getLatLng());
        else if (this.location()) this.marker?.setLatLng(this.location()!);
      });
    } else this.marker.setLatLng(bounded);
    this.location.set(bounded);
    if (options.center) this.center(bounded);
  }
}

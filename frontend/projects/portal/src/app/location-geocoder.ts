import { Injectable, InjectionToken, inject } from '@angular/core';

export interface Coordinates {
  lat: number;
  lng: number;
}

export interface Place extends Coordinates {
  label: string;
}

export const CASABLANCA: Coordinates = { lat: 33.5731, lng: -7.5898 };

/** Set a different Photon endpoint, or null to turn lookups off for a deployment. */
export const PORTAL_GEOCODER = new InjectionToken<string | null>('Portal Photon endpoint', {
  factory: () => 'https://photon.komoot.io/',
});

interface PhotonResponse {
  features?: { geometry?: { type?: string; coordinates?: unknown[] }; properties?: Record<string, unknown> }[];
}

@Injectable({ providedIn: 'root' })
export class LocationGeocoder {
  private readonly endpoint = inject(PORTAL_GEOCODER);
  private readonly cache = new Map<string, readonly Place[]>();
  private nextRequestAt = 0;
  readonly available = !!this.endpoint;

  async search(query: string, signal: AbortSignal): Promise<readonly Place[]> {
    // Only explicitly submitted queries reach this path. Coalesce rapid resubmissions.
    await this.delay(400, signal);
    return this.lookup('api/', {
      q: query, lat: String(CASABLANCA.lat), lon: String(CASABLANCA.lng), zoom: '10', limit: '6', lang: 'fr',
    }, signal);
  }

  async reverse(point: Coordinates, signal: AbortSignal): Promise<Place | undefined> {
    const results = await this.lookup('reverse', {
      lat: point.lat.toFixed(5), lon: point.lng.toFixed(5), limit: '1', lang: 'fr',
    }, signal);
    return results[0];
  }

  private async lookup(path: string, params: Record<string, string>, signal: AbortSignal): Promise<readonly Place[]> {
    if (!this.endpoint) return [];
    const url = new URL(path, this.endpoint.replace(/\/?$/, '/'));
    url.search = new URLSearchParams(params).toString();
    const key = url.href;
    signal.throwIfAborted();
    const cached = this.cache.get(key);
    if (cached) return cached;

    while (Date.now() < this.nextRequestAt) {
      const wait = this.nextRequestAt - Date.now();
      if (wait > 1000) throw new Error('Geocoding temporarily limited');
      await this.delay(wait, signal);
    }
    this.nextRequestAt = Date.now() + 1000;
    const response = await fetch(url, {
      signal: AbortSignal.any([signal, AbortSignal.timeout(8000)]),
      credentials: 'omit', redirect: 'error', referrerPolicy: 'origin',
    });
    if (!response.ok) {
      if (response.status === 429) this.nextRequestAt = Math.max(this.nextRequestAt, Date.now() + 60_000);
      throw new Error('Geocoding unavailable');
    }
    const payload: PhotonResponse = await response.json();
    if (!Array.isArray(payload.features)) throw new Error('Invalid geocoding response');
    const places = payload.features.slice(0, 6).flatMap(feature => {
      if (feature?.geometry?.type !== 'Point') return [];
      const [lng, lat] = feature.geometry.coordinates ?? [];
      const properties = feature.properties ?? {};
      const value = (key: string) => typeof properties[key] === 'string' ? properties[key].trim() : '';
      const street = [value('housenumber'), value('street')].filter(Boolean).join(' ');
      const label = [...new Set([value('name'), street, value('district'), value('city'), value('country')]
        .filter(Boolean))].join(', ');
      return typeof lng === 'number' && typeof lat === 'number' && Math.abs(lat) <= 90 && Math.abs(lng) <= 180 && label
        ? [{ lat, lng, label }] : [];
    });
    if (this.cache.size >= 32) this.cache.delete(this.cache.keys().next().value!);
    this.cache.set(key, places);
    return places;
  }

  private async delay(ms: number, signal: AbortSignal): Promise<void> {
    signal.throwIfAborted();
    await new Promise<void>((resolve, reject) => {
      const timer = setTimeout(() => {
        signal.removeEventListener('abort', cancel);
        resolve();
      }, ms);
      const cancel = () => {
        clearTimeout(timer);
        reject(signal.reason);
      };
      signal.addEventListener('abort', cancel, { once: true });
    });
    signal.throwIfAborted();
  }
}

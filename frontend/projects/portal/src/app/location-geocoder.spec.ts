import { TestBed } from '@angular/core/testing';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { LocationGeocoder } from './location-geocoder';

describe('LocationGeocoder', () => {
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it('debounces explicit searches, omits credentials and caches a French biased search', async () => {
    vi.useFakeTimers();
    const fetch = vi.fn<typeof globalThis.fetch>().mockResolvedValue(new Response(JSON.stringify({ features: [
      { geometry: { type: 'Point', coordinates: [-9.14, 38.72] }, properties: { name: 'Rossio', city: 'Lisbonne' } },
      { geometry: { type: 'Point', coordinates: [-9.14, 100] }, properties: { name: 'Invalide' } },
    ] })));
    vi.stubGlobal('fetch', fetch);
    const geocoder = TestBed.inject(LocationGeocoder);
    const cancelled = new AbortController();
    const stale = geocoder.search('Ancienne requête', cancelled.signal);
    const ignored = expect(stale).rejects.toMatchObject({ name: 'AbortError' });
    cancelled.abort();
    const result = geocoder.search('Rossio', new AbortController().signal);
    await vi.advanceTimersByTimeAsync(399);
    expect(fetch).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(1);
    await ignored;
    expect(await result).toEqual([{ lat: 38.72, lng: -9.14, label: 'Rossio, Lisbonne' }]);
    const [request, options] = fetch.mock.calls[0];
    const url = new URL(String(request));
    expect(url.searchParams.get('q')).toBe('Rossio');
    expect(url.searchParams.get('lang')).toBe('fr');
    expect(url.searchParams.get('lat')).toBe('33.5731');
    expect(url.searchParams.has('bbox')).toBe(false);
    expect(options).toMatchObject({ credentials: 'omit', redirect: 'error' });
    expect(options?.headers).toBeUndefined();
    const cached = geocoder.search('Rossio', new AbortController().signal);
    await vi.advanceTimersByTimeAsync(400);
    expect(await cached).toEqual(await result);
    expect(fetch).toHaveBeenCalledTimes(1);
  });

  it('sends only coordinates for reverse lookup and backs off after throttling', async () => {
    vi.useFakeTimers();
    const fetch = vi.fn<typeof globalThis.fetch>().mockResolvedValue(new Response('', { status: 429 }));
    vi.stubGlobal('fetch', fetch);
    const geocoder = TestBed.inject(LocationGeocoder);
    const signal = new AbortController().signal;
    await expect(geocoder.reverse({ lat: 33.123456, lng: -7.654321 }, signal)).rejects.toThrow('unavailable');
    const url = new URL(String(fetch.mock.calls[0][0]));
    expect(Object.fromEntries(url.searchParams)).toEqual({ lat: '33.12346', lon: '-7.65432', limit: '1', lang: 'fr' });
    await expect(geocoder.reverse({ lat: 34, lng: -7 }, signal)).rejects.toThrow('limited');
    expect(fetch).toHaveBeenCalledTimes(1);
  });
});

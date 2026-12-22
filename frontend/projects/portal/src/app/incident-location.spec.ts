import { ComponentFixture, TestBed } from '@angular/core/testing';
import { latLng, Map as LeafletMap, Marker } from 'leaflet';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { IncidentLocation } from './incident-location';
import { LocationGeocoder } from './location-geocoder';

describe('IncidentLocation', () => {
  let fixture: ComponentFixture<IncidentLocation>;
  let leaflet: { map: LeafletMap; marker?: Marker };
  let locate: ReturnType<typeof vi.fn<Geolocation['getCurrentPosition']>>;
  const search = vi.fn<LocationGeocoder['search']>();
  const reverse = vi.fn<LocationGeocoder['reverse']>();
  const geolocationDescriptor = Object.getOwnPropertyDescriptor(navigator, 'geolocation');

  function button(label: string): HTMLButtonElement {
    const candidates = [...(fixture.nativeElement as HTMLElement).querySelectorAll('button')];
    return candidates.find(item => item.textContent?.trim() === label)!;
  }

  function type(id: string, value: string): void {
    const input = fixture.nativeElement.querySelector('#' + id) as HTMLInputElement;
    input.value = value;
    input.dispatchEvent(new Event('input'));
    fixture.detectChanges();
  }

  function select(lat: number, lng: number): void {
    leaflet.map.fire('click', { latlng: latLng(lat, lng) });
    fixture.detectChanges();
  }

  beforeEach(() => {
    search.mockReset();
    reverse.mockReset();
    locate = vi.fn<Geolocation['getCurrentPosition']>();
    Object.defineProperty(navigator, 'geolocation', { configurable: true, value: { getCurrentPosition: locate } });
    TestBed.configureTestingModule({ providers: [{ provide: LocationGeocoder, useValue: { available: true, search, reverse } }] });
    fixture = TestBed.createComponent(IncidentLocation);
    fixture.detectChanges();
    leaflet = fixture.componentInstance as unknown as typeof leaflet;
  });

  afterEach(() => {
    if (geolocationDescriptor) Object.defineProperty(navigator, 'geolocation', geolocationDescriptor);
    else Reflect.deleteProperty(navigator, 'geolocation');
  });

  it('requests permission on demand, selects the device point, and centers there', () => {
    expect(locate).not.toHaveBeenCalled();
    button('Ma position').click();
    const success = locate.mock.calls[0][0];
    success({ coords: { latitude: 34.04, longitude: -6.83 } } as GeolocationPosition);
    fixture.detectChanges();
    expect(fixture.componentInstance.location()).toEqual(latLng(34.04, -6.83));
    expect(leaflet.map.getCenter()).toEqual(latLng(34.04, -6.83));
    expect(reverse).not.toHaveBeenCalled();
  });

  it.each([[1, 'refusé'], [2, 'indisponible'], [3, 'expiré']])('allows manual selection after geolocation error %s', (code, message) => {
    button('Ma position').click();
    locate.mock.calls[0][1]?.({ code, message } as GeolocationPositionError);
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain(message);
    select(33.6, -7.6);
    expect(fixture.componentInstance.location()).toEqual(latLng(33.6, -7.6));
  });

  it('keeps the selected point when device location returns late, and moves it only on request', () => {
    button('Ma position').click();
    select(33.6, -7.6);
    locate.mock.calls[0][0]({ coords: { latitude: 34, longitude: -7 } } as GeolocationPosition);
    fixture.detectChanges();
    expect(fixture.componentInstance.location()).toEqual(latLng(33.6, -7.6));
    button('Déplacer le point vers ma position').click();
    expect(fixture.componentInstance.location()).toEqual(latLng(34, -7));
  });

  it('updates the point after a marker drag and protects the confirmed location', () => {
    select(33.6, -7.6);
    leaflet.marker!.setLatLng([33.61, -7.62]).fire('dragend');
    fixture.detectChanges();
    expect(fixture.componentInstance.location()).toEqual(latLng(33.61, -7.62));
    button('Confirmer l’emplacement').click();
    fixture.detectChanges();
    select(33.4, -7.4);
    expect(fixture.componentInstance.confirmed()).toBe(true);
    expect(fixture.componentInstance.location()).toEqual(latLng(33.61, -7.62));
    expect(leaflet.marker!.dragging?.enabled()).toBe(false);
    button('Modifier l’emplacement').click();
    select(33.4, -7.4);
    expect(fixture.componentInstance.location()).toEqual(latLng(33.4, -7.4));
  });

  it('requests search only on submission and selects a result outside Morocco', async () => {
    search.mockResolvedValue([{ lat: 38.72, lng: -9.14, label: 'Rossio, Lisbonne' }]);
    type('location-query', 'Rossio');
    expect(search).not.toHaveBeenCalled();
    button('Rechercher').click();
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('Recherche en cours');
    await fixture.whenStable();
    fixture.detectChanges();
    button('Rossio, Lisbonne').click();
    fixture.detectChanges();
    expect(fixture.componentInstance.location()).toEqual(latLng(38.72, -9.14));
    expect(leaflet.map.getCenter()).toEqual(latLng(38.72, -9.14));
    expect(fixture.nativeElement.querySelector('#location-address').value).toBe('Rossio, Lisbonne');
  });

  it('displays empty and failed search and leaves the selected point available', async () => {
    select(33.6, -7.6);
    search.mockResolvedValueOnce([]).mockRejectedValueOnce(new Error('Offline'));
    type('location-query', 'Quartier exemple');
    button('Rechercher').click();
    await fixture.whenStable();
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('Aucun lieu trouvé');
    button('Rechercher').click();
    await fixture.whenStable();
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('Recherche indisponible');
    expect(fixture.componentInstance.location()).toEqual(latLng(33.6, -7.6));
  });

  it('keeps the point valid after reverse geocoding failure and accepts an address correction', async () => {
    select(33.6, -7.6);
    reverse.mockRejectedValue(new Error('Offline'));
    button('Trouver l’adresse').click();
    await fixture.whenStable();
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('Adresse indisponible');
    type('location-address', 'Place du marché');
    button('Confirmer l’emplacement').click();
    expect(fixture.componentInstance.confirmed()).toBe(true);
    expect(fixture.componentInstance.location()).toEqual(latLng(33.6, -7.6));
  });
});

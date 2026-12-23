import { HttpErrorResponse } from '@angular/common/http';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { By } from '@angular/platform-browser';
import { provideRouter } from '@angular/router';
import { LocationGeocoder } from 'shared';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { DashboardApi } from './dashboard-api';
import { MunicipalMap } from './municipal-map';
import { clusterReports, ReportMapPoint } from './municipal-map-data';
import { ReportLocationMap } from './report-location-map';
import { ReportsMapPage } from './reports-map';

const point: ReportMapPoint = { reportId: 'report-a', latitude: 33.57, longitude: -7.58,
  status: 'ASSIGNED', categoryCode: 'POTHOLE', priority: 'P2' };
const bounds = { west: -7.7, south: 33.5, east: -7.5, north: 33.6 };

describe('Municipal maps', () => {
  const request = vi.fn();
  const departments = vi.fn();
  const reverse = vi.fn();
  let manager: boolean;

  beforeEach(() => {
    vi.useFakeTimers();
    manager = true;
    request.mockReset().mockResolvedValue([]);
    reverse.mockReset();
    departments.mockReset().mockResolvedValue({ items: [{ id: 'department-a', name: 'Voirie' }], totalPages: 1 });
    TestBed.configureTestingModule({ providers: [provideRouter([]),
      { provide: DashboardApi, useValue: { request, departments, manager: () => manager,
        categories: async () => [{ code: 'POTHOLE', label: 'Nid-de-poule', active: true }] } },
      { provide: LocationGeocoder, useValue: { available: true, reverse } },
    ] });
  });

  afterEach(() => vi.useRealTimers());

  function viewport(fixture: ComponentFixture<ReportsMapPage>, area = bounds): void {
    fixture.debugElement.query(By.directive(MunicipalMap)).componentInstance.viewport.emit(area);
  }

  async function settle(fixture: ComponentFixture<ReportsMapPage>): Promise<void> {
    await vi.advanceTimersByTimeAsync(185);
    fixture.detectChanges();
  }

  it('keeps mobile filter disclosure associated with the existing scope controls', () => {
    const fixture = TestBed.createComponent(ReportsMapPage);
    fixture.detectChanges();
    const host: HTMLElement = fixture.nativeElement;
    const toggle = host.querySelector<HTMLButtonElement>('.filter-toggle')!;
    expect(toggle.getAttribute('aria-expanded')).toBe('false');
    toggle.click();
    fixture.detectChanges();
    expect(toggle.getAttribute('aria-expanded')).toBe('true');
    expect(host.querySelector('#map-filters.expanded')).toBeTruthy();
  });

  it('sends bounds and all manager filters, and shows only valid returned points', async () => {
    const fixture = TestBed.createComponent(ReportsMapPage);
    fixture.detectChanges();
    viewport(fixture);
    await settle(fixture);
    const host: HTMLElement = fixture.nativeElement;
    for (const [name, value] of Object.entries({ category: 'POTHOLE', status: 'ASSIGNED', priority: 'P2',
      department: 'department-a', from: '2026-12-01', to: '2026-12-25' })) {
      const field = host.querySelector<HTMLInputElement>(`[name="${name}"]`)!;
      field.value = value;
      field.dispatchEvent(new Event('change'));
      field.dispatchEvent(new Event('input'));
    }
    request.mockResolvedValue([point, { ...point, reportId: 'invalid', latitude: 92 }]);
    host.querySelector('form')!.dispatchEvent(new Event('submit'));
    await settle(fixture);
    expect(request).toHaveBeenLastCalledWith('GET', '/reports/map', undefined, { west: '-7.7', south: '33.5',
      east: '-7.5', north: '33.6', categoryCode: 'POTHOLE', status: 'ASSIGNED', priority: 'P2',
      departmentId: 'department-a', from: '2026-12-01', to: '2026-12-25' });
    expect(host.textContent).toContain('Signalements affichés : 1');
  });

  it('does not offer or request department lookup for agents and discards a stale viewport', async () => {
    manager = false;
    let deliver!: (points: ReportMapPoint[]) => void;
    request.mockImplementationOnce(() => new Promise<ReportMapPoint[]>(done => { deliver = done; }));
    const fixture = TestBed.createComponent(ReportsMapPage);
    fixture.detectChanges();
    viewport(fixture);
    await settle(fixture);
    viewport(fixture, { ...bounds, west: -7.6 });
    await settle(fixture);
    deliver([point]);
    await settle(fixture);
    expect(departments).not.toHaveBeenCalled();
    expect(fixture.nativeElement.querySelector('[name="department"]')).toBeNull();
    expect(fixture.nativeElement.textContent).toContain('Aucun signalement accessible');
  });

  it('opens a marker preview and makes a reverse lookup only when explicitly requested', async () => {
    const fixture = TestBed.createComponent(ReportsMapPage);
    fixture.detectChanges();
    const map = fixture.debugElement.query(By.directive(MunicipalMap)).componentInstance as MunicipalMap;
    map.selected.emit([point]);
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('Aperçu du signalement');
    expect(fixture.nativeElement.querySelector('a[href="/signalements/report-a"]')).not.toBeNull();
    expect(reverse).not.toHaveBeenCalled();
    reverse.mockRejectedValueOnce(new Error('Unavailable'));
    const buttons = [...(fixture.nativeElement as HTMLElement).querySelectorAll('button')];
    buttons.find(button => button.textContent?.includes('Rechercher l’adresse'))!.click();
    await settle(fixture);
    expect(reverse).toHaveBeenCalledWith({ lat: 33.57, lng: -7.58 }, expect.any(AbortSignal));
    expect(fixture.nativeElement.textContent).toContain('Adresse indisponible');
  });

  it('distinguishes a failed server scope check from an empty result', async () => {
    request.mockRejectedValue(new HttpErrorResponse({ status: 503 }));
    const fixture = TestBed.createComponent(ReportsMapPage);
    fixture.detectChanges();
    viewport(fixture);
    await settle(fixture);
    expect(fixture.nativeElement.querySelector('[role="alert"]')?.textContent).toContain('Service indisponible');
    expect(fixture.nativeElement.textContent).not.toContain('Aucun signalement accessible');
  });

  it('clusters close points and keeps exact overlaps individually selectable', () => {
    const second = { ...point, reportId: 'report-b' };
    const third = { ...point, reportId: 'report-c', longitude: 0 };
    expect(clusterReports([point, second, third], p => ({ x: p.lng * 100, y: 0 })))
      .toEqual([[point, second], [third]]);
  });

  it('renders a detail map, withholds invalid coordinates and gives only agents a navigation link', () => {
    const fixture = TestBed.createComponent(ReportLocationMap);
    fixture.componentRef.setInput('reportId', point.reportId);
    fixture.componentRef.setInput('latitude', point.latitude);
    fixture.componentRef.setInput('longitude', point.longitude);
    fixture.componentRef.setInput('status', point.status);
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector('.municipal-map-surface')).not.toBeNull();
    expect(fixture.nativeElement.querySelector('a[href*="google.com"]')).toBeNull();
    fixture.componentRef.setInput('agent', true);
    fixture.detectChanges();
    const href = new URL(fixture.nativeElement.querySelector('a[href*="google.com"]').href);
    expect(href.searchParams.get('destination')).toBe('33.57,-7.58');
    expect(href.href).not.toContain(point.reportId);
    fixture.componentRef.setInput('latitude', undefined);
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('Coordonnées indisponibles');
  });
});

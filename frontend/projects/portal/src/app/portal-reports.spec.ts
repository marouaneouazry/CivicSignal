import { HttpEventType, provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';
import { LatLng } from 'leaflet';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { CitizenReportDetailPage } from './citizen-report-detail';
import { MyReportsPage } from './my-reports';
import { SubmissionPage } from './submission';
import { PORTAL_API } from './portal-session';
import { protectedDestination } from './portal-auth';

const api = '/api';
const detail = {
  id: '585af4c2-e80e-4cb3-895f-91498253aea0',
  userId: 'fixture-owner',
  description: 'Fissure dans la chaussée',
  latitude: 33.57,
  longitude: -7.58,
  status: 'SUBMITTED',
  createdAt: '2026-12-15T14:00:00Z',
  updatedAt: '2026-12-15T14:00:00Z',
  attachments: [{
    id: 'fixture-photo',
    fileName: 'route.png',
    contentType: 'image/png',
    sizeBytes: 7,
    downloadUrl: 'https://photos.example.test/photo?signature=initial',
    expiresAt: '2026-12-15T14:05:00Z',
  }],
  statusHistory: [],
};

describe('Citizen report pages', () => {
  let http: HttpTestingController;

  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        provideRouter([{ path: 'mes-signalements/:id', component: CitizenReportDetailPage }]),
        { provide: PORTAL_API, useValue: api },
      ],
    });
    http = TestBed.inject(HttpTestingController);
    vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => undefined);
  });

  afterEach(() => {
    http.verify();
    vi.restoreAllMocks();
  });

  it('offers camera and multiple gallery files with the same supported formats', () => {
    const fixture = TestBed.createComponent(SubmissionPage);
    http.expectOne(api + '/categories').flush([]);
    http.expectOne(api + '/reports/ai-processing-policy').flush({ academicAutoEnabled: true });
    fixture.detectChanges();
    const root = fixture.nativeElement as HTMLElement;
    const camera = root.querySelector<HTMLInputElement>('input[capture="environment"]')!;
    const gallery = root.querySelector<HTMLInputElement>('#photos')!;
    expect(gallery.multiple).toBe(true);
    expect(camera.accept).toBe('image/jpeg,image/png,image/webp');
    expect(camera.accept).toBe(gallery.accept);
    expect(root.querySelector<HTMLInputElement>('input[type="checkbox"]')?.checked).toBe(false);
  });

  it('sends the approved JSON and photo parts, reports progress, and shows the persisted result', async () => {
    const page = TestBed.createComponent(SubmissionPage).componentInstance;
    http.expectOne(api + '/categories').flush([{ code: 'POTHOLE', label: 'Nid-de-poule', active: true }]);
    http.expectOne(api + '/reports/ai-processing-policy').flush({ mode: 'MANUAL_APPROVAL', academicAutoEnabled: false });
    page.submit();
    expect(page.error()).toContain('une à cinq');
    http.expectNone(api + '/reports');

    page.description.set(' Fissure dans la chaussée ');
    page.category.set('POTHOLE');
    page.location.set(new LatLng(33.57, -7.58));
    const photo = new File(['fixture'], 'route.png', { type: 'image/png' });
    page.previews.set([{ name: photo.name, file: photo, url: 'blob:fixture', compressed: false }]);
    page.submit();
    expect(page.error()).toContain('Confirmez');
    http.expectNone(api + '/reports');
    page.confirmLocation(true);
    expect(page.error()).toBe('');
    page.submit();
    const request = http.expectOne({ method: 'POST', url: api + '/reports' });
    expect(request.request.reportUploadProgress).toBe(true);
    expect(request.request.headers.has('Content-Type')).toBe(false);
    const body = request.request.body as FormData;
    const metadata = body.get('report') as Blob;
    expect(metadata.type).toBe('application/json');
    expect(JSON.parse(await metadata.text())).toEqual({
      description: detail.description, latitude: 33.57, longitude: -7.58, categoryCode: 'POTHOLE',
    });
    expect(body.getAll('photos').map(file => (file as File).name)).toEqual(['route.png']);
    request.event({ type: HttpEventType.UploadProgress, loaded: 3, total: 4 });
    expect(page.progress()).toBe(75);
    request.flush(detail, { status: 201, statusText: 'Created' });
    expect(page.submitted()?.id).toBe(detail.id);
    expect(page.previews()).toEqual([]);
    expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:fixture');
  });

  it('limits the batch, allows an unavailable catalog and preserves the draft on network failure', async () => {
    const page = TestBed.createComponent(SubmissionPage).componentInstance;
    http.expectOne(api + '/categories').flush({}, { status: 503, statusText: 'Unavailable' });
    http.expectOne(api + '/reports/ai-processing-policy').flush({}, { status: 503, statusText: 'Unavailable' });
    expect(page.categoryUnavailable()).toBe(true);
    page.description.set(detail.description);
    page.location.set(new LatLng(33.57, -7.58));
    page.locationConfirmed.set(true);
    const photo = new File(['fixture'], 'route.png', { type: 'image/png' });
    await page.selectImages({ target: { files: Array.from({ length: 6 }, () => photo), value: '' } } as unknown as Event);
    expect(page.fileMessage()).toContain('maximum de cinq');
    expect(page.previews()).toEqual([]);
    page.previews.set([
      { name: photo.name, file: photo, url: 'blob:kept', compressed: false },
      { name: photo.name, file: photo, url: 'blob:removed', compressed: false },
    ]);
    page.removeImage('blob:removed');
    expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:removed');
    page.submit();
    http.expectOne(api + '/reports').error(new ProgressEvent('error'));
    expect(page.error()).toContain('Consultez Mes signalements');
    expect(page.description()).toBe(detail.description);
    expect(page.previews().map(image => image.url)).toEqual(['blob:kept']);
    expect(page.uploading()).toBe(false);

    page.submit();
    http.expectOne(api + '/reports').flush({}, { status: 413, statusText: 'Too large' });
    expect(page.error()).toContain('taille autorisée');
  });

  it('displays the academic external AI notice and submits informed permission in ACADEMIC_AUTO mode', async () => {
    const fixture = TestBed.createComponent(SubmissionPage);
    const page = fixture.componentInstance;
    http.expectOne(api + '/categories').flush([{ code: 'POTHOLE', label: 'Nid-de-poule', active: true }]);
    http.expectOne(api + '/reports/ai-processing-policy').flush({
      mode: 'ACADEMIC_AUTO',
      academicAutoEnabled: true,
      consentBasis: 'ACADEMIC_TEST_PARTICIPANT_CONSENT',
    });
    fixture.detectChanges();

    const notice = fixture.nativeElement.querySelector('[data-testid="academic-external-ai-notice"]');
    expect(notice).not.toBeNull();
    expect(notice.textContent).toContain('Environnement de test académique');
    expect(notice.textContent).toContain('Gemini');
    expect(page.externalAiConsent()).toBe(false);

    page.description.set('Nid-de-poule sur la route');
    page.category.set('POTHOLE');
    page.location.set(new LatLng(33.57, -7.58));
    page.confirmLocation(true);
    const photo = new File(['fixture'], 'route.png', { type: 'image/png' });
    page.previews.set([{ name: photo.name, file: photo, url: 'blob:auto', compressed: false }]);

    // Consent unchecked -> submits externalAiConsent: false (local-only fallback)
    page.submit();
    const declinedReq = http.expectOne({ method: 'POST', url: api + '/reports' });
    const declinedMeta = JSON.parse(await ((declinedReq.request.body as FormData).get('report') as Blob).text());
    expect(declinedMeta.externalAiConsent).toBe(false);
    declinedReq.flush(detail, { status: 201, statusText: 'Created' });

    // Consent checked -> submits externalAiConsent: true
    page.submitted.set(null);
    page.description.set('Nid-de-poule non sensible');
    page.category.set('POTHOLE');
    page.location.set(new LatLng(33.57, -7.58));
    page.confirmLocation(true);
    page.previews.set([{ name: photo.name, file: photo, url: 'blob:auto2', compressed: false }]);
    page.externalAiConsent.set(true);
    page.submit();
    const consentedReq = http.expectOne({ method: 'POST', url: api + '/reports' });
    const consentedMeta = JSON.parse(await ((consentedReq.request.body as FormData).get('report') as Blob).text());
    expect(consentedMeta.externalAiConsent).toBe(true);
    consentedReq.flush(detail, { status: 201, statusText: 'Created' });
    expect(page.externalAiConsent()).toBe(false);
  });

  it('loads paginated results, cancels outdated pages, and displays empty and unavailable states', () => {
    const fixture = TestBed.createComponent(MyReportsPage);
    const page = fixture.componentInstance;
    const initial = http.expectOne(api + '/reports/my?page=0&size=10');
    page.filter('RESOLVED');
    expect(initial.cancelled).toBe(true);
    http.expectOne(api + '/reports/my?page=0&size=10&status=RESOLVED')
      .flush({ items: [], page: 0, size: 10, totalItems: 0, totalPages: 0 });
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('Aucun signalement avec ce statut');

    page.filter('');
    http.expectOne(api + '/reports/my?page=0&size=10').flush({
      items: [detail], page: 0, size: 10, totalItems: 11, totalPages: 2,
    });
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain(detail.description);
    expect(fixture.nativeElement.querySelector('a[href="/mes-signalements/' + detail.id + '"]')).not.toBeNull();

    page.load(1);
    http.expectOne(api + '/reports/my?page=1&size=10').flush({}, { status: 503, statusText: 'Unavailable' });
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('indisponible');
  });

  it('refreshes a projected status, public history and approved metadata from Report', async () => {
    const harness = await RouterTestingHarness.create();
    const page = await harness.navigateByUrl('/mes-signalements/' + detail.id, CitizenReportDetailPage);
    http.expectOne(api + '/reports/' + detail.id).flush(detail);
    page.refresh();
    http.expectOne(api + '/reports/' + detail.id).flush({
      ...detail, status: 'RESOLVED', categoryCode: 'POTHOLE', severity: 'HIGH', priority: 'P2',
      statusHistory: [{ oldStatus: 'IN_PROGRESS', newStatus: 'RESOLVED', changedAt: detail.createdAt,
        publicComment: 'Intervention terminée' }],
    });
    harness.detectChanges();
    expect(harness.routeNativeElement?.textContent).toContain('Intervention terminée');
    expect(harness.routeNativeElement?.textContent).toContain('Élevée');
    expect(harness.routeNativeElement?.textContent).toContain('Nid-de-poule');
    expect(harness.routeNativeElement?.textContent).toContain('P2');
  });

  it('opens the private photo link from the detail endpoint and requests a fresh link after failure', async () => {
    const harness = await RouterTestingHarness.create();
    const page = await harness.navigateByUrl('/mes-signalements/' + detail.id, CitizenReportDetailPage);
    http.expectOne(api + '/reports/' + detail.id).flush(detail);
    harness.detectChanges();
    expect(harness.routeNativeElement?.querySelector('img')?.getAttribute('src')).toBe(detail.attachments[0].downloadUrl);
    page.photoFailed(detail.attachments[0].id);
    harness.detectChanges();
    expect(harness.routeNativeElement?.textContent).toContain('Photo indisponible');

    page.refresh();
    const renewed = 'https://photos.example.test/photo?signature=renewed';
    http.expectOne(api + '/reports/' + detail.id).flush({
      ...detail, attachments: [{ ...detail.attachments[0], downloadUrl: renewed }],
    });
    harness.detectChanges();
    expect(harness.routeNativeElement?.querySelector('img')?.getAttribute('src')).toBe(renewed);
    expect(protectedDestination('/mes-signalements/' + detail.id)).toBe('/mes-signalements/' + detail.id);
    expect(protectedDestination('//external.test/mes-signalements/' + detail.id)).toBeNull();
  });
});

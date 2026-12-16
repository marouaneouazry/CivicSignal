import { ComponentFixture, TestBed } from '@angular/core/testing';
import { vi } from 'vitest';
import { ReportPhoto } from './dashboard-api';
import { ReportPhotoGallery } from './report-photo-gallery';

describe('ReportPhotoGallery', () => {
  let fixture: ComponentFixture<ReportPhotoGallery>;
  let host: HTMLElement;
  let photo: ReportPhoto;

  beforeEach(() => {
    fixture = TestBed.createComponent(ReportPhotoGallery);
    host = fixture.nativeElement;
    photo = {
      id: 'photo-1',
      fileName: 'chaussée.jpg',
      downloadUrl: 'https://photos.example.test/private/photo?signature=fixture',
      expiresAt: new Date(Date.now() + 60_000).toISOString(),
    };
  });

  function show(next: ReportPhoto): void {
    fixture.componentRef.setInput('photos', [next]);
    fixture.detectChanges();
  }

  it('renders the signed image without a referrer and opens the enlarged preview', () => {
    show(photo);
    const thumbnail = host.querySelector<HTMLImageElement>('figure img')!;
    const enlarge = host.querySelector<HTMLButtonElement>('figure button')!;
    expect(thumbnail.getAttribute('src')).toBe(photo.downloadUrl);
    expect(thumbnail.getAttribute('referrerpolicy')).toBe('no-referrer');
    expect(enlarge.disabled).toBe(true);
    thumbnail.dispatchEvent(new Event('load'));
    fixture.detectChanges();
    expect(enlarge.disabled).toBe(false);

    const dialog = host.querySelector('dialog')!;
    const showModal = vi.fn();
    const close = vi.fn();
    Object.defineProperties(dialog, { showModal: { value: showModal }, close: { value: close } });
    enlarge.click();
    fixture.detectChanges();
    expect(showModal).toHaveBeenCalledOnce();
    expect(dialog.querySelector('img')?.getAttribute('src')).toBe(photo.downloadUrl);
    dialog.querySelector<HTMLButtonElement>('button')!.click();
    expect(close).toHaveBeenCalledOnce();
  });

  it('requests renewal after an unavailable image and displays a fresh signed URL', () => {
    const renew = vi.fn();
    fixture.componentInstance.renew.subscribe(renew);
    show(photo);
    host.querySelector('figure img')!.dispatchEvent(new Event('error'));
    fixture.detectChanges();
    expect(host.textContent).toContain('Aperçu indisponible.');
    host.querySelector<HTMLButtonElement>('.renew')!.click();
    expect(renew).toHaveBeenCalledOnce();
    const fresh = { ...photo, downloadUrl: photo.downloadUrl.replace('fixture', 'renewed') };
    show(fresh);
    expect(host.querySelector('figure img')?.getAttribute('src')).toBe(fresh.downloadUrl);
  });

  it('holds an expired URL back from image and download requests', () => {
    show({ ...photo, expiresAt: new Date(Date.now() - 1000).toISOString() });
    expect(host.textContent).toContain('Le lien de cette photo a expiré.');
    expect(host.querySelector('img')).toBeNull();
    expect(host.querySelector('figure a')).toBeNull();
    expect(host.querySelector('.renew')).not.toBeNull();
  });

  it('retires a visible URL when its deadline passes', () => {
    vi.useFakeTimers();
    try {
      show({ ...photo, expiresAt: new Date(Date.now() + 1000).toISOString() });
      host.querySelector('figure img')!.dispatchEvent(new Event('load'));
      fixture.detectChanges();
      expect(host.querySelector('figure a')).not.toBeNull();
      vi.advanceTimersByTime(1000);
      fixture.detectChanges();
      expect(host.querySelector('figure img')).toBeNull();
      expect(host.querySelector('figure a')).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });
});

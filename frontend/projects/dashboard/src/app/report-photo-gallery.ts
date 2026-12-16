import { Component, ElementRef, computed, effect, input, output, signal, viewChild } from '@angular/core';
import { ReportPhoto } from './dashboard-api';
import { reportDetailText } from './report-detail-text';

type ImageState = 'loading' | 'loaded' | 'unavailable';
type ViewState = ImageState | 'expired';

@Component({
  selector: 'dashboard-report-photos',
  templateUrl: './report-photo-gallery.html',
  styleUrl: './report-photo-gallery.scss',
})
export class ReportPhotoGallery {
  readonly photos = input.required<readonly ReportPhoto[]>();
  readonly renewing = input(false);
  readonly renew = output<void>();
  readonly copy = reportDetailText.photos;
  private readonly dialog = viewChild.required<ElementRef<HTMLDialogElement>>('preview');
  private readonly clock = signal(Date.now());
  private readonly thumbnails = signal<Record<string, { url: string; state: ImageState }>>({});
  private readonly expanded = signal<{ url: string; state: ImageState } | null>(null);
  private readonly selectedId = signal<string | null>(null);
  readonly selected = computed(() => this.photos().find(photo => photo.id === this.selectedId()));
  readonly canRenew = computed(() => this.photos().some(photo => {
    const state = this.state(photo);
    return state === 'expired' || state === 'unavailable';
  }));

  constructor() {
    effect(onCleanup => {
      const deadlines = this.photos().map(photo => Date.parse(photo.expiresAt));
      this.thumbnails.update(images => Object.fromEntries(
        Object.entries(images).filter(([, image]) => image.state === 'loaded'),
      ));
      this.expanded.update(image => image?.state === 'loaded' ? image : null);
      let timer: ReturnType<typeof setTimeout> | undefined;
      const tick = () => {
        const now = Date.now();
        this.clock.set(now);
        const next = Math.min(...deadlines.filter(deadline => deadline > now));
        if (Number.isFinite(next)) timer = setTimeout(tick, Math.min(next - now, 2_147_483_647));
      };
      tick();
      onCleanup(() => clearTimeout(timer));
    });
  }

  state(photo: ReportPhoto, enlarged = false): ViewState {
    if (!(Date.parse(photo.expiresAt) > this.clock())) return 'expired';
    const image = enlarged ? this.expanded() : this.thumbnails()[photo.id];
    return image?.url === photo.downloadUrl ? image.state : 'loading';
  }

  record(photo: ReportPhoto, state: ImageState, enlarged = false): void {
    const image = { url: photo.downloadUrl, state };
    if (enlarged) this.expanded.set(image);
    else this.thumbnails.update(current => ({ ...current, [photo.id]: image }));
  }

  open(photo: ReportPhoto): void {
    if (this.state(photo) !== 'loaded') return;
    this.selectedId.set(photo.id);
    this.expanded.set(null);
    this.dialog().nativeElement.showModal();
  }

  close(): void { this.dialog().nativeElement.close(); }

  onClose(): void { this.selectedId.set(null); }
}

import { HttpEventType } from '@angular/common/http';
import { AfterViewInit, Component, DestroyRef, ElementRef, inject, signal, viewChild } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, RouterLink } from '@angular/router';
import { MatButtonModule } from '@angular/material/button';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatInputModule } from '@angular/material/input';
import { MatProgressBarModule } from '@angular/material/progress-bar';
import { MatSelectModule } from '@angular/material/select';
import * as L from 'leaflet';
import { Category, PortalReportsApi, ReportDetail, reportError } from './portal-reports-api';
import { PHOTO_COUNT, preparePhoto } from './report-photo';

interface Preview {
  name: string;
  file: File;
  url: string;
  compressed: boolean;
}

@Component({
  imports: [FormsModule, RouterLink, MatButtonModule, MatFormFieldModule, MatInputModule, MatProgressBarModule, MatSelectModule],
  templateUrl: './submission.html',
})
export class SubmissionPage implements AfterViewInit {
  private readonly mapHost = viewChild.required<ElementRef<HTMLDivElement>>('mapHost');
  private readonly destroy = inject(DestroyRef);
  private readonly api = inject(PortalReportsApi);
  private map?: L.Map;
  private marker?: L.CircleMarker;
  readonly categories = signal<Category[]>([]);
  readonly categoryUnavailable = signal(false);
  readonly category = signal('');
  readonly description = signal('');
  readonly location = signal<L.LatLng | null>(null);
  readonly previews = signal<Preview[]>([]);
  readonly fileMessage = signal('');
  readonly mapMessage = signal('');
  readonly error = signal('');
  readonly preparing = signal(false);
  readonly uploading = signal(false);
  readonly progress = signal<number | null>(null);
  readonly submitted = signal<ReportDetail | null>(null);

  constructor() {
    const initial = inject(ActivatedRoute).snapshot.queryParamMap.get('categorie');
    this.api.categories().pipe(takeUntilDestroyed(this.destroy)).subscribe({
      next: catalog => {
        const active = catalog.filter(item => item.active);
        this.categories.set(active);
        const match = active.find(item => item.code === initial || item.label === initial);
        if (match && !this.category()) this.category.set(match.code);
      },
      error: () => this.categoryUnavailable.set(true),
    });
    this.destroy.onDestroy(() => {
      this.map?.remove();
      this.releasePreviews();
    });
  }

  ngAfterViewInit(): void {
    this.map = L.map(this.mapHost().nativeElement, { scrollWheelZoom: false }).setView([33.5731, -7.5898], 13);
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
      maxZoom: 19,
    }).on('tileerror', () => this.mapMessage.set('Fond de carte indisponible. Vous pouvez choisir le centre affiché.')).addTo(this.map);
    this.map.on('click', (event: L.LeafletMouseEvent) => this.selectLocation(event.latlng));
  }

  selectCenter(): void {
    if (this.map) this.selectLocation(this.map.getCenter());
  }

  private selectLocation(point: L.LatLng): void {
    if (!this.map || this.uploading()) return;
    if (!Number.isFinite(point.lat) || !Number.isFinite(point.lng) || Math.abs(point.lat) > 90) return;
    const bounded = Math.abs(point.lng) <= 180 ? point : point.wrap();
    this.marker?.remove();
    this.marker = L.circleMarker(bounded, { radius: 9, color: '#fff', weight: 3, fillColor: '#087d73', fillOpacity: 1 }).addTo(this.map);
    this.location.set(bounded);
  }

  async selectImages(event: Event): Promise<void> {
    const input = event.target as HTMLInputElement;
    const files = Array.from(input.files ?? []);
    input.value = '';
    if (!files.length || this.preparing() || this.uploading()) return;
    if (this.previews().length + files.length > PHOTO_COUNT) {
      this.fileMessage.set('Vous pouvez joindre un maximum de cinq photos.');
      return;
    }

    const failed: string[] = [];
    this.fileMessage.set('');
    this.preparing.set(true);
    try {
      for (const original of files) {
        if (this.destroy.destroyed) return;
        try {
          const file = await preparePhoto(original);
          if (this.destroy.destroyed) return;
          const preview = { name: original.name, url: URL.createObjectURL(file), file, compressed: file !== original };
          this.previews.update(current => [...current, preview]);
        } catch (failure) {
          const message = failure instanceof Error ? failure.message : 'Cette photo ne peut pas être préparée.';
          failed.push(original.name + ' · ' + message);
        }
      }
      if (failed.length && !this.destroy.destroyed) this.fileMessage.set(failed.join(' '));
    } finally {
      if (!this.destroy.destroyed) this.preparing.set(false);
    }
  }

  removeImage(url: string): void {
    if (this.uploading()) return;
    this.previews.update(current => current.filter(pic => pic.url !== url));
    URL.revokeObjectURL(url);
  }

  submit(): void {
    if (this.uploading() || this.preparing()) return;
    this.error.set('');
    this.submitted.set(null);
    const description = this.description().trim();
    const point = this.location();
    const photos = this.previews();
    if (!description || description.length > 1000 || !point || photos.length < 1 || photos.length > PHOTO_COUNT) {
      this.error.set('Saisissez une description de 1 à 1 000 caractères, sélectionnez un emplacement et ajoutez une à cinq photos.');
      return;
    }

    const code = this.category();
    const categoryCode = this.categories().some(item => item.code === code) ? code : undefined;
    this.uploading.set(true);
    this.progress.set(null);
    this.api.submit({ description, latitude: point.lat, longitude: point.lng, categoryCode }, photos.map(pic => pic.file))
      .pipe(takeUntilDestroyed(this.destroy)).subscribe({
        next: event => {
          if (event.type === HttpEventType.UploadProgress && event.total) {
            this.progress.set(Math.min(100, Math.floor(100 * event.loaded / event.total)));
          }
          if (event.type === HttpEventType.Response && event.body) {
            this.submitted.set(event.body);
            this.description.set('');
            this.category.set('');
            this.location.set(null);
            this.marker?.remove();
            this.releasePreviews();
            this.fileMessage.set('');
          }
        },
        error: failure => {
          this.error.set(reportError(failure, true));
          this.uploading.set(false);
        },
        complete: () => this.uploading.set(false),
      });
  }

  private releasePreviews(): void {
    for (const photo of this.previews()) URL.revokeObjectURL(photo.url);
    this.previews.set([]);
  }
}

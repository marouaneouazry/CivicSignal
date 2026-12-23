import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { PORTAL_API } from './portal-session';

export const reportStatuses = {
  SUBMITTED: 'Soumis',
  UNDER_ANALYSIS: 'En analyse',
  AWAITING_VALIDATION: 'À valider',
  ASSIGNED: 'Affecté',
  IN_PROGRESS: 'En cours',
  RESOLVED: 'Résolu',
  REJECTED: 'Rejeté',
} as const;

export type ReportStatus = keyof typeof reportStatuses;

export function statusTone(status: ReportStatus): string {
  if (status === 'RESOLVED') return 'success';
  if (status === 'REJECTED') return 'danger';
  if (status === 'SUBMITTED') return 'neutral';
  return 'warning';
}

export interface Category {
  code: string;
  label: string;
  active: boolean;
}

export interface AiProcessingPolicy {
  mode: 'MANUAL_APPROVAL' | 'ACADEMIC_AUTO' | string;
  academicAutoEnabled: boolean;
  consentBasis?: string;
}

export interface ReportInput {
  description: string;
  latitude: number;
  longitude: number;
  categoryCode?: string;
  externalAiConsent?: boolean;
}

export type CitizenCategoryProvenance =
  | 'CITIZEN_SUBMITTED'
  | 'CITIZEN_UNSELECTED'
  | 'RECOVERED_FROM_OUTBOX'
  | 'RECOVERED_UNVALIDATED_ROW'
  | 'UNKNOWN_HISTORICAL';

export interface ReportSummary extends ReportInput {
  id: string;
  userId: string;
  citizenCategoryCode?: string;
  citizenCategoryProvenance?: CitizenCategoryProvenance;
  status: ReportStatus;
  severity?: 'LOW' | 'MEDIUM' | 'HIGH' | 'CRITICAL';
  priority?: 'P1' | 'P2' | 'P3' | 'P4';
  createdAt: string;
  updatedAt: string;
}

export interface Attachment {
  id: string;
  fileName: string;
  contentType: string;
  sizeBytes: number;
  downloadUrl: string;
  expiresAt: string;
}

export interface ReportDetail extends ReportSummary {
  attachments: Attachment[];
  statusHistory: { oldStatus: ReportStatus; newStatus: ReportStatus; changedAt: string; publicComment?: string }[];
}

export interface ReportPage {
  items: ReportSummary[];
  page: number;
  size: number;
  totalItems: number;
  totalPages: number;
}

const frenchDate = new Intl.DateTimeFormat('fr-MA', {
  dateStyle: 'medium', timeStyle: 'short', timeZone: 'Africa/Casablanca',
});

export function reportDate(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? 'Date indisponible' : frenchDate.format(date);
}

export function reportError(error: unknown, upload = false): string {
  if (error instanceof HttpErrorResponse) {
    if (error.status === 401) return 'Votre session a expiré. Connectez-vous pour continuer.';
    if (error.status === 403) return 'Votre compte ne permet pas cet accès.';
    if (error.status === 404) return 'Signalement introuvable.';
    if (error.status === 413) return 'Le fichier ou l’envoi dépasse la taille autorisée.';
    if (error.status === 415) return 'Une photo ne correspond pas à un format JPG, PNG ou WebP valide.';
    if (error.status === 400) {
      if (error.error?.code === 'INVALID_CATEGORY') return 'Cette catégorie est indisponible. Choisissez une autre catégorie ou laissez ce champ vide.';
      if (error.error?.code === 'INVALID_IMAGE') return 'Une photo ne peut pas être lue. Remplacez-la avant de réessayer.';
      if (error.error?.code === 'INVALID_FILENAME') return 'Renommez la photo avant de réessayer.';
      return 'Vérifiez la description, la position et les photos du signalement.';
    }
    if (error.status === 0) return upload
      ? 'Connexion interrompue. Consultez Mes signalements avant de renvoyer le formulaire.'
      : 'Vérifiez votre connexion, puis réessayez.';
    if (upload && error.status >= 500) {
      return 'L’envoi n’a pas pu être confirmé. Consultez Mes signalements avant de réessayer.';
    }
  }
  return 'Le service des signalements est indisponible. Réessayez dans un instant.';
}

@Injectable({ providedIn: 'root' })
export class PortalReportsApi {
  private readonly http = inject(HttpClient);
  private readonly api = inject(PORTAL_API);

  categories() {
    return this.http.get<Category[]>(this.api + '/categories');
  }

  aiProcessingPolicy() {
    return this.http.get<AiProcessingPolicy>(this.api + '/reports/ai-processing-policy');
  }

  submit(report: ReportInput, photos: readonly File[]) {
    const body = new FormData();
    body.append('report', new Blob([JSON.stringify(report)], { type: 'application/json' }));
    for (const photo of photos) body.append('photos', photo, photo.name);
    return this.http.post<ReportDetail>(this.api + '/reports', body, {
      observe: 'events',
      reportUploadProgress: true,
    });
  }

  mine(page: number, status: ReportStatus | '') {
    const params: Record<string, string | number> = { page, size: 10 };
    if (status) params['status'] = status;
    return this.http.get<ReportPage>(this.api + '/reports/my', { params });
  }

  detail(id: string) {
    return this.http.get<ReportDetail>(this.api + '/reports/' + encodeURIComponent(id));
  }
}

/// <reference types="@angular/localize" />
import { HttpErrorResponse } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { DashboardApi, Page } from './dashboard-api';

export type StaffRole = 'MANAGER' | 'AGENT';
export const staffRoleNames: Record<StaffRole, string> = { MANAGER: $localize`Responsable`, AGENT: $localize`Agent` };
export type InvitationState = 'PENDING' | 'EXPIRED' | 'REVOKED' | 'ACCEPTED';
export const invitationStateNames: Record<InvitationState, string> = {
  PENDING: $localize`En attente`, EXPIRED: $localize`Expirée`, REVOKED: $localize`Révoquée`, ACCEPTED: $localize`Acceptée`,
};
export interface Invitation {
  id: string; email: string; role: StaffRole; expiresAt: string; state: InvitationState;
}
export interface IssuedInvitation { invitation: Invitation; token: string }
export interface StaffAccount {
  id: string; email: string; firstName: string; lastName: string; phone?: string | null;
  enabled: boolean; roles: StaffRole[]; departmentId?: string | null;
}
export interface DepartmentWrite { name: string; description?: string | null; active: boolean }
export interface CategoryWrite { code: string; label: string; active: boolean }
export type DepartmentView = DepartmentWrite & { id: string };
export type CategoryView = CategoryWrite & { id: string };

const conflictMessages: Record<string, string> = {
  UNRESOLVED_ASSIGNMENTS: $localize`Des interventions sont encore affectées ou en cours. Terminez-les avant de modifier le compte ou le service.`,
  DEPARTMENT_INACTIVE: $localize`Choisissez un service actif avant d’enregistrer cette modification.`,
  ELIGIBILITY_CONFLICT: $localize`Une autre modification est en cours. Actualisez la liste puis réessayez.`,
  ELIGIBILITY_CHANGE_PENDING: $localize`Une modification du personnel est en cours pour ce service. Réessayez plus tard.`,
  CATEGORY_CODE_CONFLICT: $localize`Ce code de catégorie existe déjà.`,
  INVITATION_CONFLICT: $localize`Cette adresse est déjà utilisée. Si une invitation existe, utilisez sa réémission.`,
};

export function adminError(error: unknown): string {
  if (error instanceof HttpErrorResponse) {
    const code = error.error?.code;
    if (code === 'INVALID_INVITATION') return $localize`Cette invitation est invalide, expirée ou déjà utilisée. Demandez une nouvelle invitation.`;
    if (error.status === 409) return (typeof code === 'string' && Object.hasOwn(conflictMessages, code)
      ? conflictMessages[code] : $localize`Cette modification est en conflit avec les données actuelles. Actualisez puis réessayez.`);
    if (error.status === 401) return $localize`Votre session a expiré. Reconnectez-vous.`;
    if (error.status === 403) return $localize`Vous n’êtes pas autorisé à effectuer cette action.`;
    if (error.status === 404) return $localize`Cet élément n’est plus disponible. Actualisez la liste.`;
    if (error.status === 429) return $localize`Trop de tentatives. Patientez avant de recommencer.`;
    if (error.status === 400) return $localize`Vérifiez les champs saisis.`;
  }
  return $localize`Le service est indisponible. Réessayez dans un instant.`;
}

@Injectable({ providedIn: 'root' })
export class AdminApi {
  private readonly api = inject(DashboardApi);

  private list<T>(path: string, page: number, filters: Record<string, string> = {}, size = 20) {
    return this.api.request<Page<T>>('GET', path, undefined, { page: String(page), size: String(size), ...filters });
  }
  departments(page: number, size = 20) { return this.list<DepartmentView>('/departments', page, {}, size); }
  categories(page: number) { return this.list<CategoryView>('/categories/admin', page); }
  staff(page: number, filters: Record<string, string>) { return this.list<StaffAccount>('/users', page, filters); }
  invitations(page: number) { return this.list<Invitation>('/users/invitations', page); }

  saveDepartment(input: DepartmentWrite, id?: string) { return this.save<DepartmentView>('/departments', input, id); }
  saveCategory(input: CategoryWrite, id?: string) { return this.save<CategoryView>('/categories', input, id); }
  importCategories() { return this.api.request<{ created: number; existing: number }>('POST', '/categories/import'); }
  issue(email: string, role: StaffRole) {
    return this.api.request<IssuedInvitation>('POST', '/users/invitations', { email, role });
  }
  reissue(id: string) { return this.api.request<IssuedInvitation>('POST', '/users/invitations/' + encodeURIComponent(id) + '/reissue'); }
  revokeInvitation(id: string) { return this.api.request<void>('DELETE', '/users/invitations/' + encodeURIComponent(id)); }
  profile(id: string, input: Pick<StaffAccount, 'firstName' | 'lastName' | 'phone' | 'enabled'>) {
    return this.save<StaffAccount>('/users', input, id);
  }
  department(id: string, departmentId: string) {
    return this.api.request<StaffAccount>('PUT', '/users/' + encodeURIComponent(id) + '/department', { departmentId });
  }
  role(id: string, role: StaffRole) {
    return this.api.request<StaffAccount>('PUT', '/users/' + encodeURIComponent(id) + '/roles', { roles: [role] });
  }
  revokeSessions(id: string) {
    return this.api.request<void>('POST', '/users/' + encodeURIComponent(id) + '/sessions/revoke');
  }
  private save<T>(path: string, input: unknown, id?: string) {
    return this.api.request<T>(id ? 'PUT' : 'POST', id ? path + '/' + encodeURIComponent(id) : path, input);
  }
}

import { HttpErrorResponse } from '@angular/common/http';
import { AfterViewInit, Component, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, Router } from '@angular/router';
import { MatIconModule } from '@angular/material/icon';
import {
  PHONE_PATTERN,
  formatMemberSince,
  formatRoleLabel,
  userInitials,
  validatePasswordPolicy,
} from 'shared';
import { DashboardApi, Department, User } from './dashboard-api';

@Component({
  imports: [FormsModule, MatIconModule],
  templateUrl: './profile.html',
})
export class ProfilePage implements AfterViewInit {
  readonly api = inject(DashboardApi);
  private readonly route = inject(ActivatedRoute);
  private readonly router = inject(Router);

  readonly loading = signal(true);
  readonly loadError = signal('');
  readonly profile = signal<User | null>(this.api.user());
  readonly department = signal<Department | null>(null);
  readonly departmentLoaded = signal(false);

  readonly editing = signal(false);
  readonly savingProfile = signal(false);
  readonly profileSuccess = signal('');
  readonly profileError = signal('');

  readonly firstNameDraft = signal('');
  readonly lastNameDraft = signal('');
  readonly phoneDraft = signal('');

  readonly changingPassword = signal(false);
  readonly passwordError = signal('');
  readonly currentPassword = signal('');
  readonly newPassword = signal('');
  readonly confirmPassword = signal('');
  readonly showCurrent = signal(false);
  readonly showNew = signal(false);
  readonly showConfirm = signal(false);
  readonly passwordPolicy = computed(() => validatePasswordPolicy(this.newPassword()));

  readonly initials = computed(() => userInitials(this.profile()?.firstName, this.profile()?.lastName));
  readonly fullName = computed(() => {
    const u = this.profile();
    return u ? `${u.firstName} ${u.lastName}`.trim() : '';
  });
  readonly roleLabel = computed(() => formatRoleLabel(this.profile()?.roles));
  readonly memberSince = computed(() => formatMemberSince(this.profile()?.createdAt));
  readonly showDepartmentField = computed(() => {
    const u = this.profile();
    if (!u) return false;
    return u.roles.includes('MANAGER') || u.roles.includes('AGENT') || !!u.departmentId;
  });
  readonly hasUnsavedChanges = computed(() => {
    const u = this.profile();
    if (!this.editing() || !u) return false;
    return this.firstNameDraft().trim() !== (u.firstName ?? '')
      || this.lastNameDraft().trim() !== (u.lastName ?? '')
      || this.phoneDraft().trim() !== (u.phone ?? '');
  });

  constructor() {
    void this.loadProfile();
  }

  ngAfterViewInit(): void {
    this.route.fragment.subscribe(fragment => {
      if (fragment === 'securite') {
        setTimeout(() => document.getElementById('securite')?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 50);
      }
    });
  }

  async loadProfile(): Promise<void> {
    this.loading.set(true);
    this.loadError.set('');
    try {
      const user = await this.api.me();
      this.profile.set(user);
      this.syncDrafts(user);
      if (this.showDepartmentField()) {
        const dept = await this.api.myDepartment();
        this.department.set(dept);
        this.departmentLoaded.set(true);
      }
    } catch {
      if (this.profile()) {
        this.syncDrafts(this.profile()!);
      } else {
        this.loadError.set('Impossible de charger les informations de votre profil.');
      }
    } finally {
      this.loading.set(false);
    }
  }

  startEditing(): void {
    const user = this.profile();
    if (!user) return;
    this.syncDrafts(user);
    this.profileSuccess.set('');
    this.profileError.set('');
    this.editing.set(true);
  }

  cancelEditing(): void {
    const user = this.profile();
    if (user) this.syncDrafts(user);
    this.profileError.set('');
    this.editing.set(false);
  }

  async saveProfile(): Promise<void> {
    if (this.savingProfile()) return;
    this.profileError.set('');
    this.profileSuccess.set('');

    const firstName = this.firstNameDraft().trim();
    const lastName = this.lastNameDraft().trim();
    const phone = this.phoneDraft().trim();

    if (!firstName || firstName.length > 100 || !lastName || lastName.length > 100) {
      this.profileError.set('Le prénom et le nom sont obligatoires (100 caractères maximum).');
      return;
    }
    if (phone && (phone.length > 32 || !PHONE_PATTERN.test(phone))) {
      this.profileError.set('Le numéro de téléphone saisi n’est pas valide.');
      return;
    }

    this.savingProfile.set(true);
    try {
      const updated = await this.api.updateProfile({
        firstName,
        lastName,
        phone: phone || null,
      });
      this.profile.set(updated);
      this.syncDrafts(updated);
      this.editing.set(false);
      this.profileSuccess.set('Vos informations personnelles ont été mises à jour.');
    } catch (err) {
      if (err instanceof HttpErrorResponse && err.status === 400) {
        this.profileError.set('Vérifiez les champs saisis (prénom, nom ou numéro de téléphone).');
      } else if (err instanceof HttpErrorResponse && err.status === 403) {
        this.profileError.set('Action non autorisée pour ce compte.');
      } else {
        this.profileError.set('Impossible d’enregistrer les modifications pour le moment. Réessayez.');
      }
    } finally {
      this.savingProfile.set(false);
    }
  }

  async submitPasswordChange(): Promise<void> {
    if (this.changingPassword()) return;
    this.passwordError.set('');

    const current = this.currentPassword();
    const next = this.newPassword();
    const confirm = this.confirmPassword();

    if (!current) {
      this.passwordError.set('Saisissez votre mot de passe actuel.');
      return;
    }
    if (!this.passwordPolicy().valid) {
      this.passwordError.set('Le nouveau mot de passe doit contenir au moins 12 caractères (72 octets maximum).');
      return;
    }
    if (next !== confirm) {
      this.passwordError.set('La confirmation ne correspond pas au nouveau mot de passe.');
      return;
    }

    this.changingPassword.set(true);
    try {
      await this.api.changePassword({ currentPassword: current, newPassword: next });
      this.currentPassword.set('');
      this.newPassword.set('');
      this.confirmPassword.set('');
      await this.router.navigate(['/connexion'], { queryParams: { motdepasse: 'modifie' } });
    } catch (err) {
      this.currentPassword.set('');
      if (err instanceof HttpErrorResponse && err.status === 400) {
        const code = err.error?.code;
        if (code === 'INVALID_CURRENT_PASSWORD') {
          this.passwordError.set('Le mot de passe actuel est incorrect.');
        } else if (code === 'PASSWORD_UNCHANGED') {
          this.passwordError.set('Le nouveau mot de passe doit être différent du mot de passe actuel.');
        } else {
          this.passwordError.set('Vérifiez que le nouveau mot de passe respecte les exigences de sécurité.');
        }
      } else if (err instanceof HttpErrorResponse && err.status === 429) {
        this.passwordError.set('Trop de tentatives. Veuillez patienter avant de réessayer.');
      } else {
        this.passwordError.set('Impossible de modifier le mot de passe pour le moment. Réessayez.');
      }
    } finally {
      this.changingPassword.set(false);
    }
  }

  private syncDrafts(user: User): void {
    this.firstNameDraft.set(user.firstName ?? '');
    this.lastNameDraft.set(user.lastName ?? '');
    this.phoneDraft.set(user.phone ?? '');
  }
}

import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { AfterViewInit, Component, computed, inject, signal } from '@angular/core';
import { FormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';
import { ActivatedRoute, Router } from '@angular/router';
import { firstValueFrom } from 'rxjs';
import { MatButtonModule } from '@angular/material/button';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatIconModule } from '@angular/material/icon';
import { MatInputModule } from '@angular/material/input';
import {
  PHONE_PATTERN,
  formatMemberSince,
  formatRoleLabel,
  userInitials,
  validatePasswordPolicy,
} from 'shared';
import { Citizen, PORTAL_API, PortalSession } from './portal-session';

@Component({
  imports: [ReactiveFormsModule, MatButtonModule, MatFormFieldModule, MatInputModule, MatIconModule],
  templateUrl: './profile.html',
})
export class ProfilePage implements AfterViewInit {
  private readonly http = inject(HttpClient);
  private readonly api = inject(PORTAL_API);
  private readonly route = inject(ActivatedRoute);
  private readonly router = inject(Router);
  private readonly fb = inject(FormBuilder);
  readonly session = inject(PortalSession);

  readonly loading = signal(true);
  readonly loadError = signal('');
  readonly profile = signal<Citizen | null>(this.session.user());

  readonly editing = signal(false);
  readonly savingProfile = signal(false);
  readonly profileSuccess = signal('');
  readonly profileError = signal('');

  readonly changingPassword = signal(false);
  readonly passwordError = signal('');
  readonly showCurrent = signal(false);
  readonly showNew = signal(false);
  readonly showConfirm = signal(false);
  readonly newPasswordDraft = signal('');
  readonly passwordPolicy = computed(() => validatePasswordPolicy(this.newPasswordDraft()));

  readonly initials = computed(() => userInitials(this.profile()?.firstName, this.profile()?.lastName));
  readonly fullName = computed(() => {
    const u = this.profile();
    return u ? `${u.firstName} ${u.lastName}`.trim() : '';
  });
  readonly roleLabel = computed(() => formatRoleLabel(this.profile()?.roles));
  readonly memberSince = computed(() => formatMemberSince(this.profile()?.createdAt));

  readonly profileForm = this.fb.nonNullable.group({
    firstName: ['', [Validators.required, Validators.pattern(/\S/), Validators.maxLength(100)]],
    lastName: ['', [Validators.required, Validators.pattern(/\S/), Validators.maxLength(100)]],
    phone: ['', [Validators.maxLength(32), Validators.pattern(PHONE_PATTERN)]],
  });

  readonly passwordForm = this.fb.nonNullable.group({
    currentPassword: ['', [Validators.required]],
    newPassword: ['', [
      Validators.required,
      Validators.minLength(12),
      control => validatePasswordPolicy(control.value).valid || (control.value?.length ?? 0) < 12
        ? null : { passwordBytes: true },
    ]],
    confirmPassword: ['', [Validators.required]],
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
      const user = await firstValueFrom(this.http.get<Citizen>(this.api + '/users/me'));
      this.profile.set(user);
      this.session.updateUser(user);
      this.syncFormFromProfile(user);
    } catch {
      if (this.profile()) {
        this.syncFormFromProfile(this.profile()!);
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
    this.syncFormFromProfile(user);
    this.profileSuccess.set('');
    this.profileError.set('');
    this.editing.set(true);
  }

  cancelEditing(): void {
    const user = this.profile();
    if (user) this.syncFormFromProfile(user);
    this.profileError.set('');
    this.editing.set(false);
  }

  hasUnsavedProfileChanges(): boolean {
    return this.editing() && this.profileForm.dirty;
  }

  async saveProfile(): Promise<void> {
    if (this.savingProfile()) return;
    this.profileError.set('');
    this.profileSuccess.set('');
    this.profileForm.markAllAsTouched();
    if (!this.profileForm.valid) return;

    this.savingProfile.set(true);
    const raw = this.profileForm.getRawValue();
    try {
      const updated = await firstValueFrom(this.http.put<Citizen>(this.api + '/users/me', {
        firstName: raw.firstName.trim(),
        lastName: raw.lastName.trim(),
        phone: raw.phone.trim() || null,
      }));
      this.profile.set(updated);
      this.session.updateUser(updated);
      this.syncFormFromProfile(updated);
      this.editing.set(false);
      this.profileSuccess.set('Vos informations personnelles ont été mises à jour.');
    } catch (err) {
      if (err instanceof HttpErrorResponse && err.status === 400) {
        this.profileError.set('Vérifiez les champs saisis (prénom, nom ou format du numéro de téléphone).');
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
    this.passwordForm.markAllAsTouched();
    const { currentPassword, newPassword, confirmPassword } = this.passwordForm.getRawValue();
    if (newPassword !== confirmPassword) {
      this.passwordForm.controls.confirmPassword.setErrors({ mismatch: true });
      return;
    }
    if (!this.passwordForm.valid) return;

    this.changingPassword.set(true);
    try {
      await firstValueFrom(this.http.post<void>(
        this.api + '/users/me/password',
        { currentPassword, newPassword },
        { withCredentials: true },
      ));
      this.passwordForm.reset();
      this.newPasswordDraft.set('');
      this.session.clearAfterPasswordChange();
      await this.router.navigate(['/connexion'], { queryParams: { motdepasse: 'modifie' } });
    } catch (err) {
      this.passwordForm.controls.currentPassword.setValue('');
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

  private syncFormFromProfile(user: Citizen): void {
    this.profileForm.reset({
      firstName: user.firstName ?? '',
      lastName: user.lastName ?? '',
      phone: user.phone ?? '',
    });
  }
}

import { HttpErrorResponse } from '@angular/common/http';
import { Component, DestroyRef, computed, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { FormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { MatButtonModule } from '@angular/material/button';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatIconModule } from '@angular/material/icon';
import { MatInputModule } from '@angular/material/input';
import { validatePasswordPolicy } from 'shared';
import { PortalSession } from './portal-session';

@Component({
  imports: [RouterLink, ReactiveFormsModule, MatButtonModule, MatFormFieldModule, MatInputModule, MatIconModule],
  template: `
    <section class="container block">
      <div class="card cs-recovery-card stack">
        <div class="section-title">
          <p class="eyebrow">Sécurité du compte</p>
          <h1>Réinitialiser le mot de passe</h1>
        </div>

        @if (checking()) {
          <p role="status" class="muted">Vérification du lien de réinitialisation…</p>
        } @else if (completed()) {
          <p class="notice notice--success" role="status" data-testid="reset-password-success">
            Votre mot de passe a été réinitialisé avec succès. Vous pouvez maintenant vous connecter.
          </p>
          <a mat-flat-button routerLink="/connexion" [queryParams]="{ motdepasse: 'reinitialise' }">
            Aller à la connexion
          </a>
        } @else if (linkInvalid()) {
          <p class="notice notice--error" role="alert" data-testid="reset-password-invalid">
            Ce lien de réinitialisation est invalide, déjà utilisé ou a expiré.
          </p>
          <div class="actions">
            <a mat-flat-button routerLink="/mot-de-passe-oublie">Demander un nouveau lien</a>
            <a mat-button routerLink="/connexion">Retour à la connexion</a>
          </div>
        } @else {
          @if (error()) {
            <p class="notice notice--error" role="alert">{{ error() }}</p>
          }
          <form class="stack" [formGroup]="form" (ngSubmit)="submit()" [attr.aria-busy]="submitting()">
            <mat-form-field appearance="outline">
              <mat-label>Nouveau mot de passe</mat-label>
              <input matInput [type]="showNew() ? 'text' : 'password'" formControlName="newPassword"
                required autocomplete="new-password" (input)="passwordDraft.set($any($event.target).value)">
              <button mat-icon-button matSuffix type="button"
                [attr.aria-label]="showNew() ? 'Masquer le nouveau mot de passe' : 'Afficher le nouveau mot de passe'"
                (click)="showNew.set(!showNew())">
                <mat-icon fontSet="material-symbols-outlined">{{ showNew() ? 'visibility_off' : 'visibility' }}</mat-icon>
              </button>
              <mat-error>{{ newPasswordError() }}</mat-error>
            </mat-form-field>

            <ul class="cs-policy-list" aria-label="Exigences du mot de passe">
              <li [class.met]="policy().minLength">
                <mat-icon fontSet="material-symbols-outlined" aria-hidden="true">{{ policy().minLength ? 'check_circle' : 'radio_button_unchecked' }}</mat-icon>
                Au moins 12 caractères
              </li>
              <li [class.met]="policy().maxBytes && policy().noNull">
                <mat-icon fontSet="material-symbols-outlined" aria-hidden="true">{{ policy().maxBytes && policy().noNull ? 'check_circle' : 'radio_button_unchecked' }}</mat-icon>
                Maximum 72 octets UTF-8, sans caractère nul
              </li>
            </ul>

            <mat-form-field appearance="outline">
              <mat-label>Confirmer le nouveau mot de passe</mat-label>
              <input matInput [type]="showConfirm() ? 'text' : 'password'" formControlName="confirmPassword"
                required autocomplete="new-password">
              <button mat-icon-button matSuffix type="button"
                [attr.aria-label]="showConfirm() ? 'Masquer la confirmation' : 'Afficher la confirmation'"
                (click)="showConfirm.set(!showConfirm())">
                <mat-icon fontSet="material-symbols-outlined">{{ showConfirm() ? 'visibility_off' : 'visibility' }}</mat-icon>
              </button>
              <mat-error>Les deux mots de passe doivent être identiques.</mat-error>
            </mat-form-field>

            <button mat-flat-button type="submit" [disabled]="submitting()">
              {{ submitting() ? 'Enregistrement…' : 'Enregistrer le nouveau mot de passe' }}
            </button>
          </form>

          <div class="cs-auth-links">
            <a routerLink="/connexion">← Retour à la connexion</a>
          </div>
        }
      </div>
    </section>
  `,
})
export class ResetPasswordPage {
  private readonly route = inject(ActivatedRoute);
  private readonly router = inject(Router);
  private readonly destroy = inject(DestroyRef);
  private readonly session = inject(PortalSession);

  readonly token = signal('');
  readonly checking = signal(true);
  readonly linkInvalid = signal(false);
  readonly completed = signal(false);
  readonly submitting = signal(false);
  readonly error = signal('');
  readonly showNew = signal(false);
  readonly showConfirm = signal(false);
  readonly passwordDraft = signal('');
  readonly policy = computed(() => validatePasswordPolicy(this.passwordDraft()));

  readonly form = inject(FormBuilder).nonNullable.group({
    newPassword: ['', [
      Validators.required,
      Validators.minLength(12),
      control => validatePasswordPolicy(control.value).valid || (control.value?.length ?? 0) < 12
        ? null : { passwordBytes: true },
    ]],
    confirmPassword: ['', [Validators.required]],
  });

  constructor() {
    this.route.queryParamMap.pipe(takeUntilDestroyed(this.destroy)).subscribe(params => {
      const value = (params.get('token') ?? '').trim();
      this.token.set(value);
      void this.verifyToken(value);
    });
  }

  private async verifyToken(value: string): Promise<void> {
    this.checking.set(true);
    this.error.set('');
    if (!value) {
      this.linkInvalid.set(true);
      this.checking.set(false);
      return;
    }
    try {
      await this.session.validateResetToken(value);
      this.linkInvalid.set(false);
    } catch {
      this.linkInvalid.set(true);
    } finally {
      this.checking.set(false);
    }
  }

  newPasswordError(): string {
    const errors = this.form.controls.newPassword.errors;
    if (errors?.['passwordBytes']) return 'Maximum 72 octets UTF-8, sans caractère nul.';
    return 'Saisissez au moins 12 caractères.';
  }

  async submit(): Promise<void> {
    if (this.submitting() || this.linkInvalid()) return;
    this.error.set('');
    this.form.markAllAsTouched();
    const { newPassword, confirmPassword } = this.form.getRawValue();
    if (newPassword !== confirmPassword) {
      this.form.controls.confirmPassword.setErrors({ mismatch: true });
      return;
    }
    if (!this.form.valid) return;

    this.submitting.set(true);
    try {
      await this.session.confirmPasswordReset(this.token(), newPassword);
      this.form.reset();
      this.completed.set(true);
      await this.router.navigate(['/connexion'], { queryParams: { motdepasse: 'reinitialise' } });
    } catch (err) {
      if (err instanceof HttpErrorResponse && err.status === 400 && err.error?.code === 'INVALID_RESET_TOKEN') {
        this.linkInvalid.set(true);
      } else if (err instanceof HttpErrorResponse && err.status === 429) {
        this.error.set('Trop de tentatives. Réessayez dans une minute.');
      } else if (err instanceof HttpErrorResponse && err.status === 400) {
        this.error.set('Vérifiez que le nouveau mot de passe respecte les exigences.');
      } else {
        this.error.set('Le service est temporairement indisponible. Réessayez.');
      }
    } finally {
      this.submitting.set(false);
    }
  }
}

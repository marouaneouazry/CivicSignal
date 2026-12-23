import { HttpErrorResponse } from '@angular/common/http';
import { Component, DestroyRef, computed, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { MatIconModule } from '@angular/material/icon';
import { validatePasswordPolicy } from 'shared';
import { DashboardApi } from './dashboard-api';

@Component({
  imports: [FormsModule, RouterLink, MatIconModule],
  template: `
    <section class="card stack cs-recovery-card">
      <div class="section-title">
        <p class="eyebrow">Sécurité du compte municipal</p>
        <h1>Réinitialiser le mot de passe</h1>
      </div>

      @if (checking()) {
        <p role="status" class="muted">Vérification du lien de réinitialisation…</p>
      } @else if (completed()) {
        <p class="notice notice--success" role="status" data-testid="reset-password-success">
          Votre mot de passe a été réinitialisé avec succès.
        </p>
        <a routerLink="/connexion" [queryParams]="{ motdepasse: 'reinitialise' }">Aller à la connexion municipale</a>
      } @else if (linkInvalid()) {
        <p class="notice notice--error" role="alert" data-testid="reset-password-invalid">
          Ce lien de réinitialisation est invalide, déjà utilisé ou a expiré.
        </p>
        <div class="actions">
          <a routerLink="/mot-de-passe-oublie">Demander un nouveau lien</a>
          <a routerLink="/connexion">Retour à la connexion</a>
        </div>
      } @else {
        @if (error()) {
          <p class="notice notice--error" role="alert">{{ error() }}</p>
        }

        <form class="stack" (ngSubmit)="submit()" [attr.aria-busy]="submitting()">
          <label>Nouveau mot de passe
            <div class="cs-password-input-row">
              <input name="newPassword" [type]="showNew() ? 'text' : 'password'"
                [ngModel]="newPassword()" (ngModelChange)="newPassword.set($event)"
                required autocomplete="new-password">
              <button type="button" class="cs-password-toggle"
                [attr.aria-label]="showNew() ? 'Masquer le nouveau mot de passe' : 'Afficher le nouveau mot de passe'"
                (click)="showNew.set(!showNew())">
                <mat-icon fontSet="material-symbols-outlined">{{ showNew() ? 'visibility_off' : 'visibility' }}</mat-icon>
              </button>
            </div>
          </label>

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

          <label>Confirmer le nouveau mot de passe
            <div class="cs-password-input-row">
              <input name="confirmPassword" [type]="showConfirm() ? 'text' : 'password'"
                [ngModel]="confirmPassword()" (ngModelChange)="confirmPassword.set($event)"
                required autocomplete="new-password">
              <button type="button" class="cs-password-toggle"
                [attr.aria-label]="showConfirm() ? 'Masquer la confirmation' : 'Afficher la confirmation'"
                (click)="showConfirm.set(!showConfirm())">
                <mat-icon fontSet="material-symbols-outlined">{{ showConfirm() ? 'visibility_off' : 'visibility' }}</mat-icon>
              </button>
            </div>
          </label>

          <button type="submit" class="admin-primary" [disabled]="submitting()">
            {{ submitting() ? 'Enregistrement…' : 'Enregistrer le nouveau mot de passe' }}
          </button>
        </form>

        <div class="cs-auth-links">
          <a routerLink="/connexion">← Retour à la connexion municipale</a>
        </div>
      }
    </section>
  `,
})
export class ResetPasswordPage {
  private readonly route = inject(ActivatedRoute);
  private readonly router = inject(Router);
  private readonly destroy = inject(DestroyRef);
  private readonly api = inject(DashboardApi);

  readonly token = signal('');
  readonly checking = signal(true);
  readonly linkInvalid = signal(false);
  readonly completed = signal(false);
  readonly submitting = signal(false);
  readonly error = signal('');
  readonly showNew = signal(false);
  readonly showConfirm = signal(false);
  readonly newPassword = signal('');
  readonly confirmPassword = signal('');
  readonly policy = computed(() => validatePasswordPolicy(this.newPassword()));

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
      await this.api.validateResetToken(value);
      this.linkInvalid.set(false);
    } catch {
      this.linkInvalid.set(true);
    } finally {
      this.checking.set(false);
    }
  }

  async submit(): Promise<void> {
    if (this.submitting() || this.linkInvalid()) return;
    this.error.set('');
    const pwd = this.newPassword();
    if (!this.policy().valid) {
      this.error.set('Le mot de passe doit contenir au moins 12 caractères (72 octets maximum, sans caractère nul).');
      return;
    }
    if (pwd !== this.confirmPassword()) {
      this.error.set('Les deux mots de passe ne correspondent pas.');
      return;
    }

    this.submitting.set(true);
    try {
      await this.api.confirmPasswordReset(this.token(), pwd);
      this.newPassword.set('');
      this.confirmPassword.set('');
      this.completed.set(true);
      await this.router.navigate(['/connexion'], { queryParams: { motdepasse: 'reinitialise' } });
    } catch (err) {
      if (err instanceof HttpErrorResponse && err.status === 400 && err.error?.code === 'INVALID_RESET_TOKEN') {
        this.linkInvalid.set(true);
      } else if (err instanceof HttpErrorResponse && err.status === 429) {
        this.error.set('Trop de tentatives. Patientez une minute avant de réessayer.');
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

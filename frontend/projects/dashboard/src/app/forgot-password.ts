import { HttpErrorResponse } from '@angular/common/http';
import { Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { DashboardApi } from './dashboard-api';

const DEFAULT_CONFIRMATION =
  'Si un compte correspond à cette adresse e-mail, vous recevrez un lien permettant de réinitialiser votre mot de passe.';

@Component({
  imports: [FormsModule, RouterLink],
  template: `
    <section class="card stack cs-recovery-card">
      <div class="section-title">
        <p class="eyebrow">Espace municipal</p>
        <h1>Mot de passe oublié</h1>
        <p class="muted">Saisissez votre adresse e-mail professionnelle pour recevoir un lien de réinitialisation.</p>
      </div>

      @if (confirmedMessage()) {
        <p class="notice notice--success" role="status" data-testid="forgot-password-success">{{ confirmedMessage() }}</p>
      }
      @if (error()) {
        <p class="notice notice--error" role="alert">{{ error() }}</p>
      }

      <form class="stack" (ngSubmit)="submit()" [attr.aria-busy]="submitting()">
        <label>Adresse e-mail
          <input name="email" type="email" [(ngModel)]="email" required maxlength="254" autocomplete="email">
        </label>
        <button type="submit" class="admin-primary" [disabled]="submitting()">
          {{ submitting() ? 'Envoi en cours…' : 'Envoyer le lien de réinitialisation' }}
        </button>
      </form>

      <div class="cs-auth-links">
        <a routerLink="/connexion">← Retour à la connexion municipale</a>
      </div>
    </section>
  `,
})
export class ForgotPasswordPage {
  private readonly api = inject(DashboardApi);
  email = '';
  readonly submitting = signal(false);
  readonly confirmedMessage = signal('');
  readonly error = signal('');

  async submit(): Promise<void> {
    if (this.submitting()) return;
    this.error.set('');
    const trimmed = this.email.trim();
    if (!trimmed || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(trimmed)) {
      this.error.set('Veuillez saisir une adresse e-mail valide.');
      return;
    }

    this.submitting.set(true);
    try {
      const response = await this.api.requestPasswordReset(trimmed);
      this.confirmedMessage.set(response?.message || DEFAULT_CONFIRMATION);
    } catch (err) {
      if (err instanceof HttpErrorResponse && err.status === 429) {
        this.error.set('Trop de demandes récentes. Patientez une minute avant de réessayer.');
      } else if (err instanceof HttpErrorResponse && err.status === 400) {
        this.error.set('Veuillez saisir une adresse e-mail valide.');
      } else {
        this.error.set('Le service est temporairement indisponible. Réessayez dans un instant.');
      }
    } finally {
      this.submitting.set(false);
    }
  }
}

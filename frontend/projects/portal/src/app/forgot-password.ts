import { HttpErrorResponse } from '@angular/common/http';
import { Component, inject, signal } from '@angular/core';
import { FormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { MatButtonModule } from '@angular/material/button';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatIconModule } from '@angular/material/icon';
import { MatInputModule } from '@angular/material/input';
import { PortalSession } from './portal-session';

const DEFAULT_CONFIRMATION =
  'Si un compte correspond à cette adresse e-mail, vous recevrez un lien permettant de réinitialiser votre mot de passe.';

@Component({
  imports: [RouterLink, ReactiveFormsModule, MatButtonModule, MatFormFieldModule, MatInputModule, MatIconModule],
  template: `
    <section class="container block">
      <div class="card cs-recovery-card stack">
        <div class="section-title">
          <p class="eyebrow">Récupération de compte</p>
          <h1>Mot de passe oublié</h1>
          <p class="muted">Saisissez l’adresse e-mail associée à votre compte citoyen CivicSignal.</p>
        </div>

        @if (confirmedMessage()) {
          <p class="notice notice--success" role="status" data-testid="forgot-password-success">{{ confirmedMessage() }}</p>
        }
        @if (error()) {
          <p class="notice notice--error" role="alert">{{ error() }}</p>
        }

        <form class="stack" [formGroup]="form" (ngSubmit)="submit()" [attr.aria-busy]="submitting()">
          <mat-form-field appearance="outline">
            <mat-label>Adresse e-mail</mat-label>
            <input matInput type="email" formControlName="email" required autocomplete="email">
            <mat-error>Saisissez une adresse e-mail valide.</mat-error>
          </mat-form-field>

          <button mat-flat-button type="submit" [disabled]="submitting()">
            {{ submitting() ? 'Envoi en cours…' : 'Envoyer le lien de réinitialisation' }}
          </button>
        </form>

        <div class="cs-auth-links">
          <a routerLink="/connexion">← Retour à la connexion</a>
        </div>
      </div>
    </section>
  `,
})
export class ForgotPasswordPage {
  private readonly session = inject(PortalSession);
  readonly submitting = signal(false);
  readonly confirmedMessage = signal('');
  readonly error = signal('');
  readonly form = inject(FormBuilder).nonNullable.group({
    email: ['', [Validators.required, Validators.email, Validators.maxLength(254)]],
  });

  async submit(): Promise<void> {
    if (this.submitting()) return;
    this.error.set('');
    this.form.markAllAsTouched();
    if (!this.form.valid) return;

    this.submitting.set(true);
    try {
      const response = await this.session.requestPasswordReset(this.form.controls.email.value.trim());
      this.confirmedMessage.set(response?.message || DEFAULT_CONFIRMATION);
    } catch (err) {
      if (err instanceof HttpErrorResponse && err.status === 429) {
        this.error.set('Trop de demandes récentes. Veuillez patienter une minute avant de réessayer.');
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

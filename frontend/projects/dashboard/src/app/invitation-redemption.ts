import { Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { DashboardApi } from './dashboard-api';
import { adminError } from './admin-api';

@Component({
  imports: [FormsModule, RouterLink],
  template: `
    <section class="card stack login-card">
      <h1 i18n>Accepter une invitation</h1>
      @if(done()){
        <p role="status" i18n>Invitation acceptée. L’administration doit encore activer votre compte.</p>
        <a routerLink="/connexion" i18n>Retour à la connexion</a>
      }@else{
        <p i18n>Saisissez le code reçu par canal privé, puis choisissez votre mot de passe.</p>
        <form class="stack" #form="ngForm" (ngSubmit)="submit()">
          <label><span i18n>Code d’invitation</span>
            <input name="token" type="password" dir="ltr" autocomplete="off" [(ngModel)]="token"
              required minlength="43" maxlength="43"></label>
          <label><span i18n>Prénom</span><input name="firstName" autocomplete="given-name" [(ngModel)]="firstName" required maxlength="100"></label>
          <label><span i18n>Nom</span><input name="lastName" autocomplete="family-name" [(ngModel)]="lastName" required maxlength="100"></label>
          <label><span i18n>Mot de passe</span><input name="password" type="password" [(ngModel)]="password"
            required minlength="12" maxlength="72" autocomplete="new-password" aria-describedby="invitation-password-rules"></label>
          <small id="invitation-password-rules" i18n>Au moins 12 caractères et au plus 72 octets.</small>
          <label><span i18n>Confirmer le mot de passe</span><input name="confirmation" type="password" [(ngModel)]="confirmation"
            required maxlength="72" autocomplete="new-password"></label>
          @if(confirmation && confirmation!==password){<p role="status" i18n>Les mots de passe doivent être identiques.</p>}
          @if(password && !validPassword()){<p role="status" i18n>Vérifiez la longueur du mot de passe.</p>}
          @if(token && !validToken()){<p role="status" i18n>Vérifiez le code de 43 caractères reçu.</p>}
          <button class="admin-primary" type="submit" [disabled]="busy() || form.invalid || !validPassword()
            || !validToken() || password!==confirmation || !firstName.trim() || !lastName.trim()" i18n>Accepter l’invitation</button>
        </form>
        @if(error()){<p role="alert">{{error()}}</p>}
        <a routerLink="/connexion" i18n>Retour à la connexion</a>
      }
    </section>
  `,
})
export class InvitationRedemption {
  private readonly api = inject(DashboardApi);
  readonly busy = signal(false);
  readonly done = signal(false);
  readonly error = signal('');
  token = ''; firstName = ''; lastName = ''; password = ''; confirmation = '';
  validToken() { return /^[A-Za-z0-9_-]{43}$/.test(this.token); }
  validPassword() {
    return this.password.length >= 12 && !this.password.includes('\0') && new TextEncoder().encode(this.password).length <= 72;
  }
  async submit() {
    if (this.busy() || !this.validToken() || !this.validPassword()
        || this.password !== this.confirmation || !this.firstName.trim() || !this.lastName.trim()) return;
    this.busy.set(true); this.error.set('');
    try {
      await this.api.acceptInvitation({ token: this.token, password: this.password, firstName: this.firstName.trim(),
        lastName: this.lastName.trim() });
      this.token = '';
      this.done.set(true);
    } catch (error) { this.error.set(adminError(error)); }
    finally { this.password = ''; this.confirmation = ''; this.busy.set(false); }
  }
}

import { Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { MatIconModule } from '@angular/material/icon';
import { DashboardApi,errorText } from './dashboard-api';
@Component({imports:[FormsModule, RouterLink, MatIconModule],template:`
  <section class="card stack login-card"><h1>Connexion municipale</h1><p class="muted">Accès réservé au personnel municipal.</p>
  @if(passwordStatus==='reinitialise'){<p class="notice notice--success" role="status">Votre mot de passe a été réinitialisé. Connectez-vous avec votre nouveau mot de passe.</p>}
  @else if(passwordStatus==='modifie'){<p class="notice notice--success" role="status">Votre mot de passe a été modifié. Par sécurité, veuillez vous reconnecter.</p>}
  <form class="stack" (ngSubmit)="submit()"><label>Adresse e-mail<input name="email" type="email" [(ngModel)]="email" required autocomplete="username"></label>
  <label>Mot de passe
    <div class="cs-password-input-row">
      <input name="password" [type]="showPassword() ? 'text' : 'password'" [(ngModel)]="password" required autocomplete="current-password">
      <button type="button" class="cs-password-toggle" [attr.aria-label]="showPassword() ? 'Masquer le mot de passe' : 'Afficher le mot de passe'" (click)="showPassword.set(!showPassword())">
        <mat-icon fontSet="material-symbols-outlined">{{ showPassword() ? 'visibility_off' : 'visibility' }}</mat-icon>
      </button>
    </div>
  </label>
  <button type="submit" class="admin-primary" [disabled]="busy()||!email||!password">{{ busy() ? 'Connexion…' : 'Se connecter' }}</button></form>
  @if(error()){<p class="notice notice--error" role="alert">{{error()}}</p>}
  <div class="cs-auth-links">
    <a routerLink="/mot-de-passe-oublie" data-testid="forgot-password-link">Mot de passe oublié ?</a>
    <a routerLink="/invitation" i18n>J’ai reçu une invitation</a>
  </div></section>`})
export class LoginPage {
  private api=inject(DashboardApi); private router=inject(Router); private route=inject(ActivatedRoute);
  readonly passwordStatus = this.route.snapshot.queryParamMap.get('motdepasse');
  readonly showPassword = signal(false);
  email=''; password=''; busy=signal(false); error=signal('');
  async submit(){if(this.busy())return;this.busy.set(true);this.error.set('');
    try{await this.api.login(this.email,this.password);await this.router.navigateByUrl('/');}
    catch(e){this.error.set(errorText(e));}finally{this.password='';this.busy.set(false);}
  }
}

import { Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Router, RouterLink } from '@angular/router';
import { DashboardApi,errorText } from './dashboard-api';
@Component({imports:[FormsModule, RouterLink],template:`
  <section class="card stack login-card"><h1>Connexion municipale</h1><p>Accès réservé au personnel municipal.</p>
  <form class="stack" (ngSubmit)="submit()"><label>Adresse e-mail<input name="email" type="email" [(ngModel)]="email" required autocomplete="username"></label>
  <label>Mot de passe<input name="password" type="password" [(ngModel)]="password" required autocomplete="current-password"></label>
  <button type="submit" [disabled]="busy()||!email||!password">Se connecter</button></form>
  @if(error()){<p role="alert">{{error()}}</p>}
  <a routerLink="/invitation" i18n>J’ai reçu une invitation</a></section>`})
export class LoginPage {
  private api=inject(DashboardApi); private router=inject(Router);
  email=''; password=''; busy=signal(false); error=signal('');
  async submit(){if(this.busy())return;this.busy.set(true);this.error.set('');
    try{await this.api.login(this.email,this.password);await this.router.navigateByUrl('/');}
    catch(e){this.error.set(errorText(e));}finally{this.password='';this.busy.set(false);}
  }
}

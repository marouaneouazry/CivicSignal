import { Component, inject, signal, effect } from '@angular/core';
import { Router, RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { MatIconModule } from '@angular/material/icon';
import { DashboardApi } from './dashboard-api';
@Component({selector:'app-root',imports:[RouterLink,RouterLinkActive,RouterOutlet,MatIconModule],templateUrl:'./app.html'})
export class App {
  readonly api=inject(DashboardApi); private router=inject(Router); readonly logoutError=signal('');
  constructor(){let hadUser=false;effect(()=>{if(this.api.user()){hadUser=true;}else if(hadUser){hadUser=false;void this.router.navigateByUrl('/connexion');}});}
  async logout(){this.logoutError.set('');try{await this.api.logout();}catch{this.logoutError.set('La révocation de session a échoué. Réessayez la déconnexion.');}await this.router.navigateByUrl('/connexion');}
}

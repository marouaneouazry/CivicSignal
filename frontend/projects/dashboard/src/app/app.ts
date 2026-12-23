import { Component, inject, signal, effect } from '@angular/core';
import { Router, RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { MatIconModule } from '@angular/material/icon';
import { AccountMenuComponent } from 'shared';
import { DashboardApi } from './dashboard-api';
@Component({selector:'app-root',imports:[RouterLink,RouterLinkActive,RouterOutlet,MatIconModule,AccountMenuComponent],templateUrl:'./app.html'})
export class App {
  readonly menuOpen = signal(false);
  readonly api=inject(DashboardApi); private router=inject(Router); readonly logoutError=signal(''); readonly signingOut=signal(false);
  constructor(){let hadUser=false;effect(()=>{if(this.api.user()){hadUser=true;}else if(hadUser){hadUser=false;if(!this.router.url.startsWith('/connexion'))void this.router.navigateByUrl('/connexion');}});}
  async logout(){this.logoutError.set('');this.signingOut.set(true);try{await this.api.logout();}catch{this.logoutError.set('La révocation de session a échoué. Réessayez la déconnexion.');}finally{this.signingOut.set(false);}await this.router.navigateByUrl('/connexion');}
}

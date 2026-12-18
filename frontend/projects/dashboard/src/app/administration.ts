import { Component } from '@angular/core';
import { RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';

@Component({
  imports: [RouterLink, RouterLinkActive, RouterOutlet],
  template: `
    <section class="stack admin-area">
      <h1 class="section-title" i18n>Administration municipale</h1>
      <nav class="admin-nav" aria-label="Rubriques d’administration" i18n-aria-label>
        <a routerLink="services" routerLinkActive="active" ariaCurrentWhenActive="page" i18n>Services</a>
        <a routerLink="personnel" routerLinkActive="active" ariaCurrentWhenActive="page" i18n>Personnel</a>
        <a routerLink="invitations" routerLinkActive="active" ariaCurrentWhenActive="page" i18n>Invitations</a>
        <a routerLink="categories" routerLinkActive="active" ariaCurrentWhenActive="page" i18n>Catégories</a>
      </nav>
      <router-outlet />
    </section>
  `,
})
export class Administration {}

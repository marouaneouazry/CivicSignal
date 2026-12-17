import { Component, input, output } from '@angular/core';

@Component({
  selector: 'dashboard-admin-pager',
  template: `
    @if(total() > 1){
      <nav class="admin-actions" aria-label="Pagination" i18n-aria-label>
        <button type="button" (click)="choose.emit(page()-1)" [disabled]="busy() || page()===0" i18n>Précédent</button>
        <span aria-live="polite" i18n>Page {{page()+1}} sur {{total()}}</span>
        <button type="button" (click)="choose.emit(page()+1)" [disabled]="busy() || page()+1>=total()" i18n>Suivant</button>
      </nav>
    }
  `,
})
export class AdminPager {
  readonly page = input.required<number>();
  readonly total = input.required<number>();
  readonly busy = input(false);
  readonly choose = output<number>();
}

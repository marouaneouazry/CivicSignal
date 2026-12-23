import {
  Component,
  ElementRef,
  HostListener,
  computed,
  inject,
  input,
  output,
  signal,
  viewChild,
} from '@angular/core';
import { Router } from '@angular/router';
import { MatIconModule } from '@angular/material/icon';
import { formatRoleLabel, userInitials } from './account-utils';

@Component({
  selector: 'cs-account-menu',
  imports: [MatIconModule],
  template: `
    <div class="cs-account-menu">
      <button
        #triggerBtn
        type="button"
        class="cs-account-trigger"
        data-testid="account-menu-trigger"
        aria-haspopup="menu"
        [attr.aria-expanded]="open()"
        [attr.aria-controls]="menuId"
        aria-label="Menu du compte"
        (click)="toggle($event)"
        (keydown)="onTriggerKeydown($event)"
      >
        <span class="cs-avatar" aria-hidden="true">{{ initials() }}</span>
        <span class="cs-account-trigger-text">
          <span class="cs-account-trigger-name">{{ fullName() }}</span>
        </span>
        <mat-icon class="cs-account-chevron" fontSet="material-symbols-outlined" aria-hidden="true">
          {{ open() ? 'expand_less' : 'expand_more' }}
        </mat-icon>
      </button>

      @if (open()) {
        <div
          #menuEl
          [id]="menuId"
          class="cs-account-dropdown"
          data-testid="account-menu-dropdown"
          role="menu"
          aria-label="Options du compte"
          (keydown)="onMenuKeydown($event)"
        >
          <div class="cs-account-dropdown-head">
            <span class="cs-avatar cs-avatar--sm" aria-hidden="true">{{ initials() }}</span>
            <div class="cs-account-dropdown-meta">
              <strong class="cs-account-dropdown-name">{{ fullName() }}</strong>
              <span class="cs-account-dropdown-role">{{ roleLabel() }}</span>
            </div>
          </div>

          <div class="cs-account-dropdown-group">
            <button
              type="button"
              role="menuitem"
              class="cs-account-item"
              data-testid="account-menu-profile"
              (click)="navigate(profileRoute())"
            >
              <mat-icon fontSet="material-symbols-outlined" aria-hidden="true">person</mat-icon>
              <span>Mon profil</span>
            </button>
            <button
              type="button"
              role="menuitem"
              class="cs-account-item"
              data-testid="account-menu-security"
              (click)="navigate(profileRoute(), 'securite')"
            >
              <mat-icon fontSet="material-symbols-outlined" aria-hidden="true">lock</mat-icon>
              <span>Sécurité du compte</span>
            </button>
          </div>

          <div class="cs-account-dropdown-divider" role="separator"></div>

          <div class="cs-account-dropdown-group">
            <button
              type="button"
              role="menuitem"
              class="cs-account-item cs-account-item--danger"
              data-testid="account-menu-logout"
              [disabled]="signingOut()"
              (click)="triggerSignOut()"
            >
              <mat-icon fontSet="material-symbols-outlined" aria-hidden="true">logout</mat-icon>
              <span>{{ logoutFailed() ? 'Réessayer la déconnexion' : (signingOut() ? 'Déconnexion…' : 'Se déconnecter') }}</span>
            </button>
          </div>
        </div>
      }
    </div>
  `,
})
export class AccountMenuComponent {
  private static nextId = 0;

  private readonly host = inject(ElementRef<HTMLElement>);
  private readonly router = inject(Router);

  readonly firstName = input<string | null | undefined>('');
  readonly lastName = input<string | null | undefined>('');
  readonly roles = input<readonly string[] | null | undefined>([]);
  readonly profileRoute = input<string>('/mon-profil');
  readonly signingOut = input<boolean>(false);
  readonly logoutFailed = input<boolean>(false);
  readonly signOut = output<void>();

  readonly open = signal(false);
  readonly menuId = `cs-account-menu-${++AccountMenuComponent.nextId}`;

  readonly triggerBtn = viewChild<ElementRef<HTMLButtonElement>>('triggerBtn');
  readonly menuEl = viewChild<ElementRef<HTMLElement>>('menuEl');

  readonly initials = computed(() => userInitials(this.firstName(), this.lastName()));
  readonly fullName = computed(() => {
    const combined = `${this.firstName() ?? ''} ${this.lastName() ?? ''}`.trim();
    return combined || 'Mon compte';
  });
  readonly roleLabel = computed(() => formatRoleLabel(this.roles()));

  toggle(event: Event): void {
    event.stopPropagation();
    const willOpen = !this.open();
    this.open.set(willOpen);
    if (willOpen) {
      queueMicrotask(() => this.focusItem(0));
    }
  }

  close(returnFocus = false): void {
    if (!this.open()) return;
    this.open.set(false);
    if (returnFocus) {
      queueMicrotask(() => this.triggerBtn()?.nativeElement.focus());
    }
  }

  navigate(route: string, fragment?: string): void {
    this.close(false);
    void this.router.navigate([route], fragment ? { fragment } : undefined);
  }

  triggerSignOut(): void {
    this.close(false);
    this.signOut.emit();
  }

  onTriggerKeydown(event: KeyboardEvent): void {
    if (event.key === 'ArrowDown' || event.key === 'Enter' || event.key === ' ') {
      if (!this.open()) {
        event.preventDefault();
        this.open.set(true);
        queueMicrotask(() => this.focusItem(0));
      }
    } else if (event.key === 'Escape' && this.open()) {
      event.preventDefault();
      this.close(true);
    }
  }

  onMenuKeydown(event: KeyboardEvent): void {
    const items = this.menuItems();
    if (event.key === 'Escape') {
      event.preventDefault();
      this.close(true);
      return;
    }
    if (event.key === 'Tab') {
      this.close(false);
      return;
    }
    if (!items.length) return;
    const active = document.activeElement as HTMLElement | null;
    const index = items.indexOf(active as HTMLButtonElement);
    if (event.key === 'ArrowDown') {
      event.preventDefault();
      this.focusItem((index + 1 + items.length) % items.length);
    } else if (event.key === 'ArrowUp') {
      event.preventDefault();
      this.focusItem((index - 1 + items.length) % items.length);
    } else if (event.key === 'Home') {
      event.preventDefault();
      this.focusItem(0);
    } else if (event.key === 'End') {
      event.preventDefault();
      this.focusItem(items.length - 1);
    }
  }

  @HostListener('document:click', ['$event'])
  onDocumentClick(event: MouseEvent): void {
    if (!this.open()) return;
    const target = event.target as Node | null;
    if (target && !this.host.nativeElement.contains(target)) {
      this.close(false);
    }
  }

  @HostListener('document:keydown.escape')
  onDocumentEscape(): void {
    if (this.open()) {
      this.close(true);
    }
  }

  private menuItems(): HTMLButtonElement[] {
    const root = this.menuEl()?.nativeElement;
    if (!root) return [];
    return Array.from(root.querySelectorAll<HTMLButtonElement>('[role="menuitem"]:not(:disabled)'));
  }

  private focusItem(index: number): void {
    const items = this.menuItems();
    items[index]?.focus();
  }
}

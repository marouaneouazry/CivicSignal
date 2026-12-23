import { HttpErrorResponse } from '@angular/common/http';
import { Component, inject, signal } from '@angular/core';
import { FormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { MatButtonModule } from '@angular/material/button';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatInputModule } from '@angular/material/input';
import { MatIconModule } from '@angular/material/icon';
import { protectedDestination } from './portal-auth';
import { CitizenRoleError, PortalSession } from './portal-session';

@Component({
  imports: [RouterLink, ReactiveFormsModule, MatButtonModule, MatFormFieldModule, MatInputModule, MatIconModule],
  templateUrl: './account.html',
})
export class AccountPage {
  private readonly route = inject(ActivatedRoute);
  private readonly router = inject(Router);
  readonly session = inject(PortalSession);
  readonly register = this.route.snapshot.data['register'] === true;
  readonly destination = protectedDestination(this.route.snapshot.queryParamMap.get('retour'));
  readonly registered = this.route.snapshot.queryParamMap.get('inscrit') === '1';
  readonly passwordStatus = this.route.snapshot.queryParamMap.get('motdepasse');
  readonly showPassword = signal(false);
  readonly submitting = signal(false);
  readonly error = signal('');
  readonly form = inject(FormBuilder).nonNullable.group({
    firstName: ['', this.register ? [Validators.pattern(/\S/), Validators.required, Validators.maxLength(100)] : []],
    lastName: ['', this.register ? [Validators.pattern(/\S/), Validators.required, Validators.maxLength(100)] : []],
    email: ['', [Validators.required, Validators.email, Validators.maxLength(254)]],
    password: ['', [
      Validators.required,
      ...(this.register ? [Validators.minLength(12)] : []),
      control => new TextEncoder().encode(control.value ?? '').length > 72 || control.value?.includes('\0')
        ? { passwordBytes: true } : null,
    ]],
  });

  async submit(): Promise<void> {
    if (this.submitting()) return;
    this.error.set('');
    this.form.markAllAsTouched();
    if (!this.form.valid) return;

    this.submitting.set(true);
    const values = this.form.getRawValue();
    try {
      if (this.register) {
        await this.session.register({
          ...values,
          firstName: values.firstName.trim(),
          lastName: values.lastName.trim(),
        });
        this.form.controls.password.reset();
        await this.router.navigate(['/connexion'], { queryParams: { inscrit: '1', retour: this.destination } });
      } else {
        await this.session.login(values.email, values.password);
        this.form.controls.password.reset();
        await this.router.navigateByUrl(this.destination ?? '/');
      }
    } catch (error) {
      this.form.controls.password.setValue('');
      this.showError(error);
    } finally {
      this.submitting.set(false);
    }
  }

  fieldError(field: keyof AccountPage['form']['controls']): string {
    const errors = this.form.controls[field].errors;
    if (errors?.['server']) return 'Vérifiez cette valeur.';
    if (field === 'email') return 'Saisissez une adresse e-mail valide.';
    if (field === 'password') {
      if (errors?.['passwordBytes']) return 'Utilisez un mot de passe de 72 octets maximum, sans caractère nul.';
      return this.register ? 'Saisissez au moins 12 caractères.' : 'Saisissez votre mot de passe.';
    }
    return 'Saisissez entre 1 et 100 caractères.';
  }

  private showError(error: unknown): void {
    if (error instanceof CitizenRoleError) {
      this.error.set('Ce compte ne peut pas accéder à l’espace citoyen.');
      return;
    }
    if (error instanceof HttpErrorResponse) {
      switch (error.status) {
        case 400: {
          const violations: unknown = error.error?.violations;
          if (Array.isArray(violations)) {
            for (const violation of violations) {
              const field = violation?.field as keyof AccountPage['form']['controls'];
              if (typeof field === 'string' && Object.hasOwn(this.form.controls, field)) {
                this.form.controls[field].setErrors({ server: true });
              }
            }
          }
          this.error.set('Vérifiez les informations saisies.');
          return;
        }
        case 401:
          this.error.set('Adresse e-mail ou mot de passe incorrect.');
          return;
        case 403:
          this.error.set('La connexion depuis cette adresse est refusée.');
          return;
        case 409:
          this.error.set('Un compte utilise déjà cette adresse e-mail.');
          return;
        case 429:
          this.error.set('Trop de tentatives. Réessayez dans un instant.');
          return;
      }
    }
    this.error.set('Le service est indisponible. Vérifiez votre connexion et réessayez.');
  }
}

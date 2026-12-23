import { HttpBackend, HttpClient, HttpErrorResponse } from '@angular/common/http';
import { DOCUMENT, DestroyRef, Injectable, InjectionToken, computed, inject, signal } from '@angular/core';
import { firstValueFrom } from 'rxjs';

export const PORTAL_API = new InjectionToken<string>('Citizen Gateway URL', {
  providedIn: 'root',
  factory: () => {
    const location = inject(DOCUMENT).location;
    return location?.hostname === 'localhost' && location.port === '4200'
      ? 'http://localhost:8080/api'
      : '/api';
  },
});

export interface Citizen {
  id: string;
  email?: string;
  firstName: string;
  lastName: string;
  phone?: string | null;
  enabled: boolean;
  roles: string[];
  departmentId?: string | null;
  createdAt?: string | null;
}

interface SessionResponse {
  accessToken: string;
  tokenType: string;
  expiresIn: number;
}

export interface Registration {
  firstName: string;
  lastName: string;
  email: string;
  password: string;
}

interface Session {
  token: string;
  expiresAt: number;
  generation: number;
  user: Citizen;
}

export class CitizenRoleError extends Error {}

@Injectable({ providedIn: 'root' })
export class PortalSession {
  private readonly http = new HttpClient(inject(HttpBackend));
  private readonly api = inject(PORTAL_API);
  private readonly browser = inject(DOCUMENT).defaultView;
  private readonly current = signal<Session | null>(null);
  private readonly failure = signal<'expired' | 'unavailable' | null>(null);
  private refreshInFlight: Promise<Session> | null = null;
  private cookieQueue: Promise<unknown> = Promise.resolve();
  private generation = 0;
  private restorationAttempted = false;
  private timer?: ReturnType<typeof setTimeout>;
  readonly user = computed(() => this.current()?.user ?? null);
  readonly notice = this.failure.asReadonly();

  constructor() {
    inject(DestroyRef).onDestroy(() => this.clear());
  }

  register(input: Registration): Promise<Citizen> {
    return firstValueFrom(this.http.post<Citizen>(this.api + '/auth/register', input));
  }

  requestPasswordReset(email: string): Promise<{ message: string }> {
    return firstValueFrom(
      this.http.post<{ message: string }>(this.api + '/auth/password-reset/request', { email }),
    );
  }

  validateResetToken(token: string): Promise<{ valid: boolean; loginTarget: string }> {
    return firstValueFrom(
      this.http.post<{ valid: boolean; loginTarget: string }>(this.api + '/auth/password-reset/validate', { token }),
    );
  }

  confirmPasswordReset(token: string, newPassword: string): Promise<{ loginTarget: string }> {
    return firstValueFrom(
      this.http.post<{ loginTarget: string }>(
        this.api + '/auth/password-reset/confirm',
        { token, newPassword },
        { withCredentials: true },
      ),
    );
  }

  updateUser(user: Citizen): void {
    const active = this.current();
    if (!active) return;
    this.current.set({ ...active, user });
  }

  clearAfterPasswordChange(): void {
    this.restorationAttempted = true;
    this.clear(null);
  }

  async login(email: string, password: string): Promise<void> {
    this.restorationAttempted = true;
    this.clear();
    const generation = this.generation;
    await this.cookieOperation(async () => {
      const response = await firstValueFrom(
        this.http.post<SessionResponse>(this.api + '/auth/login', { email, password }, { withCredentials: true }),
      );
      await this.identify(response, generation);
    });
  }

  async restore(): Promise<boolean> {
    const active = this.current();
    if (active && active.expiresAt > Date.now()) return true;
    if (!active && this.restorationAttempted && !this.refreshInFlight) return false;

    this.restorationAttempted = true;
    try {
      await this.renew();
      return this.current() !== null;
    } catch {
      return false;
    }
  }

  logout(): Promise<void> {
    this.restorationAttempted = true;
    this.clear();
    return this.cookieOperation(() =>
      firstValueFrom(this.http.post<void>(this.api + '/auth/logout', null, { withCredentials: true })),
    );
  }

  forRequest(): Session | null {
    return this.current();
  }

  async recover(sent: Session): Promise<Session> {
    const current = this.current();
    if (!current || current.generation !== sent.generation) throw new Error('Session changed');
    return current.token === sent.token || current.expiresAt <= Date.now() ? this.renew() : current;
  }

  reject(token: Session): void {
    if (this.current() === token) this.clear('expired');
  }

  private renew(): Promise<Session> {
    if (this.refreshInFlight) return this.refreshInFlight;
    const generation = this.generation;
    const hadSession = this.current() !== null;
    const pending = this.cookieOperation(async () => {
      if (generation !== this.generation) throw new Error('Session changed');
      const response = await firstValueFrom(
        this.http.post<SessionResponse>(this.api + '/auth/refresh', null, { withCredentials: true }),
      );
      return this.identify(response, generation);
    })
      .catch((error: unknown) => {
        if (generation === this.generation) {
          const denied = error instanceof CitizenRoleError ||
            (error instanceof HttpErrorResponse && (error.status === 401 || error.status === 403));
          this.clear(denied ? (hadSession ? 'expired' : null) : 'unavailable');
        }
        throw error;
      })
      .finally(() => {
        if (this.refreshInFlight === pending) this.refreshInFlight = null;
      });

    this.refreshInFlight = pending;
    return pending;
  }

  private async identify(response: SessionResponse, generation: number): Promise<Session> {
    if (generation !== this.generation) throw new Error('Session changed');
    if (!response.accessToken || response.tokenType !== 'Bearer' || !Number.isFinite(response.expiresIn) ||
        response.expiresIn <= 0 || response.expiresIn > 900) {
      throw new Error('Invalid session response');
    }
    const expiresAt = Date.now() + response.expiresIn * 1000;
    const user = await firstValueFrom(
      this.http.get<Citizen>(this.api + '/users/me', { headers: { Authorization: 'Bearer ' + response.accessToken } }),
    );
    if (generation !== this.generation) throw new Error('Session changed');
    if (user.enabled !== true || !Array.isArray(user.roles) || !user.roles.includes('CITIZEN')) {
      throw new CitizenRoleError();
    }

    const session = { token: response.accessToken, expiresAt, generation, user };
    this.current.set(session);
    this.failure.set(null);
    clearTimeout(this.timer);
    this.timer = setTimeout(() => {
      if (this.current() === session) void this.renew().catch(() => undefined);
    }, Math.max(0, expiresAt - Date.now()));
    return session;
  }

  private clear(reason: 'expired' | 'unavailable' | null = null): void {
    this.generation++;
    this.refreshInFlight = null;
    clearTimeout(this.timer);
    this.current.set(null);
    this.failure.set(reason);
  }

  private cookieOperation<T>(operation: () => Promise<T>): Promise<T> {
    const run = () => {
      const locks = this.browser?.navigator.locks;
      return locks ? locks.request('civicsignal-portal-auth-cookie', operation) : operation();
    };
    const pending = this.cookieQueue.then(run, run);
    this.cookieQueue = pending.then(() => undefined, () => undefined);
    return pending;
  }
}

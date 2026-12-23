import { HttpErrorResponse, HttpInterceptorFn } from '@angular/common/http';
import { DOCUMENT, inject } from '@angular/core';
import { CanActivateFn, Router } from '@angular/router';
import { catchError, from, switchMap, throwError } from 'rxjs';
import { PORTAL_API, PortalSession } from './portal-session';

export function protectedDestination(url: string | null): string | null {
  const path = url?.split(/[?#]/, 1)[0];
  if (!path) return null;
  return path === '/signaler' || path === '/mes-signalements' || path === '/mon-profil' || path === '/notifications' ||
    /^\/mes-signalements\/[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i.test(path) ? path : null;
}

export const citizenGuard: CanActivateFn = async (_route, state) => {
  const session = inject(PortalSession);
  const router = inject(Router);
  return await session.restore() || router.createUrlTree(['/connexion'], {
    queryParams: { retour: protectedDestination(state.url) },
  });
};

export const citizenInterceptor: HttpInterceptorFn = (request, next) => {
  const document = inject(DOCUMENT);
  const api = new URL(inject(PORTAL_API), document.baseURI);
  const target = new URL(request.url, document.baseURI);
  if (target.origin !== api.origin || !target.pathname.startsWith(api.pathname + '/') ||
      target.pathname.startsWith(api.pathname + '/auth/')) {
    return next(request);
  }

  const session = inject(PortalSession);
  const sent = session.forRequest();
  if (!sent) return next(request);

  const send = (token: string) => next(request.clone({ setHeaders: { Authorization: 'Bearer ' + token } }));
  const retry = () => from(session.recover(sent)).pipe(
    switchMap(fresh => send(fresh.token).pipe(
      catchError((error: unknown) => {
        if (error instanceof HttpErrorResponse && error.status === 401) session.reject(fresh);
        return throwError(() => error);
      }),
    )),
  );

  if (sent.expiresAt <= Date.now()) return retry();
  return send(sent.token).pipe(
    catchError((error: unknown) => error instanceof HttpErrorResponse && error.status === 401
      ? retry()
      : throwError(() => error)),
  );
}

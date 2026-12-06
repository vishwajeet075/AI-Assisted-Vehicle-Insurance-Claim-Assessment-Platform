import { CanActivateFn, Router } from '@angular/router';
import { inject } from '@angular/core';
import { catchError, map, of } from 'rxjs';
import { AuthService } from './auth.service';

export const authGuard: CanActivateFn = () => {
  const auth = inject(AuthService);
  const router = inject(Router);

  if (!auth.token) {
    return router.parseUrl('/login');
  }

  return auth.restoreSession().pipe(
    map(() => true),
    catchError(() => of(router.parseUrl('/login')))
  );
};

export const customerGuard: CanActivateFn = () => {
  const auth = inject(AuthService);
  const router = inject(Router);

  if (!auth.token) {
    return router.parseUrl('/login');
  }

  return auth.restoreSession().pipe(
    map((profile) =>
      profile.role === 'customer' ? true : router.parseUrl('/review-queue')
    ),
    catchError(() => of(router.parseUrl('/login')))
  );
};

export const staffGuard: CanActivateFn = () => {
  const auth = inject(AuthService);
  const router = inject(Router);

  if (!auth.token) {
    return router.parseUrl('/login');
  }

  return auth.restoreSession().pipe(
    map((profile) =>
      profile.role === 'customer' ? router.parseUrl('/claims') : true
    ),
    catchError(() => of(router.parseUrl('/login')))
  );
};

export const guestGuard: CanActivateFn = () => {
  const auth = inject(AuthService);
  const router = inject(Router);

  if (!auth.token) {
    return true;
  }

  return auth.restoreSession().pipe(
    map((profile) =>
      router.parseUrl(profile.role === 'customer' ? '/claims' : '/review-queue')
    ),
    catchError(() => of(true))
  );
};

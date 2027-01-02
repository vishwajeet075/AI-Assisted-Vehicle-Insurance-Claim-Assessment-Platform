import { HttpErrorResponse, HttpInterceptorFn } from '@angular/common/http';
import { inject } from '@angular/core';
import { retry, timeout, timer } from 'rxjs';
import { AuthService } from './auth.service';
import { BackendStatusService } from './backend-status.service';

const REQUEST_TIMEOUT_MS = 95_000;
const RETRYABLE_COLD_START_STATUSES = new Set([0, 502, 503, 504]);

export const authInterceptor: HttpInterceptorFn = (request, next) => {
  const token = inject(AuthService).token;
  const backendStatus = inject(BackendStatusService);
  const authorizedRequest = token
    ? request.clone({ setHeaders: { Authorization: `Bearer ${token}` } })
    : request;

  const isSafeToRetry =
    request.method === 'GET' ||
    request.method === 'OPTIONS' ||
    request.url.endsWith('/auth/login') ||
    request.url.endsWith('/auth/policy-extract');

  return next(authorizedRequest).pipe(
    timeout(REQUEST_TIMEOUT_MS),
    retry({
      count: isSafeToRetry ? 2 : 0,
      delay: (error) => {
        if (
          error instanceof HttpErrorResponse &&
          RETRYABLE_COLD_START_STATUSES.has(error.status)
        ) {
          backendStatus.state.set('waking');
          return timer(3500);
        }
        throw error;
      }
    })
  );
};

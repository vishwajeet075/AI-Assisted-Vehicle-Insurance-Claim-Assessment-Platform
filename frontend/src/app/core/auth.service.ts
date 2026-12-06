import { HttpClient } from '@angular/common/http';
import { Injectable, computed, inject, signal } from '@angular/core';
import { Observable, catchError, map, of, switchMap, tap, throwError } from 'rxjs';
import { environment } from '../../environments/environment';
import { AccessTokenResponse, PolicyExtractionResponse, UserProfile } from './models';

const TOKEN_KEY = 'vehicle-claim-access-token';

@Injectable({ providedIn: 'root' })
export class AuthService {
  private readonly http = inject(HttpClient);
  private readonly apiUrl = environment.apiBaseUrl;
  private readonly currentUserSignal = signal<UserProfile | null>(null);

  readonly currentUser = this.currentUserSignal.asReadonly();
  readonly isAuthenticated = computed(() => this.currentUserSignal() !== null);

  get token(): string | null {
    return sessionStorage.getItem(TOKEN_KEY);
  }

  login(email: string, password: string): Observable<UserProfile> {
    return this.issueToken('/auth/login', { email, password });
  }

  extractPolicy(file: File): Observable<PolicyExtractionResponse> {
    const form = new FormData();
    form.append('file', file);
    return this.http.post<PolicyExtractionResponse>(
      `${this.apiUrl}/auth/policy-extract`,
      form
    );
  }

  register(
    email: string,
    password: string,
    policyDocumentId: number,
    confirmedPolicy: Record<string, unknown>
  ): Observable<UserProfile> {
    return this.issueToken('/auth/register', {
      email,
      password,
      policy_document_id: policyDocumentId,
      confirmed_policy: confirmedPolicy
    });
  }

  restoreSession(): Observable<UserProfile> {
    const user = this.currentUserSignal();
    if (user) {
      return of(user);
    }

    if (!this.token) {
      return throwError(() => new Error('You are not signed in.'));
    }

    return this.http.get<UserProfile>(`${this.apiUrl}/auth/me`).pipe(
      tap((profile) => this.currentUserSignal.set(profile)),
      catchError((error: unknown) => {
        this.clearSession();
        return throwError(() => error);
      })
    );
  }

  clearSession(): void {
    sessionStorage.removeItem(TOKEN_KEY);
    this.currentUserSignal.set(null);
  }

  private issueToken(
    path: string,
    credentials: Record<string, unknown>
  ): Observable<UserProfile> {
    return this.http.post<AccessTokenResponse>(`${this.apiUrl}${path}`, credentials).pipe(
      tap((response) => sessionStorage.setItem(TOKEN_KEY, response.access_token)),
      switchMap(() => this.restoreSession()),
      catchError((error: unknown) => {
        this.clearSession();
        return throwError(() => error);
      })
    );
  }
}

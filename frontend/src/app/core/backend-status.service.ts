import { HttpClient } from '@angular/common/http';
import { Injectable, inject, signal } from '@angular/core';
import { catchError, of, retry, timer } from 'rxjs';
import { environment } from '../../environments/environment';

export type BackendWarmupState = 'checking' | 'waking' | 'ready';

@Injectable({ providedIn: 'root' })
export class BackendStatusService {
  private readonly http = inject(HttpClient);
  private started = false;

  readonly state = signal<BackendWarmupState>('checking');

  warmUp(): void {
    if (this.started) {
      return;
    }
    this.started = true;

    const slowTimer = setTimeout(() => {
      if (this.state() === 'checking') {
        this.state.set('waking');
      }
    }, 2500);

    this.http
      .get(`${environment.apiBaseUrl}/health`)
      .pipe(
        retry({
          count: 4,
          delay: (error) => {
            const status = error?.status;
            if (status === 0 || status === 502 || status === 503 || status === 504) {
              this.state.set('waking');
              return timer(4000);
            }
            throw error;
          }
        }),
        catchError(() => of(null))
      )
      .subscribe((res) => {
        clearTimeout(slowTimer);
        if (res !== null) {
          this.state.set('ready');
        }
      });
  }
}

import { Routes } from '@angular/router';
import { authGuard, customerGuard, guestGuard, staffGuard } from './core/auth.guard';

export const routes: Routes = [
  {
    path: 'login',
    loadComponent: () =>
      import('./pages/auth-page/auth-page.component').then((module) => module.AuthPageComponent),
    canActivate: [guestGuard],
    data: { mode: 'login' }
  },
  {
    path: 'register',
    loadComponent: () =>
      import('./pages/auth-page/auth-page.component').then((module) => module.AuthPageComponent),
    canActivate: [guestGuard],
    data: { mode: 'register' }
  },
  {
    path: '',
    loadComponent: () =>
      import('./layout/shell/shell.component').then((module) => module.ShellComponent),
    canActivate: [authGuard],
    children: [
      { path: '', pathMatch: 'full', redirectTo: 'claims' },
      {
        path: 'claims',
        loadComponent: () =>
          import('./pages/claims-list/claims-list.component').then(
            (module) => module.ClaimsListComponent
          ),
        canActivate: [customerGuard]
      },
      {
        path: 'policies',
        loadComponent: () =>
          import('./pages/vehicles-policies/vehicles-policies.component').then(
            (module) => module.VehiclesPoliciesComponent
          ),
        canActivate: [customerGuard]
      },
      {
        path: 'claims/new',
        loadComponent: () =>
          import('./pages/claim-create/claim-create.component').then(
            (module) => module.ClaimCreateComponent
          ),
        canActivate: [customerGuard]
      },
      {
        path: 'claims/:id',
        loadComponent: () =>
          import('./pages/claim-detail/claim-detail.component').then(
            (module) => module.ClaimDetailComponent
          )
      },
      {
        path: 'review-queue',
        loadComponent: () =>
          import('./pages/review-queue/review-queue.component').then(
            (module) => module.ReviewQueueComponent
          ),
        canActivate: [staffGuard]
      },
      {
        path: 'analytics',
        loadComponent: () =>
          import('./pages/analytics-dashboard/analytics-dashboard.component').then(
            (module) => module.AnalyticsDashboardComponent
          ),
        canActivate: [staffGuard]
      }
    ]
  },
  { path: '**', redirectTo: 'claims' }
];

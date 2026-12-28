import { Component, inject } from '@angular/core';
import { Router, RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { MatButtonModule } from '@angular/material/button';
import { MatMenuModule } from '@angular/material/menu';
import { AuthService } from '../../core/auth.service';

@Component({
  selector: 'app-shell',
  imports: [MatButtonModule, MatMenuModule, RouterLink, RouterLinkActive, RouterOutlet],
  templateUrl: './shell.component.html',
  styleUrl: './shell.component.scss'
})
export class ShellComponent {
  private readonly auth = inject(AuthService);
  private readonly router = inject(Router);

  navOpen = false;

  get userEmail(): string {
    return this.auth.currentUser()?.email ?? '';
  }

  get isCustomer(): boolean {
    return this.auth.currentUser()?.role === 'customer';
  }

  get isAdmin(): boolean {
    return this.auth.currentUser()?.role === 'admin';
  }

  get homeLink(): string {
    if (this.isCustomer) {
      return '/claims';
    }
    return this.isAdmin ? '/analytics' : '/review-queue';
  }

  get workspaceLabel(): string {
    return this.isCustomer ? 'CUSTOMER PORTAL' : 'STAFF PORTAL';
  }

  get roleLabel(): string {
    const role = this.auth.currentUser()?.role;
    if (role === 'claims_officer') {
      return 'Claims officer';
    }
    if (role === 'fraud_investigator') {
      return 'Fraud investigator';
    }
    if (role === 'admin') {
      return 'Administrator';
    }
    return 'Customer account';
  }

  get initials(): string {
    return this.userEmail.slice(0, 1).toUpperCase() || 'C';
  }

  closeNavigation(): void {
    this.navOpen = false;
  }

  signOut(): void {
    this.auth.clearSession();
    void this.router.navigateByUrl('/login');
  }
}

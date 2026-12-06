import { ComponentFixture, TestBed } from '@angular/core/testing';
import { provideRouter, Router } from '@angular/router';
import { signal } from '@angular/core';
import { OverlayContainer } from '@angular/cdk/overlay';
import { AuthService } from '../../core/auth.service';
import { ShellComponent } from './shell.component';

describe('ShellComponent', () => {
  let fixture: ComponentFixture<ShellComponent>;
  let clearSession: jasmine.Spy;
  let router: Router;
  let overlayContainer: OverlayContainer;

  beforeEach(async () => {
    clearSession = jasmine.createSpy('clearSession');
    await TestBed.configureTestingModule({
      imports: [ShellComponent],
      providers: [
        {
          provide: AuthService,
          useValue: {
            currentUser: signal({
              id: 1,
              email: 'customer@example.com',
              role: 'customer',
              created_at: '2026-01-01T00:00:00'
            }),
            clearSession
          }
        },
        provideRouter([])
      ]
    }).compileComponents();
    fixture = TestBed.createComponent(ShellComponent);
    router = TestBed.inject(Router);
    overlayContainer = TestBed.inject(OverlayContainer);
    spyOn(router, 'navigateByUrl').and.resolveTo(true);
    fixture.detectChanges();
  });

  afterEach(() => {
    overlayContainer.ngOnDestroy();
  });

  it('shows the email initial in a profile button and provides sign out in its menu', async () => {
    const profileButton: HTMLButtonElement =
      fixture.nativeElement.querySelector('.avatar-trigger');
    expect(profileButton.textContent.trim()).toBe('C');

    profileButton.click();
    fixture.detectChanges();
    await fixture.whenStable();

    const menu = overlayContainer.getContainerElement();
    expect(menu.textContent).toContain('customer@example.com');
    const signOutButton = Array.from(
      menu.querySelectorAll<HTMLButtonElement>('.mat-mdc-menu-item')
    ).find((button) => button.textContent?.includes('Sign out'));
    expect(signOutButton).toBeDefined();

    signOutButton?.click();
    expect(clearSession).toHaveBeenCalled();
    expect(router.navigateByUrl).toHaveBeenCalledWith('/login');
  });
});

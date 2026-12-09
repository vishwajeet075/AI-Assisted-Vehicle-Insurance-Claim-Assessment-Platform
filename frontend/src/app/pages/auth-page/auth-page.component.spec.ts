import { ComponentFixture, TestBed } from '@angular/core/testing';
import { ActivatedRoute, provideRouter } from '@angular/router';
import { of } from 'rxjs';
import { AuthService } from '../../core/auth.service';
import { AuthPageComponent } from './auth-page.component';

describe('AuthPageComponent registration', () => {
  let fixture: ComponentFixture<AuthPageComponent>;
  let auth: jasmine.SpyObj<AuthService>;

  beforeEach(async () => {
    auth = jasmine.createSpyObj<AuthService>('AuthService', [
      'extractPolicy',
      'register',
      'login'
    ]);
    auth.register.and.returnValue(
      of({
        id: 1,
        email: 'new.customer@example.com',
        role: 'customer',
        created_at: '2026-01-01T00:00:00'
      })
    );
    await TestBed.configureTestingModule({
      imports: [AuthPageComponent],
      providers: [
        { provide: AuthService, useValue: auth },
        provideRouter([]),
        {
          provide: ActivatedRoute,
          useValue: { snapshot: { data: { mode: 'register' } } }
        }
      ]
    }).compileComponents();
    fixture = TestBed.createComponent(AuthPageComponent);
    fixture.detectChanges();
  });

  it('allows customer-confirmed policy registration when enabled', () => {
    const component = fixture.componentInstance;
    component.submit();

    expect(component.registrationEnabled).toBeTrue();
    expect(component.policyReady).toBeFalse();
    expect(auth.extractPolicy).not.toHaveBeenCalled();
    expect(auth.register).not.toHaveBeenCalled();
    expect(fixture.nativeElement.textContent).toContain(
      'Upload your policy PDF and confirm the extracted details'
    );
    const policyFileInput = fixture.nativeElement.querySelector(
      '#policyPdf'
    ) as HTMLInputElement;
    expect(policyFileInput.disabled).toBeFalse();
  });
});

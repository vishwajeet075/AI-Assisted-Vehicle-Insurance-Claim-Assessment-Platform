import { TestBed } from '@angular/core/testing';
import { provideRouter, Router } from '@angular/router';
import { of } from 'rxjs';
import { ClaimApiService } from '../../core/claim-api.service';
import { Claim, Policy } from '../../core/models';
import { ClaimCreateComponent } from './claim-create.component';

describe('ClaimCreateComponent', () => {
  let api: jasmine.SpyObj<ClaimApiService>;
  let router: Router;
  let createdClaim: Claim;

  beforeEach(async () => {
    api = jasmine.createSpyObj<ClaimApiService>('ClaimApiService', [
      'listPolicies',
      'createClaim'
    ]);
    createdClaim = {
      id: 1,
      claim_number: 'CLM-TEST',
      customer_id: 1,
      policy_id: 1,
      policy_number: 'POL001',
      policy: {
        vehicle_registration: 'KA-01-AB-1234',
        vehicle_make: 'Demo',
        vehicle_model: 'Vehicle',
        vehicle_year: 2024,
        status: 'active',
        coverage_type: 'comprehensive',
        start_date: '2026-01-01',
        end_date: '2026-12-31',
        coverage_limit: 500000,
        deductible: 1000,
        zero_dep: false
      },
      status: 'draft',
      incident_at: null,
      description: 'A vehicle damage incident.',
      reported_repair_amount: 15000,
      created_at: '2026-11-19T00:00:00',
      updated_at: '2026-11-19T00:00:00'
    };
    api.createClaim.and.returnValue(of(createdClaim));

    await TestBed.configureTestingModule({
      imports: [ClaimCreateComponent],
      providers: [
        { provide: ClaimApiService, useValue: api },
        provideRouter([])
      ]
    }).compileComponents();
    router = TestBed.inject(Router);
    spyOn(router, 'navigate').and.resolveTo(true);
  });

  it('sends a date-only incident as local midnight', () => {
    const component = TestBed.createComponent(ClaimCreateComponent).componentInstance;
    component.policies = [demoPolicy];
    component.form.setValue({
      policyNumber: 'POL001',
      incidentAt: '2026-11-18',
      description: 'A vehicle damage incident.',
      reportedRepairAmount: '15000'
    });

    component.submit();

    expect(api.createClaim).toHaveBeenCalledWith({
      policy_number: 'POL001',
      incident_at: '2026-11-18T00:00:00',
      description: 'A vehicle damage incident.',
      reported_repair_amount: 15000
    });
  });

  it('sends null when the optional incident date is empty', () => {
    const component = TestBed.createComponent(ClaimCreateComponent).componentInstance;
    component.policies = [demoPolicy];
    component.form.setValue({
      policyNumber: 'POL001',
      incidentAt: '',
      description: 'A vehicle damage incident.',
      reportedRepairAmount: '15000'
    });

    component.submit();

    expect(api.createClaim).toHaveBeenCalledWith({
      policy_number: 'POL001',
      incident_at: null,
      description: 'A vehicle damage incident.',
      reported_repair_amount: 15000
    });
  });

  it('allows the estimate amount to be omitted when the document will be uploaded', () => {
    const component = TestBed.createComponent(ClaimCreateComponent).componentInstance;
    component.policies = [demoPolicy];
    component.form.setValue({
      policyNumber: 'POL001',
      incidentAt: '',
      description: 'A vehicle damage incident.',
      reportedRepairAmount: ''
    });

    component.submit();

    expect(api.createClaim).toHaveBeenCalledWith({
      policy_number: 'POL001',
      incident_at: null,
      description: 'A vehicle damage incident.',
      reported_repair_amount: null
    });
  });

  it('rejects a future incident date and exposes today as the calendar maximum', () => {
    const component = TestBed.createComponent(ClaimCreateComponent).componentInstance;
    const tomorrow = new Date();
    tomorrow.setDate(tomorrow.getDate() + 1);
    const futureDate = [
      tomorrow.getFullYear(),
      String(tomorrow.getMonth() + 1).padStart(2, '0'),
      String(tomorrow.getDate()).padStart(2, '0')
    ].join('-');

    component.policies = [demoPolicy];
    component.form.setValue({
      policyNumber: 'POL001',
      incidentAt: futureDate,
      description: 'A vehicle damage incident.',
      reportedRepairAmount: '15000'
    });

    expect(component.maxIncidentDate < futureDate).toBeTrue();
    expect(component.form.controls.incidentAt.hasError('futureDate')).toBeTrue();
    component.submit();
    expect(api.createClaim).not.toHaveBeenCalled();
  });

  it('sorts active policies first and warns on expired or open-claim policies', () => {
    const expiredPolicy: Policy = {
      ...demoPolicy,
      id: 1,
      policy_number: 'POL-EXP',
      status: 'expired',
      open_claim_count: 0
    };
    const activeWithOpenClaim: Policy = {
      ...demoPolicy,
      id: 2,
      policy_number: 'POL-ACT',
      status: 'active',
      open_claim_count: 2
    };
    api.listPolicies.and.returnValue(of([expiredPolicy, activeWithOpenClaim]));

    const fixture = TestBed.createComponent(ClaimCreateComponent);
    fixture.detectChanges();

    expect(fixture.componentInstance.policies.map((p) => p.policy_number)).toEqual([
      'POL-ACT',
      'POL-EXP'
    ]);
    expect(fixture.componentInstance.form.controls.policyNumber.value).toBe('POL-ACT');
    expect(fixture.nativeElement.textContent).toContain('2 open claims');
  });
});

const demoPolicy: Policy = {
  id: 1,
  policy_number: 'POL001',
  vehicle_registration: 'KA-01-AB-1234',
  vehicle_make: 'Demo',
  vehicle_model: 'Vehicle',
  vehicle_year: 2024,
  status: 'active',
  coverage_type: 'comprehensive',
  start_date: '2026-01-01',
  end_date: '2026-12-31',
  coverage_limit: 500000,
  deductible: 1000,
  zero_dep: false
};

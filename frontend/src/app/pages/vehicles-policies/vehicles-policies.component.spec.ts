import { ComponentFixture, TestBed } from '@angular/core/testing';
import { provideRouter, Router } from '@angular/router';
import { of } from 'rxjs';
import { ClaimApiService } from '../../core/claim-api.service';
import { Policy } from '../../core/models';
import { VehiclesPoliciesComponent } from './vehicles-policies.component';

describe('VehiclesPoliciesComponent', () => {
  let fixture: ComponentFixture<VehiclesPoliciesComponent>;
  let api: jasmine.SpyObj<ClaimApiService>;
  let router: Router;

  const policies: Policy[] = [
    {
      id: 1,
      policy_number: 'POL001',
      vehicle_registration: 'MH12AB1234',
      vehicle_make: 'Tata',
      vehicle_model: 'Nexon',
      vehicle_year: 2022,
      status: 'active',
      coverage_type: 'comprehensive',
      start_date: '2025-01-01',
      end_date: '2027-01-01',
      coverage_limit: 500000,
      deductible: 1000,
      zero_dep: true,
      open_claim_count: 1
    },
    {
      id: 2,
      policy_number: 'POL003',
      vehicle_registration: 'MH15EF9012',
      vehicle_make: 'Hyundai',
      vehicle_model: 'i20',
      vehicle_year: 2020,
      status: 'expired',
      coverage_type: 'third_party',
      start_date: '2023-01-01',
      end_date: '2024-01-01',
      coverage_limit: 200000,
      deductible: 2000,
      zero_dep: false,
      open_claim_count: 0
    }
  ];

  beforeEach(async () => {
    api = jasmine.createSpyObj<ClaimApiService>('ClaimApiService', [
      'listPolicies',
      'extractPolicy',
      'addPolicy'
    ]);
    api.listPolicies.and.returnValue(of(policies));

    await TestBed.configureTestingModule({
      imports: [VehiclesPoliciesComponent],
      providers: [
        { provide: ClaimApiService, useValue: api },
        provideRouter([])
      ]
    }).compileComponents();
    router = TestBed.inject(Router);
    spyOn(router, 'navigate').and.resolveTo(true);
    fixture = TestBed.createComponent(VehiclesPoliciesComponent);
    fixture.detectChanges();
  });

  it('lists all customer vehicles with status badges and open claim indicators', () => {
    const text = fixture.nativeElement.textContent;
    expect(text).toContain('2022 Tata Nexon');
    expect(text).toContain('MH12AB1234');
    expect(text).toContain('1 open claim');
    expect(text).toContain('2020 Hyundai i20');
    expect(text).toContain('expired');
  });

  it('submits an additional confirmed vehicle policy and reloads the list', () => {
    api.addPolicy.and.returnValue(
      of({
        id: 3,
        policy_number: 'BAL-002',
        vehicle_registration: 'MH14CD5678',
        vehicle_make: 'Maruti Suzuki',
        vehicle_model: 'Baleno',
        vehicle_year: 2021,
        status: 'active',
        coverage_type: 'comprehensive',
        start_date: '2025-06-01',
        end_date: '2027-06-01',
        coverage_limit: 350000,
        deductible: 1500,
        zero_dep: false,
        open_claim_count: 0
      })
    );
    const component = fixture.componentInstance;
    component.extractedPolicy = {
      policy_number: 'BAL-002',
      insurer_name: 'Demo Insurer',
      insured_name: 'Customer',
      vehicle_registration: 'MH14CD5678',
      vehicle_make: 'Maruti Suzuki',
      vehicle_model: 'Baleno',
      vehicle_variant: null,
      vehicle_year: 2021,
      fuel_type: 'Petrol',
      policy_issue_date: '2025-06-01',
      start_date: '2025-06-01',
      end_date: '2027-06-01',
      status: 'active',
      coverage_type: 'comprehensive',
      coverage_limit: 350000,
      deductible: 1500,
      zero_depreciation: false,
      insured_declared_value: null,
      ncb_percentage: null,
      add_ons: []
    };
    component.supportedVehicle = true;
    component.missingFields = [];
    component.form.patchValue({
      policyDocumentId: 9,
      policyNumber: 'BAL-002',
      vehicleRegistration: 'MH14CD5678',
      vehicleMake: 'Maruti Suzuki',
      vehicleModel: 'Baleno',
      vehicleYear: 2021,
      status: 'active',
      coverageType: 'comprehensive',
      startDate: '2025-06-01',
      endDate: '2027-06-01',
      coverageLimit: 350000,
      deductible: 1500,
      zeroDepreciation: false
    });

    component.submitPolicy();

    expect(api.addPolicy).toHaveBeenCalled();
    expect(component.successMessage).toContain('2021 Maruti Suzuki Baleno');
  });
});

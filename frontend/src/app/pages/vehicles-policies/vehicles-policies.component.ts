import { Component, OnInit, inject } from '@angular/core';
import { DatePipe, DecimalPipe } from '@angular/common';
import { FormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { MatButtonModule } from '@angular/material/button';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatInputModule } from '@angular/material/input';
import { MatProgressSpinnerModule } from '@angular/material/progress-spinner';
import { ClaimApiService } from '../../core/claim-api.service';
import { apiErrorMessage } from '../../core/api-error';
import { ExtractedPolicyFacts, Policy } from '../../core/models';
import { environment } from '../../../environments/environment';

@Component({
  selector: 'app-vehicles-policies',
  imports: [
    DatePipe,
    DecimalPipe,
    MatButtonModule,
    MatFormFieldModule,
    MatInputModule,
    MatProgressSpinnerModule,
    ReactiveFormsModule,
    RouterLink
  ],
  templateUrl: './vehicles-policies.component.html'
})
export class VehiclesPoliciesComponent implements OnInit {
  private readonly api = inject(ClaimApiService);
  private readonly formBuilder = inject(FormBuilder);
  private readonly route = inject(ActivatedRoute);
  private readonly router = inject(Router);

  readonly policyAdditionEnabled = environment.allowCustomerConfirmedPolicyDemo;
  policies: Policy[] = [];
  loadingPolicies = true;
  loadError = '';

  extractingPolicy = false;
  savingPolicy = false;
  draggingPolicy = false;
  selectedFileName = '';
  supportedVehicle = false;
  extractionMethod: 'text' | 'vision_ocr' | null = null;
  missingFields: string[] = [];
  warnings: string[] = [];
  extractedPolicy: ExtractedPolicyFacts | null = null;
  actionError = '';
  successMessage = '';

  readonly form = this.formBuilder.nonNullable.group({
    policyDocumentId: [0, Validators.min(1)],
    policyNumber: ['', Validators.required],
    insurerName: [''],
    vehicleRegistration: ['', Validators.required],
    vehicleMake: ['', Validators.required],
    vehicleModel: ['', Validators.required],
    vehicleVariant: [''],
    vehicleYear: [0, Validators.min(1900)],
    status: ['active', Validators.required],
    coverageType: ['comprehensive', Validators.required],
    startDate: ['', Validators.required],
    endDate: ['', Validators.required],
    coverageLimit: [0, Validators.min(1)],
    deductible: [0, Validators.min(0)],
    zeroDepreciation: [false]
  });

  get returnTo(): string | null {
    const value = this.route.snapshot.queryParamMap.get('returnTo');
    return value && value.startsWith('/') ? value : null;
  }

  get policyReady(): boolean {
    return Boolean(
      this.policyAdditionEnabled &&
      this.extractedPolicy &&
      this.supportedVehicle &&
      this.missingFields.length === 0 &&
      this.form.controls.policyDocumentId.value > 0 &&
      this.form.valid
    );
  }

  ngOnInit(): void {
    this.loadPolicies();
  }

  loadPolicies(): void {
    this.loadingPolicies = true;
    this.loadError = '';
    this.api.listPolicies().subscribe({
      next: (policies) => {
        this.policies = [...policies].sort((a, b) => {
          const activeDiff = Number(b.status === 'active') - Number(a.status === 'active');
          return activeDiff !== 0 ? activeDiff : a.id - b.id;
        });
        this.loadingPolicies = false;
      },
      error: (error: unknown) => {
        this.loadError = apiErrorMessage(error);
        this.loadingPolicies = false;
      }
    });
  }

  onFileSelected(event: Event): void {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0];
    if (!file) {
      return;
    }
    this.processPolicyFile(file);
    input.value = '';
  }

  onPolicyDrop(event: DragEvent): void {
    event.preventDefault();
    this.draggingPolicy = false;
    const file = event.dataTransfer?.files?.[0];
    if (!file || this.extractingPolicy || this.savingPolicy) {
      return;
    }
    this.processPolicyFile(file);
  }

  policyTermProgress(policy: Policy): number {
    const start = Date.parse(policy.start_date);
    const end = Date.parse(policy.end_date);
    if (!Number.isFinite(start) || !Number.isFinite(end) || end <= start) {
      return 100;
    }
    const pct = ((Date.now() - start) / (end - start)) * 100;
    return Math.round(Math.max(0, Math.min(100, pct)));
  }

  private processPolicyFile(file: File): void {
    if (!this.policyAdditionEnabled) {
      return;
    }
    this.actionError = '';
    this.successMessage = '';
    this.extractingPolicy = true;
    this.supportedVehicle = false;
    this.extractedPolicy = null;
    this.extractionMethod = null;
    this.selectedFileName = file.name;
    this.missingFields = [];
    this.warnings = [];
    this.form.controls.policyDocumentId.setValue(0);

    this.api.extractPolicy(file).subscribe({
      next: (response) => {
        this.extractingPolicy = false;
        this.extractionMethod = response.extraction_method;
        this.supportedVehicle = response.supported_vehicle;
        this.missingFields = response.missing_fields;
        this.warnings = response.warnings;
        this.extractedPolicy = response.extracted_policy;
        const facts = response.extracted_policy;
        this.form.patchValue({
          policyDocumentId: response.document_id,
          policyNumber: facts.policy_number ?? '',
          insurerName: facts.insurer_name ?? '',
          vehicleRegistration: facts.vehicle_registration ?? '',
          vehicleMake: facts.vehicle_make ?? '',
          vehicleModel: facts.vehicle_model ?? '',
          vehicleVariant: facts.vehicle_variant ?? '',
          vehicleYear: facts.vehicle_year ?? 0,
          status: facts.status ?? 'active',
          coverageType: facts.coverage_type ?? 'comprehensive',
          startDate: facts.start_date ?? '',
          endDate: facts.end_date ?? '',
          coverageLimit: facts.coverage_limit ?? 0,
          deductible: facts.deductible ?? 0,
          zeroDepreciation: facts.zero_depreciation ?? false
        });
      },
      error: (error: unknown) => {
        this.extractingPolicy = false;
        this.actionError = apiErrorMessage(error);
      }
    });
  }

  submitPolicy(): void {
    this.actionError = '';
    this.successMessage = '';
    this.form.markAllAsTouched();
    if (!this.policyReady || this.savingPolicy) {
      return;
    }

    this.savingPolicy = true;
    const raw = this.form.getRawValue();
    const confirmedPolicy = {
      policy_number: raw.policyNumber,
      insurer_name: raw.insurerName || null,
      insured_name: this.extractedPolicy?.insured_name ?? null,
      vehicle_registration: raw.vehicleRegistration,
      vehicle_make: raw.vehicleMake,
      vehicle_model: raw.vehicleModel,
      vehicle_variant: raw.vehicleVariant || null,
      vehicle_year: raw.vehicleYear,
      fuel_type: this.extractedPolicy?.fuel_type ?? null,
      status: raw.status,
      coverage_type: raw.coverageType,
      start_date: raw.startDate,
      end_date: raw.endDate,
      coverage_limit: raw.coverageLimit,
      deductible: raw.deductible,
      zero_depreciation: raw.zeroDepreciation,
      insured_declared_value: this.extractedPolicy?.insured_declared_value ?? null,
      ncb_percentage: this.extractedPolicy?.ncb_percentage ?? null,
      add_ons: this.extractedPolicy?.add_ons ?? []
    };

    this.api.addPolicy(raw.policyDocumentId, confirmedPolicy).subscribe({
      next: (created) => {
        this.savingPolicy = false;
        this.extractedPolicy = null;
        this.selectedFileName = '';
        this.form.reset({
          policyDocumentId: 0,
          policyNumber: '',
          insurerName: '',
          vehicleRegistration: '',
          vehicleMake: '',
          vehicleModel: '',
          vehicleVariant: '',
          vehicleYear: 0,
          status: 'active',
          coverageType: 'comprehensive',
          startDate: '',
          endDate: '',
          coverageLimit: 0,
          deductible: 0,
          zeroDepreciation: false
        });
        if (this.returnTo === '/claims/new') {
          void this.router.navigate(['/claims/new'], {
            queryParams: { policy: created.policy_number }
          });
          return;
        }
        this.successMessage =
          `Added ${created.vehicle_year} ${created.vehicle_make} ${created.vehicle_model} ` +
          `(${created.vehicle_registration}) under policy ${created.policy_number}.`;
        this.loadPolicies();
      },
      error: (error: unknown) => {
        this.savingPolicy = false;
        this.actionError = apiErrorMessage(error);
      }
    });
  }
}

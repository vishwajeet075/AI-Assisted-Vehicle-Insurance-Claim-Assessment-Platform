import { Component, inject } from '@angular/core';
import { FormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { MatButtonModule } from '@angular/material/button';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatInputModule } from '@angular/material/input';
import { AuthService } from '../../core/auth.service';
import { apiErrorMessage } from '../../core/api-error';
import { ExtractedPolicyFacts } from '../../core/models';
import { environment } from '../../../environments/environment';

@Component({
  selector: 'app-auth-page',
  imports: [
    MatButtonModule,
    MatFormFieldModule,
    MatInputModule,
    ReactiveFormsModule,
    RouterLink
  ],
  templateUrl: './auth-page.component.html',
  styleUrl: './auth-page.component.scss'
})
export class AuthPageComponent {
  private readonly formBuilder = inject(FormBuilder);
  private readonly auth = inject(AuthService);
  private readonly router = inject(Router);
  private readonly route = inject(ActivatedRoute);

  readonly isRegister = this.route.snapshot.data['mode'] === 'register';
  readonly registrationEnabled = environment.allowCustomerConfirmedPolicyDemo;
  readonly form = this.formBuilder.nonNullable.group({
    email: ['', [Validators.required, Validators.email, Validators.maxLength(254)]],
    password: ['', [Validators.required, Validators.minLength(12), Validators.maxLength(128)]],
    policyDocumentId: [0],
    policyNumber: [''],
    insurerName: [''],
    vehicleRegistration: [''],
    vehicleMake: [''],
    vehicleModel: [''],
    vehicleVariant: [''],
    vehicleYear: [0],
    status: ['active'],
    coverageType: ['comprehensive'],
    startDate: [''],
    endDate: [''],
    coverageLimit: [0],
    deductible: [0],
    zeroDepreciation: [false]
  });
  supportedVehicle = false;
  extractionMethod: 'text' | 'vision_ocr' | null = null;
  extractingPolicy = false;
  draggingPolicyFile = false;
  selectedPolicyFileName = '';
  missingPolicyFields: string[] = [];
  policyWarnings: string[] = [];
  extractedPolicy: ExtractedPolicyFacts | null = null;
  busy = false;
  showPassword = false;
  errorMessage = '';

  get policyReady(): boolean {
    return Boolean(
      this.registrationEnabled &&
      this.extractedPolicy &&
      this.supportedVehicle &&
      this.missingPolicyFields.length === 0 &&
      this.form.controls.policyDocumentId.value > 0
    );
  }

  get title(): string {
    if (this.isRegister && !this.registrationEnabled) {
      return 'Registration is paused';
    }
    return this.isRegister ? 'Create your account' : 'Welcome back';
  }

  get submitLabel(): string {
    if (this.isRegister && !this.registrationEnabled) {
      return 'Registration paused';
    }
    return this.isRegister ? 'Create account' : 'Sign in';
  }

  onPolicyFileSelected(event: Event): void {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0];
    if (!file) {
      return;
    }
    this.processPolicyFile(file);
  }

  onPolicyDrop(event: DragEvent): void {
    event.preventDefault();
    this.draggingPolicyFile = false;
    const file = event.dataTransfer?.files[0];
    if (file) {
      this.processPolicyFile(file);
    }
  }

  formatCurrency(amount: number | null): string {
    if (amount === null) {
      return 'Not provided';
    }
    return new Intl.NumberFormat('en-IN', {
      style: 'currency',
      currency: 'INR',
      maximumFractionDigits: 0
    }).format(amount);
  }

  private processPolicyFile(file: File): void {
    if (!this.registrationEnabled) {
      return;
    }
    this.errorMessage = '';
    this.extractingPolicy = true;
    this.supportedVehicle = false;
    this.extractedPolicy = null;
    this.extractionMethod = null;
    this.selectedPolicyFileName = file.name;
    this.missingPolicyFields = [];
    this.policyWarnings = [];
    this.form.controls.policyDocumentId.setValue(0);
    this.auth.extractPolicy(file).subscribe({
      next: (response) => {
        this.extractingPolicy = false;
        this.extractionMethod = response.extraction_method;
        this.supportedVehicle = response.supported_vehicle;
        this.missingPolicyFields = response.missing_fields;
        this.policyWarnings = response.warnings;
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
        this.errorMessage = apiErrorMessage(error);
      }
    });
  }

  submit(): void {
    this.errorMessage = '';
    this.form.markAllAsTouched();
    if (
      this.form.invalid ||
      this.busy ||
      (this.isRegister && !this.registrationEnabled) ||
      (this.isRegister && (this.extractingPolicy || !this.policyReady))
    ) {
      return;
    }

    this.busy = true;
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
    const request = this.isRegister
      ? this.auth.register(
          raw.email.trim(),
          raw.password,
          raw.policyDocumentId,
          confirmedPolicy
        )
      : this.auth.login(raw.email.trim(), raw.password);

    request.subscribe({
      next: (profile) => {
        this.busy = false;
        void this.router.navigateByUrl(
          profile.role === 'customer'
            ? '/claims'
            : profile.role === 'admin'
              ? '/analytics'
              : '/review-queue'
        );
      },
      error: (error: unknown) => {
        this.busy = false;
        this.errorMessage = apiErrorMessage(error);
      }
    });
  }
}

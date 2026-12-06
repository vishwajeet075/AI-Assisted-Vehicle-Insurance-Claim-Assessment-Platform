import { Component, OnInit, inject } from '@angular/core';
import { DatePipe, DecimalPipe } from '@angular/common';
import {
  AbstractControl,
  FormBuilder,
  ReactiveFormsModule,
  ValidationErrors,
  Validators
} from '@angular/forms';
import { Router, RouterLink } from '@angular/router';
import { MatButtonModule } from '@angular/material/button';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatInputModule } from '@angular/material/input';
import { MatSelectModule } from '@angular/material/select';
import { MatProgressSpinnerModule } from '@angular/material/progress-spinner';
import { ClaimApiService } from '../../core/claim-api.service';
import { apiErrorMessage } from '../../core/api-error';
import { Policy } from '../../core/models';

function localDateString(date: Date): string {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, '0');
  const day = String(date.getDate()).padStart(2, '0');
  return `${year}-${month}-${day}`;
}

function notAfterToday(control: AbstractControl<string>): ValidationErrors | null {
  if (!control.value) {
    return null;
  }
  return control.value > localDateString(new Date()) ? { futureDate: true } : null;
}

@Component({
  selector: 'app-claim-create',
  imports: [
    DatePipe,
    DecimalPipe,
    MatButtonModule,
    MatFormFieldModule,
    MatInputModule,
    MatProgressSpinnerModule,
    MatSelectModule,
    ReactiveFormsModule,
    RouterLink
  ],
  templateUrl: './claim-create.component.html',
  styleUrl: './claim-create.component.scss'
})
export class ClaimCreateComponent implements OnInit {
  private readonly formBuilder = inject(FormBuilder);
  private readonly api = inject(ClaimApiService);
  private readonly router = inject(Router);

  readonly maxIncidentDate = localDateString(new Date());
  readonly form = this.formBuilder.nonNullable.group({
    policyNumber: ['', Validators.required],
    incidentAt: ['', notAfterToday],
    description: ['', [Validators.required, Validators.minLength(10), Validators.maxLength(5000)]],
    reportedRepairAmount: ['', Validators.min(0.01)]
  });

  policies: Policy[] = [];
  loadingPolicies = true;
  submitting = false;
  errorMessage = '';
  policyError = '';

  get selectedPolicy(): Policy | undefined {
    return this.policies.find(
      (policy) => policy.policy_number === this.form.controls.policyNumber.value
    );
  }

  ngOnInit(): void {
    this.api.listPolicies().subscribe({
      next: (policies) => {
        this.policies = policies;
        const preferred = policies.find((policy) => policy.status === 'active') ?? policies[0];
        if (preferred) {
          this.form.controls.policyNumber.setValue(preferred.policy_number);
        }
        this.loadingPolicies = false;
      },
      error: (error: unknown) => {
        this.policyError = apiErrorMessage(error);
        this.loadingPolicies = false;
      }
    });
  }

  submit(): void {
    this.errorMessage = '';
    this.form.markAllAsTouched();
    if (this.form.invalid || this.submitting || !this.policies.length) {
      return;
    }

    this.submitting = true;
    const value = this.form.getRawValue();
    const incidentAt = value.incidentAt ? `${value.incidentAt}T00:00:00` : null;

    this.api
      .createClaim({
        policy_number: value.policyNumber,
        incident_at: incidentAt,
        description: value.description.trim(),
        reported_repair_amount: value.reportedRepairAmount
          ? Number(value.reportedRepairAmount)
          : null
      })
      .subscribe({
        next: (claim) => {
          this.submitting = false;
          void this.router.navigate(['/claims', claim.id]);
        },
        error: (error: unknown) => {
          this.errorMessage = apiErrorMessage(error);
          this.submitting = false;
        }
      });
  }
}

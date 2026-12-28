import { Component, OnInit, inject } from '@angular/core';
import { DatePipe, DecimalPipe } from '@angular/common';
import {
  AbstractControl,
  FormBuilder,
  ReactiveFormsModule,
  ValidationErrors,
  Validators
} from '@angular/forms';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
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
  private readonly route = inject(ActivatedRoute);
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

  readonly scenarioTemplates: Array<{ label: string; text: string }> = [
    {
      label: 'Front bumper & headlight impact',
      text: 'Front-end collision at an urban intersection causing damage to the front bumper, grille, hood, and headlight assembly.'
    },
    {
      label: 'Rear-end collision',
      text: 'Rear-end collision at a traffic signal damaging the rear bumper, tailgate/trunk lid, rear windshield, and taillight assembly.'
    },
    {
      label: 'Side fender & mirror scrape',
      text: 'Side-swipe impact along a narrow road scratching and denting the front fender, side door, and damaging the side mirror.'
    },
    {
      label: 'Monsoon / waterlogged road',
      text: 'Heavy rainfall flooded road crossing caused water ingress around the front lower bumper, grille, and radiator assembly.'
    }
  ];

  selectVehicle(policyNumber: string): void {
    this.form.controls.policyNumber.setValue(policyNumber);
  }

  applyScenario(text: string): void {
    this.form.controls.description.setValue(text);
    this.form.controls.description.markAsDirty();
  }

  get selectedPolicy(): Policy | undefined {
    return this.policies.find(
      (policy) => policy.policy_number === this.form.controls.policyNumber.value
    );
  }

  ngOnInit(): void {
    const requestedPolicy = this.route.snapshot.queryParamMap.get('policy')?.trim().toUpperCase();
    this.api.listPolicies().subscribe({
      next: (policies) => {
        this.policies = [...policies].sort((a, b) => {
          const activeDiff = Number(b.status === 'active') - Number(a.status === 'active');
          return activeDiff !== 0 ? activeDiff : a.id - b.id;
        });
        const requested = requestedPolicy
          ? this.policies.find((policy) => policy.policy_number === requestedPolicy)
          : undefined;
        const preferred =
          requested ?? this.policies.find((policy) => policy.status === 'active') ?? this.policies[0];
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

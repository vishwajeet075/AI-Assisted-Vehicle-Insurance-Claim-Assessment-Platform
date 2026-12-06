import { ComponentFixture, TestBed } from '@angular/core/testing';
import { signal } from '@angular/core';
import { ActivatedRoute, provideRouter } from '@angular/router';
import { AuthService } from '../../core/auth.service';
import { ClaimAssessment, Claim, UserProfile } from '../../core/models';
import { ClaimApiService } from '../../core/claim-api.service';
import { ClaimDetailComponent } from './claim-detail.component';

describe('ClaimDetailComponent evidence requests', () => {
  let fixture: ComponentFixture<ClaimDetailComponent>;
  const currentUser = signal<UserProfile>({
    id: 1,
    email: 'customer@example.com',
    role: 'customer',
    created_at: '2026-01-01T00:00:00'
  });

  const claim: Claim = {
    id: 17,
    claim_number: 'CLM-000017',
    customer_id: 1,
    policy_id: 1,
    policy_number: 'POL-000001',
    policy: {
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
      zero_dep: true
    },
    status: 'action_required',
    incident_at: null,
    description: 'Rear collision',
    reported_repair_amount: null,
    created_at: '2026-01-01T00:00:00',
    updated_at: '2026-01-01T00:00:00'
  };

  const assessment: ClaimAssessment = {
    run_id: 'run-1',
    claim_id: claim.id,
    status: 'needs_input',
    route: 'manual_review',
    fraud_score: 82,
    recommended_payout: null,
    route_reasons: ['Internal fraud referral reason'],
    error_code: null,
    assessment_summary: null,
    estimate_extraction: null,
    market_estimate: null,
    settlement: null,
    timeline_events: [
      {
        id: 1,
        event_type: 'claim_submitted',
        title: 'Claim received',
        message: 'Your claim and supporting evidence have been received.',
        created_at: '2026-01-01T00:00:00'
      },
      {
        id: 2,
        event_type: 'evidence_requested',
        title: 'More information needed',
        message: 'Please review the request above and upload the requested evidence.',
        created_at: '2026-01-02T00:00:00'
      }
    ],
    evidence_request_message: 'Please upload the repair invoice.',
    review_history: [
      {
        id: 42,
        sequence: 1,
        reviewer_role: 'claims_officer',
        decision: 'request_more_evidence',
        comment: 'Internal reviewer note: customer should upload the repair invoice.',
        created_at: '2026-01-01T00:00:00'
      }
    ],
    evidence_request_open: true,
    can_resubmit: false,
    created_at: '2026-01-01T00:00:00',
    updated_at: '2026-01-01T00:00:00'
  };

  beforeEach(async () => {
    currentUser.set({
      id: 1,
      email: 'customer@example.com',
      role: 'customer',
      created_at: '2026-01-01T00:00:00'
    });
    await TestBed.configureTestingModule({
      imports: [ClaimDetailComponent],
      providers: [
        { provide: ActivatedRoute, useValue: { snapshot: { paramMap: { get: () => null } } } },
        { provide: AuthService, useValue: { currentUser: currentUser.asReadonly() } },
        { provide: ClaimApiService, useValue: {} },
        provideRouter([])
      ]
    }).compileComponents();
    fixture = TestBed.createComponent(ClaimDetailComponent);
    fixture.detectChanges();
    fixture.componentInstance.claim = { ...claim };
    fixture.componentInstance.assessment = { ...assessment };
    fixture.componentInstance.loading = false;
    fixture.detectChanges();
  });

  it('shows the request reason and permits evidence upload while awaiting new evidence', () => {
    expect(fixture.componentInstance.canUploadEvidence).toBeTrue();
    expect(fixture.componentInstance.canResubmit).toBeFalse();
    expect(fixture.nativeElement.textContent).toContain('Please upload the repair invoice.');
    expect(
      fixture.nativeElement.querySelector('input[aria-label="Choose vehicle photos"]')
    ).not.toBeNull();
  });

  it('shows a clear customer journey without exposing staff notes or risk signals', () => {
    expect(fixture.nativeElement.textContent).toContain('YOUR CLAIM JOURNEY');
    expect(fixture.nativeElement.textContent).toContain('We need something from you');
    expect(fixture.nativeElement.textContent).toContain('Claim received');
    expect(fixture.nativeElement.textContent).not.toContain('Internal reviewer note');
    expect(fixture.nativeElement.textContent).not.toContain('Internal fraud referral reason');
    expect(fixture.nativeElement.textContent).not.toContain('82/100');
  });

  it('enables resubmission only when the assessment confirms new evidence is present', () => {
    fixture.componentInstance.assessment = { ...assessment, can_resubmit: true };
    fixture.detectChanges();

    expect(fixture.componentInstance.canResubmit).toBeTrue();
    expect(fixture.nativeElement.textContent).toContain('Submit additional evidence');
  });

  it('does not expose evidence uploads to staff or when no request is open', () => {
    fixture.componentInstance.assessment = { ...assessment, evidence_request_open: false };
    fixture.detectChanges();
    expect(fixture.componentInstance.canUploadEvidence).toBeFalse();

    fixture.componentInstance.assessment = { ...assessment };
    currentUser.set({
      id: 2,
      email: 'officer@example.com',
      role: 'claims_officer',
      created_at: '2026-01-01T00:00:00'
    });
    fixture.detectChanges();

    expect(fixture.componentInstance.canUploadEvidence).toBeFalse();
    expect(fixture.nativeElement.querySelector('input[aria-label="Choose vehicle photos"]')).toBeNull();
  });

  it('offers failed-assessment recovery only to claims officers and admins', () => {
    fixture.componentInstance.claim = { ...claim, status: 'under_review' };
    fixture.componentInstance.assessment = {
      ...assessment,
      status: 'failed',
      route: null
    };
    currentUser.set({
      id: 2,
      email: 'officer@example.com',
      role: 'claims_officer',
      created_at: '2026-01-01T00:00:00'
    });
    fixture.detectChanges();

    expect(fixture.componentInstance.canRetryAssessment).toBeTrue();
    expect(fixture.nativeElement.textContent).toContain('Retry assessment');

    currentUser.set({
      id: 1,
      email: 'customer@example.com',
      role: 'customer',
      created_at: '2026-01-01T00:00:00'
    });
    fixture.detectChanges();

    expect(fixture.componentInstance.canRetryAssessment).toBeFalse();
    expect(fixture.nativeElement.textContent).not.toContain('Retry assessment');
  });

  it('requires confirmed policy eligibility and estimate inputs before enabling approval', () => {
    fixture.componentInstance.assessment = {
      ...assessment,
      status: 'review_required',
      assessment_summary: {
        ai_recommendation: 'claims_officer_review',
        current_route: 'manual_review',
        claim_intake: { status: 'succeeded' },
        policy: { status: 'succeeded', eligible: false },
        damage: { status: 'succeeded' },
        claim_history: { status: 'succeeded' },
        estimate: { status: 'succeeded', reported_amount: 18000 },
        fraud: { status: 'succeeded', score_note: 'Educational risk indicator.' },
        warnings: [],
        errors: []
      }
    };

    expect(fixture.componentInstance.canApproveClaim).toBeFalse();

    const summary = fixture.componentInstance.assessment?.assessment_summary;
    if (summary === null || summary === undefined) {
      throw new Error('The review assessment summary was not set.');
    }
    summary.policy.eligible = true;
    expect(fixture.componentInstance.canApproveClaim).toBeTrue();
  });
});

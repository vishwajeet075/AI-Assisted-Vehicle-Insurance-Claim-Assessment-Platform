import { ComponentFixture, TestBed } from '@angular/core/testing';
import { signal } from '@angular/core';
import { ActivatedRoute, provideRouter } from '@angular/router';
import { of } from 'rxjs';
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

  it('shows when the policy explanation uses deterministic fallback facts', () => {
    currentUser.set({
      id: 2,
      email: 'officer@example.com',
      role: 'claims_officer',
      created_at: '2026-01-01T00:00:00'
    });
    fixture.componentInstance.assessment = {
      ...assessment,
      assessment_summary: {
        ai_recommendation: 'claims_officer_review',
        current_route: 'manual_review',
        claim_intake: { status: 'succeeded' },
        policy: {
          status: 'succeeded',
          eligible: true,
          summary_status: 'fallback',
          summary_warning: 'AI policy explanation unavailable; this summary uses stored policy facts.'
        },
        damage: { status: 'succeeded' },
        claim_history: { status: 'succeeded' },
        estimate: { status: 'succeeded' },
        fraud: {
          status: 'succeeded',
          anomaly_indicators: [],
          score_note: 'Educational risk indicator.'
        },
        warnings: [],
        errors: []
      }
    };
    fixture.detectChanges();

    expect(fixture.nativeElement.textContent).toContain(
      'AI policy explanation unavailable; this summary uses stored policy facts.'
    );
  });

  it('renders officer decision brief metrics, alerts, and quick reason templates', () => {
    currentUser.set({
      id: 2,
      email: 'officer@example.com',
      role: 'claims_officer',
      created_at: '2026-01-01T00:00:00'
    });
    fixture.componentInstance.claim = { ...claim, status: 'under_review' };
    fixture.componentInstance.assessment = {
      ...assessment,
      status: 'review_required',
      route: 'manual_review',
      assessment_summary: {
        ai_recommendation: 'claims_officer_review',
        current_route: 'manual_review',
        claim_intake: { status: 'succeeded' },
        policy: {
          status: 'succeeded',
          eligible: true,
          coverage_type: 'comprehensive',
          coverage_limit: 500000,
          deductible: 1000
        },
        damage: { status: 'succeeded', damaged_parts: ['BUMPER'], severity: 'moderate', confidence: 0.9 },
        claim_history: {
          status: 'succeeded',
          prior_claim_count: 1,
          prior_fraud_confirmed_count: 1,
          reused_evidence_matches: [{ claim_id: 9, claim_number: 'CLM-000009', kind: 'image' }]
        },
        estimate: {
          status: 'succeeded',
          reported_amount: 25000,
          evidence_coverage: 0.8,
          timeline_conflicts: [
            {
              code: 'estimate_predates_incident',
              message: 'Garage estimate date precedes the reported incident date.'
            }
          ]
        },
        fraud: {
          status: 'succeeded',
          score: 75,
          category: 'high',
          components: {
            claim_frequency: 25,
            anomaly_indicators: 68,
            policy_eligibility_issue: 0,
            estimate_vehicle_mismatch: 0
          },
          evidence_risk_signals: ['duplicate_evidence_across_claims'],
          score_note: 'Risk indicator.'
        },
        warnings: [],
        errors: []
      }
    };
    fixture.detectChanges();

    const text = fixture.nativeElement.textContent;
    expect(text).toContain('Officer decision brief');
    expect(text).toContain('Review checklist');
    expect(text).toContain('#9 · CLM-000009');
    expect(text).toContain('(image)');
    expect(text).toContain('Garage estimate date precedes the reported incident date.');
    expect(text).toContain('80% catalog coverage');
    expect(text).toContain('Show 2 inactive checks (0/100)');

    fixture.componentInstance.applyReasonTemplate('Verified and approved.');
    expect(fixture.componentInstance.reviewReason).toBe('Verified and approved.');
  });

  it('sends adjusted approved amount override and displays parts depreciation breakdown', async () => {
    currentUser.set({
      id: 2,
      email: 'officer@example.com',
      role: 'claims_officer',
      created_at: '2026-01-01T00:00:00'
    });
    const claimApi = TestBed.inject(ClaimApiService) as unknown as {
      reviewClaimAssessment: jasmine.Spy;
    };
    const reviewSpy = jasmine.createSpy('reviewClaimAssessment').and.returnValue(
      of({
        ...assessment,
        status: 'completed',
        route: 'reviewer_approved',
        recommended_payout: 21000,
        settlement: {
          status: 'succeeded',
          currency: 'INR',
          reported_amount: 30000,
          approved_amount: 22000,
          coverage_limit: 500000,
          deductible: 1000,
          recommended_payout: 21000,
          rule_version: 'settlement-v2',
          parts_depreciation: 4000,
          zero_depreciation_applied: false,
          settlement_notes: 'Approved repair basis manually adjusted by claims officer.'
        }
      })
    );
    claimApi.reviewClaimAssessment = reviewSpy;

    fixture.componentInstance.claimId = claim.id;
    fixture.componentInstance.claim = { ...claim, status: 'under_review' };
    fixture.componentInstance.assessment = {
      ...assessment,
      status: 'review_required',
      route: 'manual_review',
      assessment_summary: {
        ai_recommendation: 'claims_officer_review',
        current_route: 'manual_review',
        claim_intake: { status: 'succeeded' },
        policy: { status: 'succeeded', eligible: true, coverage_limit: 500000, deductible: 1000 },
        damage: {
          status: 'succeeded',
          damaged_parts: ['BUMPER'],
          severity: 'moderate',
          confidence: 0.9,
          impact_zones: ['front'],
          observed_vehicle_class: 'hatchback',
          image_quality: 'low_light_or_blurry'
        },
        claim_history: { status: 'succeeded', prior_claim_count: 0 },
        estimate: {
          status: 'succeeded',
          reported_amount: 30000,
          vehicle_class_conflict: {
            observed_vehicle_class: 'hatchback',
            expected_vehicle_class: 'compact_suv'
          }
        },
        fraud: { status: 'succeeded', score: 10, category: 'low', score_note: 'Risk note.' },
        warnings: [],
        errors: []
      }
    };
    fixture.componentInstance.reviewReason = 'Approved partial settlement.';
    fixture.componentInstance.approvedAmountOverrideInput = '22000';
    fixture.detectChanges();

    const preText = fixture.nativeElement.textContent;
    expect(preText).toContain('Vehicle class mismatch');
    expect(preText).toContain('Impact zones: front');
    expect(preText).toContain('Photo quality: low light or blurry');

    await fixture.componentInstance.submitClaimsOfficerDecision('approve');
    fixture.detectChanges();

    expect(reviewSpy).toHaveBeenCalledWith(17, 'approve', 'Approved partial settlement.', 22000);
    const postText = fixture.nativeElement.textContent;
    expect(postText).toContain('Parts depreciation');
    expect(postText).toContain('−₹4,000');
    expect(postText).toContain('Approved repair basis manually adjusted by claims officer.');
  });
});

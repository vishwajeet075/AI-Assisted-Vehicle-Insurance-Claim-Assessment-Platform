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

  it('displays Phase 3 alerts and Phase 4 AI investigator brief to claims officers', () => {
    currentUser.set({
      id: 9,
      email: 'officer@example.com',
      role: 'claims_officer',
      created_at: '2026-01-01T00:00:00'
    });
    fixture.componentInstance.claimId = claim.id;
    fixture.componentInstance.claim = { ...claim, status: 'under_review' };
    fixture.componentInstance.assessment = {
      ...assessment,
      status: 'review_required',
      route: 'manual_review',
      assessment_summary: {
        ai_recommendation: 'consider_fraud_referral',
        current_route: 'manual_review',
        claim_intake: { status: 'succeeded' },
        policy: {
          status: 'succeeded',
          eligible: true,
          coverage_limit: 500000,
          deductible: 1000,
          insured_declared_value: 600000,
          add_ons: ['Zero Depreciation'],
          insurer_clearance_flags: ['registration_mismatch'],
          insurer_reference_id: 'INS-REF-77'
        },
        damage: {
          status: 'succeeded',
          damaged_parts: ['BUMPER'],
          severity: 'severe',
          photo_authenticity: 'suspected_synthetic_or_ai',
          authenticity_cues: ['garbled background shop signs']
        },
        claim_history: {
          status: 'succeeded',
          prior_claim_count: 1,
          perceptually_similar_evidence: [
            { claim_id: 9, claim_number: 'CLM-SIM-09', hamming_distance: 2 }
          ],
          cross_account_vehicle_claims: [
            { claim_id: 10, claim_number: 'CLM-CRS-10', status: 'approved' }
          ],
          prior_claimed_parts: [
            { part_key: 'BUMPER', claim_id: 9, claim_number: 'CLM-SIM-09', days_ago: 20 }
          ],
          evidence_forensics: {
            status: 'succeeded',
            images: [
              {
                evidence_id: 1,
                camera_make: 'Samsung',
                camera_model: 'Galaxy S24',
                software: 'Adobe Photoshop 25.0',
                captured_date: '2026-12-01',
                has_exif: true,
                has_gps: true,
                flags: ['photo_editing_software_detected', 'photo_captured_before_incident']
              }
            ],
            documents: [
              {
                evidence_id: 2,
                document_type: 'garage_estimate',
                creator: 'Canva',
                creation_date: '2026-12-01',
                page_count: 1,
                flags: ['pdf_editing_tool_detected']
              }
            ],
            forensics_flags: ['photo_editing_software_detected', 'pdf_editing_tool_detected'],
            tamper_signals: ['photo_editing_software_detected', 'pdf_editing_tool_detected'],
            warnings: ['Photo #1 metadata references image editing software (Adobe Photoshop 25.0).']
          }
        },
        estimate: {
          status: 'succeeded',
          reported_amount: 480000,
          variance_score: 0,
          midpoint_deviation_pct: -4.2,
          constructive_total_loss_risk: true,
          policy_exclusion_warnings: ['Garage estimate includes consumables.'],
          cited_policy_clauses: [
            {
              clause_id: 'IMT-28',
              title: 'Constructive Total Loss (CTL) Valuation >= 75% IDV',
              category: 'total_loss',
              excerpt: 'A vehicle is treated as a Constructive Total Loss where repair exceeds 75% of IDV.',
              relevance_score: 0.96,
              matched_terms: ['ctl', 'idv'],
              applicability_note: 'Triggered when repair quote reaches or exceeds 75% of policy IDV.'
            }
          ],
          tax_validation: { status: 'excessive', note: 'GST ratio exceeds 28%.' },
          garage_verification: {
            status: 'empaneled_network',
            garage_name: 'Sahyadri Authorized Hyundai Bodyshop',
            partner_id: 'GAR-HYN-NSK-01'
          },
          evidence_reconciliation: {
            visual_appearance: 'natural',
            metadata_provenance: 'ai_provenance_flagged',
            duplicate_image_match: 'perceptual_match',
            vehicle_identity_status: 'matched',
            overall_authenticity: 'blocked_synthetic_or_duplicate',
            reconciled_summary:
              'Visual pixels look photorealistic, but metadata provenance overrides appearance.'
          }
        },
        fraud: {
          status: 'succeeded',
          score: 85,
          base_score: 25,
          risk_floor: 85,
          category: 'high',
          score_note: 'Risk note.',
          risk_floor_triggers: ['similar_image_across_claims', 'ai_or_synthetic_image_detected'],
          approval_eligibility: {
            status: 'blocked',
            blocking_reasons: ['AI-generated or synthetic media provenance requires fraud clearance.']
          }
        },
        investigation: {
          status: 'succeeded',
          triggered_by: ['elevated_risk_score', 'constructive_total_loss_risk'],
          executive_brief: 'High-severity CTL estimate with visually similar crash photo.',
          key_findings: ['Photo distance 2 matches CLM-SIM-09.'],
          recommended_actions: ['Compare damage photos against #9 before settlement.'],
          tool_trace: [
            {
              step: 1,
              tool: 'inspect_evidence_integrity',
              observation: 'Evidence check: dup_hash=0, dhash=1'
            }
          ]
        },
        warnings: [],
        errors: []
      }
    };
    fixture.detectChanges();

    const text = fixture.nativeElement.textContent;
    expect(text).toContain('AI Investigator Brief');
    expect(text).toContain('High-severity CTL estimate with visually similar crash photo.');
    expect(text).toContain('View investigator tool trace (1)');
    expect(text).toContain('Constructive Total Loss alert:');
    expect(text).toContain('Visually similar crash photo:');
    expect(text).toContain('Cross-account same-vehicle filing:');
    expect(text).toContain('Repeat-part history on vehicle:');
    expect(text).toContain('Coverage exclusion check:');
    expect(text).toContain('Insurer clearance conflict:');
    expect(text).toContain('GST ratio exceeds 28%.');
    expect(text).toContain('Grounded Policy & IMT Clauses (RAG)');
    expect(text).toContain('IMT-28');
    expect(text).toContain('EXIF / PDF metadata alert:');
    expect(text).toContain('Adobe Photoshop 25.0');
    expect(text).toContain('suspected synthetic or ai');
    expect(text).toContain('garbled background shop signs');
    expect(text).toContain('GAR-HYN-NSK-01');
    expect(text).toContain('Reconciled evidence status: blocked synthetic or duplicate');
    expect(text).toContain('Approval blocked pending resolution / fraud clearance:');
    expect(text).toContain('Score floor triggers:');
    expect(text).toContain('Decision gates:');
    expect(text).toContain('Payment authorization: Pending officer review');
    expect(text).toContain('-4.2% vs catalog midpoint');
    expect(text).toContain('Base weighted score: 25/100 · Policy risk floor: 85/100');
  });

  it('runs interactive case copilot and applies suggested override for officers', async () => {
    currentUser.set({
      id: 9,
      email: 'officer@example.com',
      role: 'claims_officer',
      created_at: '2026-01-01T00:00:00'
    });
    const claimApi = TestBed.inject(ClaimApiService) as unknown as {
      askCaseCopilot?: jasmine.Spy;
    };
    claimApi.askCaseCopilot = jasmine.createSpy('askCaseCopilot').and.returnValue(
      of({
        claim_id: claim.id,
        mode: 'react',
        answer: 'Excluding unconfirmed parts leaves INR 24,000 safe repair basis.',
        cited_clauses: ['IMT-23'],
        suggested_override_amount: 24000,
        tool_trace: [
          { step: 1, tool: 'simulate_settlement_override', observation: 'Simulated INR 23000 payout' }
        ]
      })
    );
    fixture.componentInstance.claimId = claim.id;
    fixture.componentInstance.claim = { ...claim, status: 'under_review' };
    fixture.componentInstance.assessment = {
      ...assessment,
      status: 'review_required',
      route: 'manual_review',
      settlement: {
        status: 'succeeded',
        currency: 'INR',
        reported_amount: 30000,
        approved_amount: 24000,
        coverage_limit: 500000,
        deductible: 1000,
        recommended_payout: 23000,
        rule_version: 'settlement-v2'
      }
    };
    fixture.detectChanges();

    expect(fixture.nativeElement.textContent).toContain('Download Settlement Advice (PDF)');
    expect(fixture.nativeElement.textContent).toContain('INTERACTIVE CASE COPILOT');

    await fixture.componentInstance.askCopilot('What is a safe payout?');
    fixture.detectChanges();

    const text = fixture.nativeElement.textContent;
    expect(text).toContain('Excluding unconfirmed parts leaves INR 24,000 safe repair basis.');
    expect(text).toContain('Use suggested override ₹24,000');

    fixture.componentInstance.applySuggestedOverride(24000);
    expect(fixture.componentInstance.approvedAmountOverrideInput).toBe('24000');
  });

  it('shows live multi-agent pipeline progress while submitting a claim', () => {
    fixture.componentInstance.claim = { ...claim, status: 'draft' };
    fixture.componentInstance.submitting = true;
    fixture.componentInstance.liveElapsedSeconds = 4;
    fixture.componentInstance.liveProgress = {
      claim_id: claim.id,
      run_id: 'run-live',
      workflow_status: 'running',
      nodes: [
        {
          node_name: 'claim_intake',
          status: 'succeeded',
          latency_ms: 850,
          completed_at: '2026-12-18T12:00:00Z'
        },
        {
          node_name: 'policy_verification',
          status: 'succeeded',
          latency_ms: 1200,
          completed_at: '2026-12-18T12:00:01Z'
        }
      ]
    };
    fixture.detectChanges();

    const text = fixture.nativeElement.textContent;
    expect(text).toContain('LIVE MULTI-AGENT ASSESSMENT');
    expect(text).toContain('Incident & Intake Triage');
    expect(text).toContain('Insurer Policy Check');
    expect(text).toContain('4s');
  });

  it('enables assessment retry for claims officers when a review_required run has a failed step', () => {
    currentUser.set({
      id: 9,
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
        policy: { status: 'succeeded', eligible: true },
        damage: { status: 'succeeded' },
        claim_history: { status: 'succeeded' },
        estimate: { status: 'succeeded', reported_amount: 40296 },
        fraud: { status: 'failed', score_note: 'Risk score unavailable.' },
        warnings: [],
        errors: []
      }
    };
    fixture.detectChanges();

    expect(fixture.componentInstance.canRetryAssessment).toBeTrue();
    expect(fixture.nativeElement.textContent).toContain('Retry assessment');
  });
});

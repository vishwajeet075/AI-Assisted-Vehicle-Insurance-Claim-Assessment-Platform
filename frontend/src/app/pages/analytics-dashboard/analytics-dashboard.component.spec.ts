import { ComponentFixture, TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { of } from 'rxjs';
import { ClaimApiService } from '../../core/claim-api.service';
import { AnalyticsOverview } from '../../core/models';
import { AnalyticsDashboardComponent } from './analytics-dashboard.component';

describe('AnalyticsDashboardComponent', () => {
  let fixture: ComponentFixture<AnalyticsDashboardComponent>;
  let getOverviewSpy: jasmine.Spy;

  const mockOverview: AnalyticsOverview = {
    window_days: 30,
    generated_at: '2026-12-18T13:00:00Z',
    kpis: {
      total_claims: 12,
      draft_claims: 2,
      total_runs: 14,
      auto_approved_count: 5,
      stp_rate_pct: 41.7,
      manual_review_count: 5,
      fraud_investigation_count: 2,
      reviewer_approved_count: 0,
      approved_claims_count: 7,
      rejected_claims_count: 1,
      fraud_confirmed_count: 1,
      under_review_count: 3,
      avg_fraud_score: 36.4,
      avg_turnaround_ms: 8400
    },
    financials: {
      total_claimed_estimate: 520000,
      total_approved_repair_amount: 340000,
      total_recommended_payout: 310000,
      total_savings_amount: 64000,
      settled_claims_count: 7,
      ctl_flagged_count: 1
    },
    route_breakdown: [
      { key: 'auto_approve', label: 'Auto approve', count: 5 },
      { key: 'manual_review', label: 'Manual review', count: 5 },
      { key: 'fraud_investigation', label: 'Fraud investigation', count: 2 }
    ],
    risk_distribution: [
      { key: 'low', label: 'Low (<30)', count: 6 },
      { key: 'medium', label: 'Medium (30-70)', count: 4 },
      { key: 'high', label: 'High (71+)', count: 2 }
    ],
    agent_telemetry: [
      {
        node_name: 'damage_assessment',
        model_name: 'qwen.qwen3-vl-235b-a22b',
        run_count: 12,
        success_count: 12,
        failed_count: 0,
        success_rate_pct: 100,
        avg_latency_ms: 2150,
        p95_latency_ms: 3100,
        max_latency_ms: 3100,
        last_error_code: null
      }
    ],
    signal_frequency: [
      { key: 'similar_image_across_claims', label: 'Similar image across claims', count: 2 }
    ],
    ai_health: {
      avg_evidence_coverage_pct: 91.5,
      investigator_invoked_count: 4,
      investigator_skipped_count: 8,
      policy_fallback_count: 1,
      reused_evidence_hits: 1,
      perceptual_duplicate_hits: 2
    },
    vehicle_breakdown: [
      {
        vehicle_label: 'Tata Nexon',
        claim_count: 6,
        avg_reported_amount: 48000,
        avg_fraud_score: 42
      }
    ],
    recent_runs: [
      {
        claim_id: 21,
        claim_number: 'CLM-TEST-21',
        vehicle_label: '2022 Tata Nexon',
        route: 'fraud_investigation',
        workflow_status: 'review_required',
        fraud_score: 84,
        reported_amount: 95000,
        recommended_payout: null,
        total_latency_ms: 9200,
        investigator_ran: true,
        created_at: '2026-12-18T12:45:00Z'
      }
    ]
  };

  beforeEach(async () => {
    getOverviewSpy = jasmine.createSpy('getAnalyticsOverview').and.returnValue(of(mockOverview));
    await TestBed.configureTestingModule({
      imports: [AnalyticsDashboardComponent],
      providers: [
        { provide: ClaimApiService, useValue: { getAnalyticsOverview: getOverviewSpy } },
        provideRouter([])
      ]
    }).compileComponents();

    fixture = TestBed.createComponent(AnalyticsDashboardComponent);
    fixture.detectChanges();
  });

  it('renders executive KPIs, agent latency telemetry, and recent runs', () => {
    const text = fixture.nativeElement.textContent;
    expect(text).toContain('AI & Claims Telemetry');
    expect(text).toContain('41.7%');
    expect(text).toContain('8.40s');
    expect(text).toContain('₹64,000 saved');
    expect(text).toContain('qwen.qwen3-vl-235b-a22b');
    expect(text).toContain('2150 ms');
    expect(text).toContain('#21 · CLM-TEST-21');
    expect(text).toContain('ReAct');
  });

  it('reloads telemetry when switching time window filter', () => {
    fixture.componentInstance.selectWindow(7);
    expect(getOverviewSpy).toHaveBeenCalledWith(7);
  });
});

from datetime import datetime

from pydantic import BaseModel, Field


class AnalyticsKPIs(BaseModel):
    total_claims: int
    draft_claims: int
    total_runs: int
    auto_approved_count: int
    stp_rate_pct: float
    manual_review_count: int
    fraud_investigation_count: int
    reviewer_approved_count: int
    approved_claims_count: int
    rejected_claims_count: int
    fraud_confirmed_count: int
    under_review_count: int
    avg_fraud_score: float | None = None
    avg_turnaround_ms: int | None = None


class FinancialTelemetry(BaseModel):
    total_claimed_estimate: float
    total_approved_repair_amount: float
    total_recommended_payout: float
    total_savings_amount: float
    settled_claims_count: int
    ctl_flagged_count: int


class CountMetricItem(BaseModel):
    key: str
    label: str
    count: int


class AgentTelemetryItem(BaseModel):
    node_name: str
    model_name: str
    run_count: int
    success_count: int
    failed_count: int
    success_rate_pct: float
    avg_latency_ms: int | None = None
    p95_latency_ms: int | None = None
    max_latency_ms: int | None = None
    last_error_code: str | None = None


class AIHealthTelemetry(BaseModel):
    avg_evidence_coverage_pct: float | None = None
    investigator_invoked_count: int
    investigator_skipped_count: int
    policy_fallback_count: int
    reused_evidence_hits: int
    perceptual_duplicate_hits: int
    forensics_anomaly_hits: int = 0
    synthetic_or_spoofed_media_hits: int = 0


class VehicleFleetMetric(BaseModel):
    vehicle_label: str
    claim_count: int
    avg_reported_amount: float | None = None
    avg_fraud_score: float | None = None


class RecentPipelineRunItem(BaseModel):
    claim_id: int
    claim_number: str
    vehicle_label: str
    route: str | None = None
    workflow_status: str
    fraud_score: int | None = None
    reported_amount: float | None = None
    recommended_payout: float | None = None
    total_latency_ms: int | None = None
    investigator_ran: bool = False
    created_at: datetime


class AnalyticsOverviewResponse(BaseModel):
    window_days: int | None = None
    generated_at: datetime
    kpis: AnalyticsKPIs
    financials: FinancialTelemetry
    route_breakdown: list[CountMetricItem] = Field(default_factory=list)
    risk_distribution: list[CountMetricItem] = Field(default_factory=list)
    agent_telemetry: list[AgentTelemetryItem] = Field(default_factory=list)
    signal_frequency: list[CountMetricItem] = Field(default_factory=list)
    ai_health: AIHealthTelemetry
    vehicle_breakdown: list[VehicleFleetMetric] = Field(default_factory=list)
    recent_runs: list[RecentPipelineRunItem] = Field(default_factory=list)

import operator
from typing import Annotated, Literal, NotRequired, TypedDict

WorkflowStatus = Literal[
    "running",
    "review_required",
    "completed",
    "needs_input",
    "failed_validation",
    "failed",
    "closed",
    "fraud_confirmed",
]
ClaimRoute = Literal[
    "auto_approve",
    "manual_review",
    "fraud_investigation",
    "fraud_cleared_review",
    "reviewer_approved",
]
RiskCategory = Literal["low", "medium", "high"]


class EvidenceReference(TypedDict):
    evidence_id: int
    kind: Literal["image", "garage_estimate", "other"]


class WorkflowError(TypedDict):
    node: str
    code: str
    message: str
    retryable: bool


class AgentResult(TypedDict):
    status: Literal["succeeded", "failed", "degraded"]
    error: NotRequired[str]


class IntakeResult(AgentResult):
    accident_type: NotRequired[str]
    normalized_description: NotRequired[str]
    claimed_impact_zones: NotRequired[list[str]]
    flood_or_fire_risk: NotRequired[bool]
    drivable: NotRequired[bool]


class PolicyResult(AgentResult):
    eligible: NotRequired[bool]
    verification_status: NotRequired[str | None]
    coverage_type: NotRequired[str]
    coverage_limit: NotRequired[float]
    deductible: NotRequired[float]
    behavior_flags: NotRequired[list[str]]
    zero_depreciation: NotRequired[bool]
    insured_declared_value: NotRequired[float | None]
    add_ons: NotRequired[list[str]]
    insurer_clearance_flags: NotRequired[list[str]]
    insurer_reference_id: NotRequired[str | None]
    coverage_summary: NotRequired[str]
    summary_status: NotRequired[Literal["succeeded", "fallback"]]
    summary_warning: NotRequired[str]
    summary_error: NotRequired[str]


class DamageResult(AgentResult):
    damaged_parts: NotRequired[list[str]]
    severity: NotRequired[Literal["minor", "moderate", "severe", "unknown"]]
    confidence: NotRequired[float]
    repair_cost_version: NotRequired[str]
    impact_zones: NotRequired[list[Literal["front", "rear", "left", "right", "top"]]]
    observed_vehicle_class: NotRequired[
        Literal["hatchback", "compact_suv", "sedan", "suv", "unknown"]
    ]
    image_quality: NotRequired[Literal["clear", "low_light_or_blurry", "occluded"]]
    observed_registration: NotRequired[str]
    photo_authenticity: NotRequired[
        Literal["natural_photo", "suspected_synthetic_or_ai", "screen_recapture", "uncertain"]
    ]
    authenticity_cues: NotRequired[list[str]]


class EstimateLineItem(TypedDict):
    description: str
    category: Literal["part", "labor", "paint", "tax", "fee", "discount", "other"]
    normalized_part_key: str | None
    quantity: float | None
    unit_amount: float | None
    line_total: float
    confidence: float | None
    source_page: int | None


class EstimateExtractionResult(AgentResult):
    reported_amount: NotRequired[float]
    manual_reported_amount: NotRequired[float | None]
    currency: NotRequired[str]
    extraction_reflection_feedback: NotRequired[str | None]
    extraction_reflected: NotRequired[bool]
    reconciled_after_reflection: NotRequired[bool]
    source_evidence_id: NotRequired[int]
    extraction_method: NotRequired[str]
    garage_name: NotRequired[str | None]
    document_vehicle: NotRequired[dict[str, str | int] | None]
    estimate_date: NotRequired[str | None]
    document_incident_date: NotRequired[str | None]
    confidence: NotRequired[float]
    line_items: NotRequired[list[EstimateLineItem]]
    page_count: NotRequired[int]


class MarketEstimateSource(TypedDict):
    source_id: str
    scope: str
    title: str
    url: str | None
    query: str
    excerpt: str
    retrieved_at: str
    published_date: NotRequired[str | None]
    price_basis: NotRequired[str]
    unit: NotRequired[str]
    reference_origin: NotRequired[str]


class MarketEstimateResult(AgentResult):
    knowledge_base_version: NotRequired[str]
    part_keys: NotRequired[list[str]]
    expected_min: NotRequired[float | None]
    expected_max: NotRequired[float | None]
    evidence_coverage: NotRequired[float]
    scope_keys: NotRequired[list[str]]
    scope_estimates: NotRequired[list[dict[str, object]]]
    uncovered_scopes: NotRequired[list[str]]
    cost_breakdown: NotRequired[dict[str, dict[str, float]]]
    tax_validation: NotRequired[dict[str, object]]
    source_ids: NotRequired[list[str]]
    sources: NotRequired[list[MarketEstimateSource]]
    notes: NotRequired[str]


class ClaimHistoryResult(AgentResult):
    prior_claim_count: NotRequired[int]
    prior_fraud_confirmed_count: NotRequired[int]
    same_policy_prior_claim_count: NotRequired[int]
    other_vehicles_prior_claim_count: NotRequired[int]
    same_policy_open_claims: NotRequired[list[dict[str, object]]]
    same_incident_date_claims: NotRequired[list[dict[str, object]]]
    reused_evidence_matches: NotRequired[list[dict[str, object]]]
    perceptually_similar_evidence: NotRequired[list[dict[str, object]]]
    cross_account_vehicle_claims: NotRequired[list[dict[str, object]]]
    prior_claimed_parts: NotRequired[list[dict[str, object]]]
    evidence_forensics: NotRequired[dict[str, object]]


class EstimateValidationResult(AgentResult):
    expected_amount: NotRequired[float]
    reported_amount: NotRequired[float]
    variance_score: NotRequired[float | None]
    midpoint_deviation_pct: NotRequired[float | None]
    comparison_status: NotRequired[Literal["complete", "incomplete", "demo_total", "market_range"]]
    comparison_note: NotRequired[str]
    expected_min: NotRequired[float]
    expected_max: NotRequired[float]
    market_range_position: NotRequired[Literal["within", "below", "above"]]
    evidence_coverage: NotRequired[float]
    cost_breakdown: NotRequired[dict[str, dict[str, float]]]
    sources: NotRequired[list[MarketEstimateSource]]
    unbenchmarked_categories: NotRequired[list[str]]
    unmatched_parts: NotRequired[list[str]]
    unmatched_estimate_lines: NotRequired[list[str]]
    estimate_parts_not_image_confirmed: NotRequired[list[str]]
    image_parts_not_on_estimate: NotRequired[list[str]]
    image_comparison_status: NotRequired[Literal["available", "unavailable"]]
    uncovered_market_scopes: NotRequired[list[str]]
    repair_cost_version: NotRequired[str]
    unpriced_parts: NotRequired[list[str]]
    summary: NotRequired[str]
    summary_status: NotRequired[Literal["succeeded", "failed"]]
    summary_error: NotRequired[str]
    document_vehicle_conflict: NotRequired[dict[str, str | list[str]] | None]
    vehicle_class_conflict: NotRequired[dict[str, str] | None]
    vehicle_registration_conflict: NotRequired[dict[str, str] | None]
    timeline_conflicts: NotRequired[list[dict[str, str]]]
    partial_reference_overrun: NotRequired[float | None]
    evidence_risk_signals: NotRequired[list[str]]
    line_comparisons: NotRequired[list[dict[str, object]]]
    tax_validation: NotRequired[dict[str, object]]
    constructive_total_loss_risk: NotRequired[bool]
    policy_exclusion_warnings: NotRequired[list[str]]
    cited_policy_clauses: NotRequired[list[dict[str, object]]]
    garage_verification: NotRequired[dict[str, object]]
    evidence_reconciliation: NotRequired[dict[str, object]]
    prompt_injection_signals: NotRequired[list[str]]


class FraudAnalysisResult(AgentResult):
    anomaly_indicators: NotRequired[list[str]]
    summary: NotRequired[str]


class FraudResult(AgentResult):
    score: NotRequired[int]
    base_score: NotRequired[int]
    risk_floor: NotRequired[int]
    category: NotRequired[RiskCategory]
    components: NotRequired[dict[str, float]]
    evidence_risk_signals: NotRequired[list[str]]
    risk_floor_triggers: NotRequired[list[str]]
    approval_eligibility: NotRequired[dict[str, object]]


class InvestigationToolTraceItem(TypedDict):
    step: int
    tool: str
    observation: str


class InvestigationResult(AgentResult):
    triggered_by: NotRequired[list[str]]
    executive_brief: NotRequired[str]
    key_findings: NotRequired[list[str]]
    recommended_actions: NotRequired[list[str]]
    tool_trace: NotRequired[list[InvestigationToolTraceItem]]


class SettlementResult(AgentResult):
    expected_cost: NotRequired[float]
    reported_amount: NotRequired[float]
    approved_amount: NotRequired[float]
    coverage_limit: NotRequired[float]
    deductible: NotRequired[float]
    recommended_payout: NotRequired[float]
    currency: NotRequired[str]
    rule_version: NotRequired[str]
    parts_depreciation: NotRequired[float]
    excluded_consumables: NotRequired[float]
    zero_depreciation_applied: NotRequired[bool]
    approved_amount_override: NotRequired[float]
    settlement_notes: NotRequired[str]


class ReviewRequest(TypedDict):
    claim_id: int
    recommended_route: ClaimRoute
    reasons: list[str]
    fraud_score: int | None


class ReviewDecisionState(TypedDict):
    decision: Literal[
        "approve",
        "request_more_evidence",
        "close",
        "refer_fraud",
        "fraud_confirmed",
        "not_fraud",
    ]
    reason: str
    reviewer_id: str
    reviewer_role: NotRequired[str]
    recommended_route: NotRequired[ClaimRoute]
    evidence_snapshot: NotRequired[dict[str, list[int]] | None]
    approved_amount_override: NotRequired[float | None]


class ClaimState(TypedDict):
    claim_id: int
    customer_id: int
    workflow_run_id: str
    thread_id: str
    graph_version: str
    state_schema_version: int
    policy_number: str
    vehicle_make: NotRequired[str]
    vehicle_model: NotRequired[str]
    vehicle_year: NotRequired[int]
    vehicle_registration: NotRequired[str]
    incident_at: str | None
    description: str
    evidence_refs: list[EvidenceReference]
    reported_repair_amount: float | None
    extraction_reflection_feedback: NotRequired[str | None]
    workflow_status: NotRequired[WorkflowStatus]
    intake_result: NotRequired[IntakeResult]
    policy_result: NotRequired[PolicyResult]
    damage_result: NotRequired[DamageResult]
    estimate_extraction: NotRequired[EstimateExtractionResult]
    market_estimate: NotRequired[MarketEstimateResult]
    claim_history: NotRequired[ClaimHistoryResult]
    estimate_validation: NotRequired[EstimateValidationResult]
    fraud_analysis: NotRequired[FraudAnalysisResult]
    fraud_result: NotRequired[FraudResult]
    investigation_result: NotRequired[InvestigationResult]
    route: NotRequired[ClaimRoute]
    route_reasons: NotRequired[list[str]]
    review_request: NotRequired[ReviewRequest]
    review_decision: NotRequired[ReviewDecisionState]
    review_decisions: Annotated[list[ReviewDecisionState], operator.add]
    settlement_result: NotRequired[SettlementResult]
    errors: Annotated[list[WorkflowError], operator.add]
    warnings: Annotated[list[WorkflowError], operator.add]

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.claims.schemas import ClaimStatus
from app.workflow.state import ClaimRoute, WorkflowStatus


class AssessmentReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal[
        "approve",
        "request_more_evidence",
        "close",
        "refer_fraud",
        "fraud_confirmed",
        "not_fraud",
    ]
    reason: str = Field(min_length=3, max_length=500)
    approved_amount_override: float | None = Field(default=None, gt=0)

    @field_validator("reason")
    @classmethod
    def normalize_reason(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("A review reason is required.")
        return normalized


class EstimateLineItemResponse(BaseModel):
    line_number: int
    description: str
    category: str
    normalized_part_key: str | None
    quantity: float | None
    unit_amount: float | None
    line_total: float
    confidence: float | None
    source_page: int | None


class EstimateExtractionResponse(BaseModel):
    status: str
    extraction_method: str
    currency: str | None
    reported_total: float | None
    extracted_total: float | None
    confidence: float | None
    error_code: str | None
    line_items: list[EstimateLineItemResponse]


class MarketEstimateSourceResponse(BaseModel):
    source_id: str
    scope: str
    title: str
    url: str | None
    query: str
    excerpt: str
    retrieved_at: datetime
    published_date: str | None = None
    price_basis: str | None = None
    unit: str | None = None
    reference_origin: str = "public_source"


class MarketEstimateResponse(BaseModel):
    status: str
    minimum_total: float | None
    maximum_total: float | None
    evidence_coverage: float | None
    range_position: str | None
    cost_breakdown: dict[str, dict[str, float]] | None
    sources: list[MarketEstimateSourceResponse]
    notes: str | None


class ReviewHistoryItem(BaseModel):
    id: int
    sequence: int
    reviewer_role: str
    decision: str
    comment: str
    created_at: datetime


class ClaimTimelineEventResponse(BaseModel):
    id: int
    event_type: str
    title: str
    message: str
    created_at: datetime


class SettlementSummaryResponse(BaseModel):
    status: str
    currency: str
    reported_amount: float | None
    approved_amount: float | None
    coverage_limit: float | None
    deductible: float | None
    recommended_payout: float | None
    rule_version: str | None
    parts_depreciation: float | None = None
    excluded_consumables: float | None = None
    zero_depreciation_applied: bool | None = None
    settlement_notes: str | None = None


class AssessmentResponse(BaseModel):
    run_id: str
    claim_id: int
    status: WorkflowStatus
    route: ClaimRoute | None
    fraud_score: int | None
    recommended_payout: float | None
    route_reasons: list[str]
    error_code: str | None
    assessment_summary: dict[str, Any] | None = None
    estimate_extraction: EstimateExtractionResponse | None
    market_estimate: MarketEstimateResponse | None
    settlement: SettlementSummaryResponse | None = None
    timeline_events: list[ClaimTimelineEventResponse] = Field(default_factory=list)
    evidence_request_message: str | None = None
    review_history: list["ReviewHistoryItem"] = Field(default_factory=list)
    evidence_request_open: bool = False
    can_resubmit: bool = False
    created_at: datetime
    updated_at: datetime


class AssessmentProgressNode(BaseModel):
    node_name: str
    status: str
    latency_ms: int | None = None
    completed_at: datetime | None = None


class AssessmentProgressResponse(BaseModel):
    claim_id: int
    run_id: str | None = None
    workflow_status: str = "not_started"
    nodes: list[AssessmentProgressNode] = Field(default_factory=list)


class ReviewQueueItem(BaseModel):
    claim_id: int
    claim_number: str
    policy_number: str
    claim_status: ClaimStatus
    workflow_status: WorkflowStatus | None
    route: ClaimRoute | None
    fraud_score: int | None
    recommended_payout: float | None
    route_reasons: list[str]
    is_actionable: bool
    last_decision: str | None = None
    last_reviewed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class ReviewQueueResponse(BaseModel):
    items: list[ReviewQueueItem]
    total: int
    actionable_total: int
    handled_total: int
    all_total: int
    auto_approved_total: int = 0
    limit: int
    offset: int


class CopilotTurnItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=6000)


class CaseCopilotRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=3, max_length=2000)
    history: list[CopilotTurnItem] = Field(default_factory=list, max_length=8)


class CopilotToolTraceItem(BaseModel):
    step: int
    tool: str
    observation: str


class CaseCopilotResponse(BaseModel):
    claim_id: int
    mode: Literal["react", "deterministic_fallback"]
    answer: str
    cited_clauses: list[str] = Field(default_factory=list)
    suggested_override_amount: float | None = None
    tool_trace: list[CopilotToolTraceItem] = Field(default_factory=list)

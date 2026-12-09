from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.workflow.state import ClaimRoute, ClaimState, EvidenceReference


class EvidenceReferenceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evidence_id: int = Field(gt=0)
    kind: Literal["image", "garage_estimate", "other"]


class ClaimWorkflowInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claim_id: int = Field(gt=0)
    customer_id: int = Field(gt=0)
    policy_number: str = Field(min_length=3, max_length=32)
    vehicle_make: str | None = Field(default=None, max_length=80)
    vehicle_model: str | None = Field(default=None, max_length=80)
    vehicle_year: int | None = Field(default=None, ge=1900, le=2100)
    vehicle_registration: str | None = Field(default=None, max_length=32)
    incident_at: datetime | None = None
    description: str = Field(min_length=10, max_length=5000)
    evidence_refs: list[EvidenceReferenceInput]
    reported_repair_amount: float | None = Field(default=None, gt=0)

    @field_validator("policy_number")
    @classmethod
    def normalize_policy_number(cls, value: str) -> str:
        return value.strip().upper()

    @field_validator("description")
    @classmethod
    def normalize_description(cls, value: str) -> str:
        normalized = value.strip()
        if len(normalized) < 10:
            raise ValueError("Description must contain at least 10 non-whitespace characters.")
        return normalized

    def to_state(self, workflow_run_id: str, thread_id: str) -> ClaimState:
        evidence_refs: list[EvidenceReference] = [
            {"evidence_id": item.evidence_id, "kind": item.kind} for item in self.evidence_refs
        ]
        return {
            "claim_id": self.claim_id,
            "customer_id": self.customer_id,
            "workflow_run_id": workflow_run_id,
            "thread_id": thread_id,
            "graph_version": "demo-v2",
            "state_schema_version": 5,
            "policy_number": self.policy_number,
            "vehicle_make": self.vehicle_make,
            "vehicle_model": self.vehicle_model,
            "vehicle_year": self.vehicle_year,
            "vehicle_registration": self.vehicle_registration,
            "incident_at": self.incident_at.isoformat() if self.incident_at else None,
            "description": self.description,
            "evidence_refs": evidence_refs,
            "reported_repair_amount": self.reported_repair_amount,
            "workflow_status": "running",
            "review_decisions": [],
            "errors": [],
            "warnings": [],
        }


class ReviewDecision(BaseModel):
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
    reviewer_id: str = Field(min_length=1, max_length=100)
    reviewer_role: Literal[
        "claims_officer",
        "fraud_investigator",
        "admin",
        "unknown",
    ] = "unknown"
    recommended_route: ClaimRoute | None = None
    evidence_snapshot: dict[str, list[int]] | None = None
    approved_amount_override: float | None = Field(default=None, gt=0)

    @field_validator("reason", "reviewer_id")
    @classmethod
    def normalize_required_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Value cannot be blank.")
        return normalized

from datetime import UTC, date, datetime
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ClaimStatus(StrEnum):
    DRAFT = "draft"
    PROCESSING = "processing"
    UNDER_REVIEW = "under_review"
    ACTION_REQUIRED = "action_required"
    APPROVED = "approved"
    REJECTED = "rejected"
    FRAUD_CONFIRMED = "fraud_confirmed"
    # Kept as a list-filter alias for clients of the previous API version.
    SUBMITTED = "submitted"


class ClaimCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    policy_number: str = Field(min_length=3, max_length=32)
    incident_at: datetime | None = None
    description: str = Field(min_length=10, max_length=5000)
    reported_repair_amount: Decimal | None = Field(
        default=None,
        gt=0,
        max_digits=12,
        decimal_places=2,
    )

    @field_validator("policy_number")
    @classmethod
    def normalize_policy_number(cls, value: str) -> str:
        normalized = value.strip().upper()
        if not normalized:
            raise ValueError("Policy number cannot be blank.")
        return normalized

    @field_validator("description")
    @classmethod
    def validate_description(cls, value: str) -> str:
        normalized = value.strip()
        if len(normalized) < 10:
            raise ValueError("Description must contain at least 10 non-whitespace characters.")
        return normalized

    @field_validator("incident_at")
    @classmethod
    def reject_future_incident_date(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        incident_at = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
        if incident_at > datetime.now(UTC):
            raise ValueError("Incident date cannot be in the future.")
        return value


class ClaimPolicySummary(BaseModel):
    vehicle_registration: str
    vehicle_make: str
    vehicle_model: str
    vehicle_year: int
    status: str
    coverage_type: str
    start_date: date
    end_date: date
    coverage_limit: float
    deductible: float
    zero_dep: bool


class ClaimResponse(BaseModel):
    id: int
    claim_number: str
    customer_id: int
    policy_id: int
    policy_number: str
    policy: ClaimPolicySummary
    status: ClaimStatus
    incident_at: datetime | None
    description: str
    reported_repair_amount: float | None = None
    created_at: datetime
    updated_at: datetime


class ClaimPage(BaseModel):
    items: list[ClaimResponse]
    total: int
    limit: int
    offset: int

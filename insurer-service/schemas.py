from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class VerifyPolicyRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    policy_number: str = Field(min_length=3, max_length=32)
    registrant_email: str = Field(min_length=3, max_length=254)
    insurer_name: str | None = None
    insured_name: str | None = None
    vehicle_registration: str = Field(min_length=3, max_length=32)
    vehicle_make: str = Field(min_length=2, max_length=80)
    vehicle_model: str = Field(min_length=1, max_length=80)
    vehicle_year: int = Field(ge=1900, le=2100)
    status: str = Field(min_length=2, max_length=32)
    coverage_type: str = Field(min_length=2, max_length=32)
    start_date: str = Field(min_length=10, max_length=10)
    end_date: str = Field(min_length=10, max_length=10)
    coverage_limit: float = Field(gt=0)
    deductible: float = Field(ge=0)
    zero_depreciation: bool = False


class AuthoritativePolicyFacts(BaseModel):
    policy_number: str
    insurer_code: str
    insurer_name: str
    insured_name: str
    vehicle_registration: str
    vehicle_make: str
    vehicle_model: str
    vehicle_variant: str | None = None
    vehicle_year: int
    fuel_type: str | None = None
    status: str
    premium_status: str
    coverage_type: str
    start_date: str
    end_date: str
    cancelled_at: str | None = None
    coverage_limit: float
    deductible: float
    zero_depreciation: bool
    insured_declared_value: float | None = None
    ncb_percentage: float | None = None
    add_ons: list[str] = Field(default_factory=list)
    total_loss_settled: bool = False
    prior_insurer_claims: int = 0


class VerifyPolicyResponse(BaseModel):
    verified: bool
    rejection_code: str | None = None
    rejection_reason: str | None = None
    mismatch_fields: list[str] = Field(default_factory=list)
    insurer_reference_id: str | None = None
    authoritative_policy: AuthoritativePolicyFacts | None = None


class ClaimClearanceRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    policy_number: str = Field(min_length=3, max_length=32)
    incident_date: str | None = None
    vehicle_registration: str | None = None


class ClaimClearanceResponse(BaseModel):
    eligible: bool
    verification_status: str
    rejection_code: str | None = None
    rejection_reason: str | None = None
    flags: list[str] = Field(default_factory=list)
    insurer_reference_id: str | None = None
    authoritative_policy: AuthoritativePolicyFacts | None = None


class IssuePolicyRequest(BaseModel):
    policy_number: str = Field(min_length=3, max_length=32)
    insurer_code: str = "CLAIMWISE_MOTOR"
    insurer_name: str = "Claimwise Motor Assurance Ltd."
    insured_name: str
    holder_email: str | None = None
    vehicle_registration: str
    vehicle_make: str
    vehicle_model: str
    vehicle_variant: str | None = None
    vehicle_year: int
    fuel_type: str | None = "Petrol"
    status: str = "active"
    premium_status: str = "paid"
    coverage_type: str = "comprehensive"
    start_date: str
    end_date: str
    cancelled_at: str | None = None
    coverage_limit: float
    deductible: float
    zero_depreciation: bool = False
    insured_declared_value: float | None = None
    ncb_percentage: float | None = None
    add_ons: list[str] = Field(default_factory=list)
    total_loss_settled: bool = False
    prior_insurer_claims: int = 0
    notes: str | None = None


class CancelPolicyRequest(BaseModel):
    cancelled_at: str | None = None
    reason: str = "Mid-term cancellation"

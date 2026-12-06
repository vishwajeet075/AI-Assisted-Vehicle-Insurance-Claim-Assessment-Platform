from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.auth.roles import Role


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str = Field(min_length=12, max_length=128)


class CustomerRegistration(Credentials):
    policy_document_id: int = Field(gt=0)
    confirmed_policy: "ConfirmedPolicyFacts"


class PolicyExtractedFacts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    policy_number: str | None = None
    insurer_name: str | None = None
    insured_name: str | None = None
    vehicle_registration: str | None = None
    vehicle_make: str | None = None
    vehicle_model: str | None = None
    vehicle_variant: str | None = None
    vehicle_year: int | None = None
    fuel_type: str | None = None
    policy_issue_date: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    status: str | None = None
    coverage_type: str | None = None
    coverage_limit: float | None = None
    deductible: float | None = None
    zero_depreciation: bool | None = None
    insured_declared_value: float | None = None
    ncb_percentage: float | None = None
    add_ons: list[str] = Field(default_factory=list)


class ConfirmedPolicyFacts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    policy_number: str = Field(min_length=3, max_length=32)
    insurer_name: str | None = None
    insured_name: str | None = None
    vehicle_registration: str = Field(min_length=3, max_length=32)
    vehicle_make: str = Field(min_length=2, max_length=80)
    vehicle_model: str = Field(min_length=1, max_length=80)
    vehicle_variant: str | None = None
    vehicle_year: int = Field(ge=1900, le=2100)
    fuel_type: str | None = None
    status: str = Field(min_length=3, max_length=24)
    coverage_type: str = Field(min_length=3, max_length=32)
    start_date: str = Field(min_length=10, max_length=10)
    end_date: str = Field(min_length=10, max_length=10)
    coverage_limit: float = Field(gt=0)
    deductible: float = Field(ge=0)
    zero_depreciation: bool = False
    insured_declared_value: float | None = None
    ncb_percentage: float | None = None
    add_ons: list[str] = Field(default_factory=list)


class PolicyExtractionResponse(BaseModel):
    document_id: int
    parse_status: str
    extraction_status: str
    extraction_method: str
    confidence: float | None
    supported_vehicle: bool
    extracted_policy: PolicyExtractedFacts
    missing_fields: list[str]
    warnings: list[str]


class UserResponse(BaseModel):
    id: int
    email: EmailStr
    role: Role
    created_at: datetime


class AccessTokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


CustomerRegistration.model_rebuild()

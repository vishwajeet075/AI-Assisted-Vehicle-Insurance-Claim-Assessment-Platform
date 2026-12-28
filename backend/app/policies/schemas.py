from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from app.auth.schemas import ConfirmedPolicyFacts


class DemoVehicleResponse(BaseModel):
    profile_id: str
    vehicle_registration: str
    vehicle_make: str
    vehicle_model: str
    vehicle_year: int


class AddPolicyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    policy_document_id: int = Field(gt=0)
    confirmed_policy: ConfirmedPolicyFacts


class PolicyResponse(BaseModel):
    id: int
    policy_number: str
    vehicle_registration: str
    vehicle_make: str
    vehicle_model: str
    vehicle_year: int
    status: str
    coverage_type: str
    start_date: date
    end_date: date
    coverage_limit: Decimal
    deductible: Decimal
    zero_dep: bool
    insurer_name: str | None = None
    verification_status: str | None = None
    open_claim_count: int = 0

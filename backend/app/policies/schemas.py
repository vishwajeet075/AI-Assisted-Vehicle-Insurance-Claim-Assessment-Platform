from datetime import date
from decimal import Decimal

from pydantic import BaseModel


class DemoVehicleResponse(BaseModel):
    profile_id: str
    vehicle_registration: str
    vehicle_make: str
    vehicle_model: str
    vehicle_year: int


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

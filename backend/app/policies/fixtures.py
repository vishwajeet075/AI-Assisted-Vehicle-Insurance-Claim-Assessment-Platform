from datetime import date
from decimal import Decimal
from uuid import uuid4

from app.db.models import Policy

DEMO_VEHICLES = (
    {
        "profile_id": "tata-nexon-2022",
        "vehicle_registration": "MH12AB1234",
        "vehicle_make": "Tata",
        "vehicle_model": "Nexon",
        "vehicle_year": 2022,
    },
    {
        "profile_id": "maruti-baleno-2021",
        "vehicle_registration": "MH14CD5678",
        "vehicle_make": "Maruti Suzuki",
        "vehicle_model": "Baleno",
        "vehicle_year": 2021,
    },
    {
        "profile_id": "hyundai-i20-2020",
        "vehicle_registration": "MH15EF9012",
        "vehicle_make": "Hyundai",
        "vehicle_model": "i20",
        "vehicle_year": 2020,
    },
)

POLICY_FIXTURES = (
    {
        "policy_number": "POL001",
        "vehicle_registration": "MH12AB1234",
        "vehicle_make": "Tata",
        "vehicle_model": "Nexon",
        "vehicle_year": 2022,
        "status": "active",
        "coverage_type": "comprehensive",
        "start_date": date(2025, 1, 1),
        "end_date": date(2027, 1, 1),
        "coverage_limit": Decimal("500000.00"),
        "deductible": Decimal("1000.00"),
        "zero_dep": True,
    },
    {
        "policy_number": "POL002",
        "vehicle_registration": "MH14CD5678",
        "vehicle_make": "Maruti Suzuki",
        "vehicle_model": "Baleno",
        "vehicle_year": 2021,
        "status": "active",
        "coverage_type": "comprehensive",
        "start_date": date(2025, 6, 1),
        "end_date": date(2027, 6, 1),
        "coverage_limit": Decimal("350000.00"),
        "deductible": Decimal("1500.00"),
        "zero_dep": False,
    },
    {
        "policy_number": "POL003",
        "vehicle_registration": "MH15EF9012",
        "vehicle_make": "Hyundai",
        "vehicle_model": "i20",
        "vehicle_year": 2020,
        "status": "expired",
        "coverage_type": "third_party",
        "start_date": date(2023, 1, 1),
        "end_date": date(2024, 1, 1),
        "coverage_limit": Decimal("200000.00"),
        "deductible": Decimal("2000.00"),
        "zero_dep": False,
    },
)


def get_demo_vehicle(profile_id: str) -> dict[str, str | int]:
    vehicle = next(
        (item for item in DEMO_VEHICLES if item["profile_id"] == profile_id),
        None,
    )
    if vehicle is None:
        raise ValueError("Unknown demo vehicle profile.")
    return vehicle


def create_registration_policy(customer_id: int, profile_id: str) -> Policy:
    vehicle = get_demo_vehicle(profile_id)
    return Policy(
        customer_id=customer_id,
        policy_number=f"DEMO-{uuid4().hex[:8].upper()}",
        vehicle_registration=str(vehicle["vehicle_registration"]),
        vehicle_make=str(vehicle["vehicle_make"]),
        vehicle_model=str(vehicle["vehicle_model"]),
        vehicle_year=int(vehicle["vehicle_year"]),
        status="active",
        coverage_type="comprehensive",
        start_date=date(2025, 1, 1),
        end_date=date(2027, 1, 1),
        coverage_limit=Decimal("500000.00"),
        deductible=Decimal("1000.00"),
        zero_dep=True,
    )

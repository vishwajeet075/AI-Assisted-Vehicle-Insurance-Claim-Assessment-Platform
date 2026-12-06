from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import require_roles
from app.auth.roles import Role
from app.db.models import User
from app.db.session import get_db_session
from app.policies.fixtures import DEMO_VEHICLES
from app.policies.schemas import DemoVehicleResponse, PolicyResponse
from app.repositories.policies import PolicyRepository

router = APIRouter(prefix="/policies", tags=["policies"])


@router.get("/demo-vehicles", response_model=list[DemoVehicleResponse])
async def list_demo_vehicles() -> list[DemoVehicleResponse]:
    return [DemoVehicleResponse(**vehicle) for vehicle in DEMO_VEHICLES]


@router.get("/mine", response_model=list[PolicyResponse])
async def list_my_policies(
    user: User = Depends(require_roles(Role.CUSTOMER)),
    session: AsyncSession = Depends(get_db_session),
) -> list[PolicyResponse]:
    policies = await PolicyRepository(session).list_for_customer(user.id)
    return [
        PolicyResponse(
            id=policy.id,
            policy_number=policy.policy_number,
            vehicle_registration=policy.vehicle_registration,
            vehicle_make=policy.vehicle_make,
            vehicle_model=policy.vehicle_model,
            vehicle_year=policy.vehicle_year,
            status=policy.status,
            coverage_type=policy.coverage_type,
            start_date=policy.start_date,
            end_date=policy.end_date,
            coverage_limit=policy.coverage_limit,
            deductible=policy.deductible,
            zero_dep=policy.zero_dep,
        )
        for policy in policies
    ]

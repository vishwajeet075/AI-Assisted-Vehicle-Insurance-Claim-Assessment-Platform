from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.policies.verification import (
    CUSTOMER_CONFIRMED_POLICY_STATUS,
    is_independently_verified_policy,
)
from app.repositories.policies import PolicyRepository
from app.workflow.agents import AgentExecutionError
from app.workflow.state import ClaimState


@dataclass(frozen=True)
class PolicyFacts:
    policy_status: str
    coverage_type: str
    start_date: date
    end_date: date
    incident_date: date | None
    coverage_limit: Decimal
    deductible: Decimal
    verification_status: str | None
    zero_depreciation: bool
    vehicle_make: str
    vehicle_model: str
    vehicle_year: int
    vehicle_registration: str
    allow_customer_confirmed_policy_demo: bool = False

    @property
    def eligibility(self) -> tuple[bool, list[str]]:
        flags: list[str] = []
        if not is_independently_verified_policy(self.verification_status) and not (
            self.allow_customer_confirmed_policy_demo
            and self.verification_status == CUSTOMER_CONFIRMED_POLICY_STATUS
        ):
            flags.append("policy_ownership_unverified")
        if self.policy_status.casefold() != "active":
            flags.append("policy_not_active")
        if self.incident_date is None:
            flags.append("incident_date_missing")
        elif not self.start_date <= self.incident_date <= self.end_date:
            flags.append("incident_outside_policy_period")
        coverage_type = "".join(
            character
            for character in self.coverage_type.casefold()
            if character.isalnum()
        )
        if coverage_type not in {
            "comprehensive",
            "comprehensivepackage",
            "package",
            "packagepolicy",
            "owndamage",
            "standaloneowndamage",
        }:
            flags.append("own_damage_coverage_unconfirmed")
        return not flags, flags

    def to_model_input(self) -> dict[str, object]:
        return {
            "policy_status": self.policy_status,
            "coverage_type": self.coverage_type,
            "start_date": self.start_date.isoformat(),
            "end_date": self.end_date.isoformat(),
            "incident_date": (
                self.incident_date.isoformat() if self.incident_date else None
            ),
            "coverage_limit_inr": str(self.coverage_limit),
            "deductible_inr": str(self.deductible),
            "verification_status": self.verification_status,
            "educational_policy_confirmation": (
                self.allow_customer_confirmed_policy_demo
                and self.verification_status == CUSTOMER_CONFIRMED_POLICY_STATUS
            ),
            "zero_depreciation_add_on": self.zero_depreciation,
            "vehicle": {
                "make": self.vehicle_make,
                "model": self.vehicle_model,
                "year": self.vehicle_year,
            },
        }


class ClaimPolicyFactsLoader:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        allow_customer_confirmed_policy_demo: bool = False,
    ) -> None:
        self._session_factory = session_factory
        self._allow_customer_confirmed_policy_demo = allow_customer_confirmed_policy_demo

    async def load(self, state: ClaimState) -> PolicyFacts:
        try:
            async with self._session_factory() as session:
                policy = await PolicyRepository(session).get_by_number_for_customer(
                    state["policy_number"],
                    state["customer_id"],
                )
                if policy is None:
                    raise AgentExecutionError(
                        "policy_not_found",
                        "The policy could not be found for this customer.",
                    )

                incident_date = (
                    date.fromisoformat(state["incident_at"][:10])
                    if state["incident_at"]
                    else None
                )
                return PolicyFacts(
                    policy_status=policy.status,
                    coverage_type=policy.coverage_type,
                    start_date=policy.start_date,
                    end_date=policy.end_date,
                    incident_date=incident_date,
                    coverage_limit=policy.coverage_limit,
                    deductible=policy.deductible,
                    verification_status=policy.verification_status,
                    allow_customer_confirmed_policy_demo=(
                        self._allow_customer_confirmed_policy_demo
                    ),
                    zero_depreciation=policy.zero_dep,
                    vehicle_make=policy.vehicle_make,
                    vehicle_model=policy.vehicle_model,
                    vehicle_year=policy.vehicle_year,
                    vehicle_registration=policy.vehicle_registration,
                )
        except SQLAlchemyError as error:
            raise AgentExecutionError(
                "policy_lookup_unavailable",
                "Policy data could not be retrieved.",
                retryable=True,
            ) from error

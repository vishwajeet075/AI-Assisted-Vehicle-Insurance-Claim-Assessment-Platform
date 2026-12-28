from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.auth.ownership import (
    PolicyOwnershipVerificationUnavailableError,
    PolicyOwnershipVerifier,
)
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
    insurer_flags: tuple[str, ...] = ()
    insurer_clearance_reason: str | None = None
    insurer_reference_id: str | None = None
    insured_declared_value: Decimal | None = None
    add_ons: tuple[str, ...] = ()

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
        for extra_flag in self.insurer_flags:
            if extra_flag not in flags:
                flags.append(extra_flag)
        return not flags, flags

    def to_model_input(self) -> dict[str, object]:
        payload: dict[str, object] = {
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
        if self.insurer_flags:
            payload["insurer_clearance_flags"] = list(self.insurer_flags)
        if self.insurer_clearance_reason:
            payload["insurer_clearance_reason"] = self.insurer_clearance_reason
        if self.insurer_reference_id:
            payload["insurer_reference_id"] = self.insurer_reference_id
        if self.insured_declared_value is not None:
            payload["insured_declared_value_inr"] = str(self.insured_declared_value)
        if self.add_ons:
            payload["add_ons"] = list(self.add_ons)
        return payload


class ClaimPolicyFactsLoader:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        allow_customer_confirmed_policy_demo: bool = False,
        insurer_verifier: PolicyOwnershipVerifier | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._allow_customer_confirmed_policy_demo = allow_customer_confirmed_policy_demo
        self._insurer_verifier = insurer_verifier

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
                policy_status = policy.status
                coverage_type = policy.coverage_type
                start_date = policy.start_date
                end_date = policy.end_date
                coverage_limit = policy.coverage_limit
                deductible = policy.deductible
                zero_depreciation = policy.zero_dep
                verification_status = policy.verification_status
                insurer_flags: tuple[str, ...] = ()
                insurer_clearance_reason: str | None = None
                insurer_reference_id: str | None = None
                insured_declared_value = getattr(policy, "insured_declared_value", None)
                extras = getattr(policy, "extras_json", None) or {}
                raw_add_ons = extras.get("add_ons") if isinstance(extras, dict) else ()
                add_ons: tuple[str, ...] = tuple(
                    str(item)
                    for item in (raw_add_ons or ())
                    if isinstance(item, str) and item.strip()
                )

                clearance_fn = getattr(self._insurer_verifier, "check_claim_clearance", None)
                if callable(clearance_fn):
                    try:
                        clearance = await clearance_fn(
                            policy_number=policy.policy_number,
                            incident_date=incident_date.isoformat() if incident_date else None,
                            vehicle_registration=policy.vehicle_registration,
                        )
                    except PolicyOwnershipVerificationUnavailableError as error:
                        raise AgentExecutionError(
                            "insurer_verification_unavailable",
                            error.message,
                            retryable=True,
                        ) from error

                    insurer_flags = tuple(clearance.flags)
                    insurer_clearance_reason = clearance.rejection_reason
                    insurer_reference_id = clearance.insurer_reference_id
                    if clearance.verification_status:
                        verification_status = clearance.verification_status
                    if isinstance(clearance.authoritative_policy, dict):
                        auth_policy = clearance.authoritative_policy
                        policy_status = str(auth_policy.get("status") or policy_status)
                        coverage_type = str(auth_policy.get("coverage_type") or coverage_type)
                        if auth_policy.get("start_date"):
                            start_date = date.fromisoformat(str(auth_policy["start_date"]))
                        if auth_policy.get("end_date"):
                            end_date = date.fromisoformat(str(auth_policy["end_date"]))
                        if auth_policy.get("coverage_limit") is not None:
                            coverage_limit = Decimal(str(auth_policy["coverage_limit"]))
                        if auth_policy.get("deductible") is not None:
                            deductible = Decimal(str(auth_policy["deductible"]))
                        if auth_policy.get("zero_depreciation") is not None:
                            zero_depreciation = bool(auth_policy["zero_depreciation"])
                        if auth_policy.get("insured_declared_value") is not None:
                            insured_declared_value = Decimal(
                                str(auth_policy["insured_declared_value"])
                            )
                        if isinstance(auth_policy.get("add_ons"), list):
                            add_ons = tuple(
                                str(item)
                                for item in auth_policy["add_ons"]
                                if isinstance(item, str) and item.strip()
                            )

                return PolicyFacts(
                    policy_status=policy_status,
                    coverage_type=coverage_type,
                    start_date=start_date,
                    end_date=end_date,
                    incident_date=incident_date,
                    coverage_limit=coverage_limit,
                    deductible=deductible,
                    verification_status=verification_status,
                    zero_depreciation=zero_depreciation,
                    vehicle_make=policy.vehicle_make,
                    vehicle_model=policy.vehicle_model,
                    vehicle_year=policy.vehicle_year,
                    vehicle_registration=policy.vehicle_registration,
                    allow_customer_confirmed_policy_demo=(
                        self._allow_customer_confirmed_policy_demo
                    ),
                    insurer_flags=insurer_flags,
                    insurer_clearance_reason=insurer_clearance_reason,
                    insurer_reference_id=insurer_reference_id,
                    insured_declared_value=insured_declared_value,
                    add_ons=add_ons,
                )
        except SQLAlchemyError as error:
            raise AgentExecutionError(
                "policy_lookup_unavailable",
                "Policy data could not be retrieved.",
                retryable=True,
            ) from error

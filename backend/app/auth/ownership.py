from dataclasses import dataclass, field
from typing import Any, Protocol

from fastapi import Request

from app.auth.schemas import ConfirmedPolicyFacts


class PolicyOwnershipVerificationUnavailableError(Exception):
    def __init__(
        self,
        message: str = (
            "Policy registration is paused until independent policy ownership "
            "verification is configured."
        ),
    ) -> None:
        super().__init__(message)
        self.message = message


class PolicyOwnershipVerificationRejectedError(Exception):
    def __init__(
        self,
        message: str = "Policy ownership could not be independently verified.",
        *,
        code: str = "ownership_mismatch",
        status_code: int = 403,
        mismatch_fields: tuple[str, ...] = (),
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.mismatch_fields = mismatch_fields


@dataclass(frozen=True)
class InsurerVerificationResult:
    verified: bool
    rejection_code: str | None = None
    rejection_reason: str | None = None
    mismatch_fields: tuple[str, ...] = ()
    insurer_reference_id: str | None = None
    authoritative_policy: dict[str, Any] | None = None


@dataclass(frozen=True)
class ClaimClearanceResult:
    eligible: bool
    verification_status: str
    rejection_code: str | None = None
    rejection_reason: str | None = None
    flags: tuple[str, ...] = field(default_factory=tuple)
    insurer_reference_id: str | None = None
    authoritative_policy: dict[str, Any] | None = None


class PolicyOwnershipVerifier(Protocol):
    async def verify_policy_ownership(
        self,
        *,
        registrant_email: str,
        confirmed_policy: ConfirmedPolicyFacts,
    ) -> bool: ...


class InsurerPolicyVerifier(PolicyOwnershipVerifier, Protocol):
    async def verify_policy(
        self,
        *,
        registrant_email: str,
        confirmed_policy: ConfirmedPolicyFacts,
    ) -> InsurerVerificationResult: ...

    async def check_claim_clearance(
        self,
        *,
        policy_number: str,
        incident_date: str | None,
        vehicle_registration: str | None = None,
    ) -> ClaimClearanceResult: ...

    async def aclose(self) -> None: ...


def get_policy_ownership_verifier(request: Request) -> PolicyOwnershipVerifier | None:
    return getattr(request.app.state, "policy_ownership_verifier", None)


def allow_customer_confirmed_policy_demo(request: Request) -> bool:
    return bool(
        getattr(request.app.state, "allow_customer_confirmed_policy_demo", False)
    )

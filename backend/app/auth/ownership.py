from typing import Protocol

from fastapi import Request

from app.auth.schemas import ConfirmedPolicyFacts


class PolicyOwnershipVerificationUnavailableError(Exception):
    pass


class PolicyOwnershipVerificationRejectedError(Exception):
    pass


class PolicyOwnershipVerifier(Protocol):
    async def verify_policy_ownership(
        self,
        *,
        registrant_email: str,
        confirmed_policy: ConfirmedPolicyFacts,
    ) -> bool: ...


def get_policy_ownership_verifier(request: Request) -> PolicyOwnershipVerifier | None:
    return getattr(request.app.state, "policy_ownership_verifier", None)


def allow_customer_confirmed_policy_demo(request: Request) -> bool:
    return bool(
        getattr(request.app.state, "allow_customer_confirmed_policy_demo", False)
    )

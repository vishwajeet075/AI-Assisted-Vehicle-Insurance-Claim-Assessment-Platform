from __future__ import annotations

import asyncio
from typing import Any

import httpx

from app.auth.ownership import (
    ClaimClearanceResult,
    InsurerVerificationResult,
    PolicyOwnershipVerificationRejectedError,
    PolicyOwnershipVerificationUnavailableError,
)
from app.auth.schemas import ConfirmedPolicyFacts


class HttpInsurerPolicyVerifier:
    """HTTP adapter that verifies policies against an external Insurer Registry API."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str | None = None,
        timeout_seconds: float = 90.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._owns_client = client is None
        headers: dict[str, str] = {}
        if api_key:
            headers["X-Insurer-Key"] = api_key
        self._client = client or httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            timeout=timeout_seconds,
            headers=headers,
        )

    async def _post_with_cold_start_retry(
        self,
        path: str,
        payload: dict[str, Any],
    ) -> httpx.Response:
        """Retry once on transient 502/503/504 or transport errors (e.g. Render cold starts)."""
        for attempt in range(2):
            try:
                response = await self._client.post(path, json=payload)
            except httpx.HTTPError:
                if attempt == 0:
                    await asyncio.sleep(3.0)
                    continue
                raise
            if response.status_code in {502, 503, 504} and attempt == 0:
                await asyncio.sleep(3.0)
                continue
            return response
        raise AssertionError("unreachable")

    async def warm_up(self) -> None:
        """Best-effort background ping to wake sleeping insurer-service instances."""
        try:
            await self._client.get("/health")
        except httpx.HTTPError:
            pass

    async def verify_policy(
        self,
        *,
        registrant_email: str,
        confirmed_policy: ConfirmedPolicyFacts,
    ) -> InsurerVerificationResult:
        payload = {
            "policy_number": confirmed_policy.policy_number,
            "registrant_email": registrant_email,
            "insurer_name": confirmed_policy.insurer_name,
            "insured_name": confirmed_policy.insured_name,
            "vehicle_registration": confirmed_policy.vehicle_registration,
            "vehicle_make": confirmed_policy.vehicle_make,
            "vehicle_model": confirmed_policy.vehicle_model,
            "vehicle_year": confirmed_policy.vehicle_year,
            "status": confirmed_policy.status,
            "coverage_type": confirmed_policy.coverage_type,
            "start_date": confirmed_policy.start_date,
            "end_date": confirmed_policy.end_date,
            "coverage_limit": confirmed_policy.coverage_limit,
            "deductible": confirmed_policy.deductible,
            "zero_depreciation": confirmed_policy.zero_depreciation,
        }
        try:
            response = await self._post_with_cold_start_retry("/api/v1/policies/verify", payload)
        except httpx.HTTPError as error:
            raise PolicyOwnershipVerificationUnavailableError(
                "The external insurer verification service could not be reached."
            ) from error

        if response.status_code >= 500 or response.status_code in {401, 403}:
            raise PolicyOwnershipVerificationUnavailableError(
                "The external insurer verification service rejected or failed "
                "the verification request."
            )
        if response.status_code != 200:
            raise PolicyOwnershipVerificationUnavailableError(
                f"Unexpected response ({response.status_code}) from insurer verification service."
            )

        data: dict[str, Any] = response.json()
        return InsurerVerificationResult(
            verified=bool(data.get("verified")),
            rejection_code=data.get("rejection_code"),
            rejection_reason=data.get("rejection_reason"),
            mismatch_fields=tuple(data.get("mismatch_fields") or ()),
            insurer_reference_id=data.get("insurer_reference_id"),
            authoritative_policy=data.get("authoritative_policy"),
        )

    async def verify_policy_ownership(
        self,
        *,
        registrant_email: str,
        confirmed_policy: ConfirmedPolicyFacts,
    ) -> bool:
        result = await self.verify_policy(
            registrant_email=registrant_email,
            confirmed_policy=confirmed_policy,
        )
        if not result.verified:
            code = result.rejection_code or "ownership_mismatch"
            status_code = 403 if code == "ownership_mismatch" else 422
            raise PolicyOwnershipVerificationRejectedError(
                result.rejection_reason
                or "Policy could not be verified with the issuing insurer.",
                code=code,
                status_code=status_code,
                mismatch_fields=result.mismatch_fields,
            )
        return True

    async def check_claim_clearance(
        self,
        *,
        policy_number: str,
        incident_date: str | None,
        vehicle_registration: str | None = None,
    ) -> ClaimClearanceResult:
        payload = {
            "policy_number": policy_number,
            "incident_date": incident_date,
            "vehicle_registration": vehicle_registration,
        }
        try:
            response = await self._post_with_cold_start_retry(
                "/api/v1/policies/claim-clearance", payload
            )
        except httpx.HTTPError as error:
            raise PolicyOwnershipVerificationUnavailableError(
                "The external insurer claim-clearance service could not be reached."
            ) from error

        if response.status_code != 200:
            raise PolicyOwnershipVerificationUnavailableError(
                f"Unexpected response ({response.status_code}) from insurer "
                "claim-clearance service."
            )

        data: dict[str, Any] = response.json()
        return ClaimClearanceResult(
            eligible=bool(data.get("eligible")),
            verification_status=str(data.get("verification_status") or "unverified"),
            rejection_code=data.get("rejection_code"),
            rejection_reason=data.get("rejection_reason"),
            flags=tuple(data.get("flags") or ()),
            insurer_reference_id=data.get("insurer_reference_id"),
            authoritative_policy=data.get("authoritative_policy"),
        )

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

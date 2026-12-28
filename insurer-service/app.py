from __future__ import annotations

import json
import os
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Any
from uuid import uuid4

from db import DB_PATH, get_connection, init_and_seed_db, normalize_reg, row_to_dict
from fastapi import Depends, FastAPI, Header, HTTPException, status
from schemas import (
    AuthoritativePolicyFacts,
    CancelPolicyRequest,
    ClaimClearanceRequest,
    ClaimClearanceResponse,
    IssuePolicyRequest,
    VerifyPolicyRequest,
    VerifyPolicyResponse,
)

DEFAULT_API_KEY = "dev-insurer-gateway-key"
OWN_DAMAGE_COVERAGES = {
    "comprehensive",
    "comprehensivepackage",
    "package",
    "packagepolicy",
    "owndamage",
    "standaloneowndamage",
}


def _norm_token(value: str | None) -> str:
    if not value:
        return ""
    return "".join(ch.casefold() for ch in value if ch.isalnum())


def _norm_make(value: str | None) -> str:
    token = _norm_token(value)
    return {"maruti": "marutisuzuki", "tatamotors": "tata"}.get(token, token)


def _norm_coverage(value: str | None) -> str:
    return _norm_token(value)


def _authoritative_facts(record: dict[str, Any]) -> AuthoritativePolicyFacts:
    return AuthoritativePolicyFacts(
        policy_number=record["policy_number"],
        insurer_code=record["insurer_code"],
        insurer_name=record["insurer_name"],
        insured_name=record["insured_name"],
        vehicle_registration=record["vehicle_registration"],
        vehicle_make=record["vehicle_make"],
        vehicle_model=record["vehicle_model"],
        vehicle_variant=record.get("vehicle_variant"),
        vehicle_year=record["vehicle_year"],
        fuel_type=record.get("fuel_type"),
        status=record["status"],
        premium_status=record["premium_status"],
        coverage_type=record["coverage_type"],
        start_date=record["start_date"],
        end_date=record["end_date"],
        cancelled_at=record.get("cancelled_at"),
        coverage_limit=record["coverage_limit"],
        deductible=record["deductible"],
        zero_depreciation=record["zero_depreciation"],
        insured_declared_value=record.get("insured_declared_value"),
        ncb_percentage=record.get("ncb_percentage"),
        add_ons=record.get("add_ons", []),
        total_loss_settled=record["total_loss_settled"],
        prior_insurer_claims=record.get("prior_insurer_claims", 0),
    )


def verify_api_key(x_insurer_key: str | None = Header(default=None)) -> None:
    expected = os.environ.get("INSURER_API_KEY", DEFAULT_API_KEY)
    if expected and x_insurer_key != expected:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-Insurer-Key credential.",
        )


def create_insurer_app(db_path: Path = DB_PATH) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        init_and_seed_db(db_path)
        yield

    application = FastAPI(
        title="Claimwise & Apex Demo Insurer Verification Gateway",
        version="1.0.0",
        lifespan=lifespan,
    )
    application.state.db_path = db_path

    @application.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "demo-insurer-gateway"}

    @application.get("/api/v1/policies", dependencies=[Depends(verify_api_key)])
    def list_policies(policy_status: str | None = None) -> list[dict[str, Any]]:
        with get_connection(application.state.db_path) as conn:
            if policy_status:
                rows = conn.execute(
                    "SELECT * FROM insurer_policies WHERE lower(status) = lower(?) ORDER BY policy_number",
                    (policy_status,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM insurer_policies ORDER BY policy_number"
                ).fetchall()
        return [row_to_dict(row) for row in rows]

    @application.post("/api/v1/policies/issue", dependencies=[Depends(verify_api_key)], status_code=201)
    def issue_policy(payload: IssuePolicyRequest) -> dict[str, Any]:
        policy_number = payload.policy_number.strip().upper()
        with get_connection(application.state.db_path) as conn:
            conn.execute(
                """
                INSERT INTO insurer_policies (
                    policy_number, insurer_code, insurer_name, insured_name, holder_email,
                    vehicle_registration, vehicle_make, vehicle_model, vehicle_variant,
                    vehicle_year, fuel_type, status, premium_status, coverage_type,
                    start_date, end_date, cancelled_at, coverage_limit, deductible,
                    zero_depreciation, insured_declared_value, ncb_percentage,
                    add_ons_json, total_loss_settled, prior_insurer_claims, notes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(policy_number) DO UPDATE SET
                    insurer_code = excluded.insurer_code,
                    insurer_name = excluded.insurer_name,
                    insured_name = excluded.insured_name,
                    holder_email = excluded.holder_email,
                    vehicle_registration = excluded.vehicle_registration,
                    vehicle_make = excluded.vehicle_make,
                    vehicle_model = excluded.vehicle_model,
                    vehicle_variant = excluded.vehicle_variant,
                    vehicle_year = excluded.vehicle_year,
                    fuel_type = excluded.fuel_type,
                    status = excluded.status,
                    premium_status = excluded.premium_status,
                    coverage_type = excluded.coverage_type,
                    start_date = excluded.start_date,
                    end_date = excluded.end_date,
                    cancelled_at = excluded.cancelled_at,
                    coverage_limit = excluded.coverage_limit,
                    deductible = excluded.deductible,
                    zero_depreciation = excluded.zero_depreciation,
                    insured_declared_value = excluded.insured_declared_value,
                    ncb_percentage = excluded.ncb_percentage,
                    add_ons_json = excluded.add_ons_json,
                    total_loss_settled = excluded.total_loss_settled,
                    prior_insurer_claims = excluded.prior_insurer_claims,
                    notes = excluded.notes
                """,
                (
                    policy_number,
                    payload.insurer_code,
                    payload.insurer_name,
                    payload.insured_name,
                    payload.holder_email,
                    normalize_reg(payload.vehicle_registration),
                    payload.vehicle_make,
                    payload.vehicle_model,
                    payload.vehicle_variant,
                    payload.vehicle_year,
                    payload.fuel_type,
                    payload.status.strip().casefold(),
                    payload.premium_status.strip().casefold(),
                    payload.coverage_type.strip().casefold(),
                    payload.start_date,
                    payload.end_date,
                    payload.cancelled_at,
                    payload.coverage_limit,
                    payload.deductible,
                    int(payload.zero_depreciation),
                    payload.insured_declared_value,
                    payload.ncb_percentage,
                    json.dumps(payload.add_ons),
                    int(payload.total_loss_settled),
                    payload.prior_insurer_claims,
                    payload.notes,
                ),
            )
            conn.commit()
            row = conn.execute(
                "SELECT * FROM insurer_policies WHERE policy_number = ?",
                (policy_number,),
            ).fetchone()
        assert row is not None
        return row_to_dict(row)

    @application.post("/api/v1/policies/{policy_number}/cancel", dependencies=[Depends(verify_api_key)])
    def cancel_policy(policy_number: str, payload: CancelPolicyRequest) -> dict[str, Any]:
        normalized = policy_number.strip().upper()
        cancel_date = payload.cancelled_at or date.today().isoformat()
        with get_connection(application.state.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM insurer_policies WHERE policy_number = ?",
                (normalized,),
            ).fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail="Policy not found.")
            conn.execute(
                "UPDATE insurer_policies SET status = 'cancelled', cancelled_at = ?, notes = ? WHERE policy_number = ?",
                (cancel_date, payload.reason, normalized),
            )
            conn.commit()
            updated = conn.execute(
                "SELECT * FROM insurer_policies WHERE policy_number = ?",
                (normalized,),
            ).fetchone()
        assert updated is not None
        return row_to_dict(updated)

    @application.post("/api/v1/policies/verify", response_model=VerifyPolicyResponse, dependencies=[Depends(verify_api_key)])
    def verify_policy(payload: VerifyPolicyRequest) -> VerifyPolicyResponse:
        normalized_number = payload.policy_number.strip().upper()
        with get_connection(application.state.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM insurer_policies WHERE policy_number = ?",
                (normalized_number,),
            ).fetchone()

        if row is None:
            return VerifyPolicyResponse(
                verified=False,
                rejection_code="policy_not_found",
                rejection_reason=(
                    f"Policy '{normalized_number}' does not exist in the insurer registry. "
                    "Only active policies issued by a connected insurer can be registered."
                ),
            )

        record = row_to_dict(row)
        auth_facts = _authoritative_facts(record)
        insurer = record["insurer_name"]
        ref_id = f"INS-{record['insurer_code']}-{uuid4().hex[:10].upper()}"

        # 1. Policyholder ownership verification
        holder_email = (record.get("holder_email") or "").strip()
        if holder_email and holder_email.casefold() != payload.registrant_email.strip().casefold():
            return VerifyPolicyResponse(
                verified=False,
                rejection_code="ownership_mismatch",
                rejection_reason=(
                    f"{insurer} rejected registration: account email does not match the "
                    "policyholder email on file."
                ),
                mismatch_fields=["registrant_email"],
                insurer_reference_id=ref_id,
            )
        if (
            payload.insured_name
            and record.get("insured_name")
            and _norm_token(payload.insured_name) != _norm_token(record["insured_name"])
        ):
            return VerifyPolicyResponse(
                verified=False,
                rejection_code="ownership_mismatch",
                rejection_reason=(
                    f"{insurer} rejected registration: policyholder name '{payload.insured_name}' "
                    f"does not match insurer record '{record['insured_name']}'."
                ),
                mismatch_fields=["insured_name"],
                insurer_reference_id=ref_id,
            )

        # 2. Policy lifecycle & premium realization checks
        rec_status = record["status"].strip().casefold()
        if rec_status == "total_loss_closed" or record["total_loss_settled"]:
            return VerifyPolicyResponse(
                verified=False,
                rejection_code="policy_total_loss_closed",
                rejection_reason=f"{insurer} reports this vehicle was already closed under a total-loss settlement.",
                insurer_reference_id=ref_id,
            )
        if rec_status == "64vb_void" or record["premium_status"].strip().casefold() != "paid":
            return VerifyPolicyResponse(
                verified=False,
                rejection_code="premium_unpaid_void",
                rejection_reason=(
                    f"{insurer} reports policy '{normalized_number}' is void due to unrealized "
                    f"premium ({record['premium_status']})."
                ),
                insurer_reference_id=ref_id,
            )
        if rec_status == "cancelled":
            cancelled_note = f" on {record['cancelled_at']}" if record.get("cancelled_at") else ""
            return VerifyPolicyResponse(
                verified=False,
                rejection_code="policy_cancelled",
                rejection_reason=f"{insurer} reports policy '{normalized_number}' was cancelled{cancelled_note}.",
                insurer_reference_id=ref_id,
            )
        if rec_status == "lapsed":
            return VerifyPolicyResponse(
                verified=False,
                rejection_code="policy_lapsed",
                rejection_reason=f"{insurer} reports policy '{normalized_number}' has lapsed.",
                insurer_reference_id=ref_id,
            )
        if rec_status == "expired" or date.fromisoformat(record["end_date"]) < date.today():
            return VerifyPolicyResponse(
                verified=False,
                rejection_code="policy_expired",
                rejection_reason=(
                    f"{insurer} reports policy '{normalized_number}' expired on {record['end_date']}."
                ),
                insurer_reference_id=ref_id,
            )
        if rec_status != "active":
            return VerifyPolicyResponse(
                verified=False,
                rejection_code="policy_not_active",
                rejection_reason=f"{insurer} reports policy status is '{record['status']}' (must be active).",
                insurer_reference_id=ref_id,
            )

        # 3. Own-damage coverage check
        if _norm_coverage(record["coverage_type"]) not in OWN_DAMAGE_COVERAGES:
            return VerifyPolicyResponse(
                verified=False,
                rejection_code="third_party_only_coverage",
                rejection_reason=(
                    f"{insurer} reports policy '{normalized_number}' is '{record['coverage_type']}', "
                    "which does not cover own-vehicle damage claims."
                ),
                insurer_reference_id=ref_id,
            )

        # 4. Vehicle identity match
        vehicle_mismatches: list[str] = []
        if normalize_reg(payload.vehicle_registration) != normalize_reg(record["vehicle_registration"]):
            vehicle_mismatches.append("vehicle_registration")
        if _norm_make(payload.vehicle_make) != _norm_make(record["vehicle_make"]):
            vehicle_mismatches.append("vehicle_make")
        if _norm_token(payload.vehicle_model) != _norm_token(record["vehicle_model"]):
            vehicle_mismatches.append("vehicle_model")
        if int(payload.vehicle_year) != int(record["vehicle_year"]):
            vehicle_mismatches.append("vehicle_year")
        if vehicle_mismatches:
            return VerifyPolicyResponse(
                verified=False,
                rejection_code="vehicle_mismatch",
                rejection_reason=(
                    f"{insurer} vehicle mismatch on {', '.join(vehicle_mismatches)}. "
                    f"Insurer record covers {record['vehicle_year']} {record['vehicle_make']} "
                    f"{record['vehicle_model']} ({record['vehicle_registration']})."
                ),
                mismatch_fields=vehicle_mismatches,
                insurer_reference_id=ref_id,
            )

        # 5. Tamper / term drift check against uploaded PDF / confirmation
        tampered_fields: list[str] = []
        if _norm_coverage(payload.coverage_type) != _norm_coverage(record["coverage_type"]):
            tampered_fields.append("coverage_type")
        if payload.start_date != record["start_date"]:
            tampered_fields.append("start_date")
        if payload.end_date != record["end_date"]:
            tampered_fields.append("end_date")
        if abs(float(payload.coverage_limit) - float(record["coverage_limit"])) > 0.01:
            tampered_fields.append("coverage_limit")
        if abs(float(payload.deductible) - float(record["deductible"])) > 0.01:
            tampered_fields.append("deductible")
        if bool(payload.zero_depreciation) != bool(record["zero_depreciation"]):
            tampered_fields.append("zero_depreciation")
        if payload.status.strip().casefold() != rec_status:
            tampered_fields.append("status")

        if tampered_fields:
            return VerifyPolicyResponse(
                verified=False,
                rejection_code="policy_pdf_tampered",
                rejection_reason=(
                    f"{insurer} rejected confirmation: submitted terms do not match official "
                    f"insurer record ({', '.join(tampered_fields)})."
                ),
                mismatch_fields=tampered_fields,
                insurer_reference_id=ref_id,
            )

        return VerifyPolicyResponse(
            verified=True,
            insurer_reference_id=ref_id,
            authoritative_policy=auth_facts,
        )

    @application.post(
        "/api/v1/policies/claim-clearance",
        response_model=ClaimClearanceResponse,
        dependencies=[Depends(verify_api_key)],
    )
    def claim_clearance(payload: ClaimClearanceRequest) -> ClaimClearanceResponse:
        normalized_number = payload.policy_number.strip().upper()
        with get_connection(application.state.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM insurer_policies WHERE policy_number = ?",
                (normalized_number,),
            ).fetchone()

        if row is None:
            return ClaimClearanceResponse(
                eligible=False,
                verification_status="unverified",
                rejection_code="insurer_policy_not_found",
                rejection_reason=f"Policy '{normalized_number}' was not found in the insurer registry.",
                flags=["insurer_policy_not_found"],
            )

        record = row_to_dict(row)
        auth_facts = _authoritative_facts(record)
        insurer = record["insurer_name"]
        ref_id = f"CLR-{record['insurer_code']}-{uuid4().hex[:10].upper()}"
        flags: list[str] = []

        rec_status = record["status"].strip().casefold()
        if record["total_loss_settled"] or rec_status == "total_loss_closed":
            flags.append("insurer_total_loss_closed")
        if record["premium_status"].strip().casefold() != "paid" or rec_status == "64vb_void":
            flags.append("insurer_premium_unpaid_void")
        if rec_status == "cancelled":
            cancelled_at = record.get("cancelled_at")
            if not cancelled_at or not payload.incident_date or payload.incident_date >= cancelled_at:
                flags.append("insurer_policy_cancelled")
        elif rec_status != "active":
            flags.append("insurer_policy_not_active")

        if _norm_coverage(record["coverage_type"]) not in OWN_DAMAGE_COVERAGES:
            flags.append("own_damage_coverage_unconfirmed")

        if payload.incident_date is None:
            flags.append("incident_date_missing")
        else:
            if not (record["start_date"] <= payload.incident_date <= record["end_date"]):
                flags.append("incident_outside_policy_period")

        if payload.vehicle_registration and normalize_reg(payload.vehicle_registration) != normalize_reg(
            record["vehicle_registration"]
        ):
            flags.append("insurer_vehicle_registration_mismatch")

        rejection_reason = (
            f"{insurer} flagged live policy clearance issues: {', '.join(flags)}."
            if flags
            else None
        )
        return ClaimClearanceResponse(
            eligible=not flags,
            verification_status="independently_verified",
            rejection_code=flags[0] if flags else None,
            rejection_reason=rejection_reason,
            flags=flags,
            insurer_reference_id=ref_id,
            authoritative_policy=auth_facts,
        )

    return application


app = create_insurer_app()

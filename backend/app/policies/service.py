import hashlib
from datetime import date
from decimal import Decimal

from fastapi import UploadFile
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.ownership import (
    PolicyOwnershipVerificationRejectedError,
    PolicyOwnershipVerificationUnavailableError,
    PolicyOwnershipVerifier,
)
from app.auth.policy_extraction import (
    MAX_POLICY_PDF_BYTES,
    PROMPT_VERSION,
    PolicyExtractionError,
    PolicyPDFExtractor,
    validate_policy_pdf,
)
from app.auth.schemas import ConfirmedPolicyFacts, PolicyExtractionResponse
from app.db.models import Policy, PolicyDocument, User
from app.evidence.storage import LocalEvidenceStorage
from app.policies.fixtures import DEMO_VEHICLES
from app.policies.verification import (
    CUSTOMER_CONFIRMED_POLICY_STATUS,
    INDEPENDENTLY_VERIFIED_POLICY_STATUS,
)


class PolicyConfirmationError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class PolicyAlreadyRegisteredError(Exception):
    pass


class OverlappingActivePolicyError(Exception):
    pass


def normalize_registration(value: str) -> str:
    return value.replace(" ", "").strip().upper()


async def extract_policy_document_record(
    *,
    file: UploadFile,
    session: AsyncSession,
    storage: LocalEvidenceStorage,
    extractor: PolicyPDFExtractor,
    model_name: str,
) -> PolicyExtractionResponse:
    content = await file.read(MAX_POLICY_PDF_BYTES + 1)
    sha256 = hashlib.sha256(content).hexdigest()
    page_count = validate_policy_pdf(content)
    object_key = await storage.store_policy_document(content, ".pdf")

    try:
        facts = await extractor.extract(content)
        extracted_json = facts.model_dump(mode="json")
        document = PolicyDocument(
            original_filename=file.filename or "policy.pdf",
            mime_type="application/pdf",
            sha256=sha256,
            size_bytes=len(content),
            object_key=object_key,
            page_count=page_count,
            parse_status="succeeded",
            extraction_status="succeeded",
            extraction_confidence=None,
            extraction_method=extractor.extraction_method,
            model_name=model_name,
            prompt_version=PROMPT_VERSION,
            extracted_json=extracted_json,
        )
        session.add(document)
        await session.commit()
        await session.refresh(document)
    except PolicyExtractionError as error:
        document = PolicyDocument(
            original_filename=file.filename or "policy.pdf",
            mime_type="application/pdf",
            sha256=sha256,
            size_bytes=len(content),
            object_key=object_key,
            page_count=page_count,
            parse_status="succeeded",
            extraction_status="failed",
            extraction_method=extractor.extraction_method,
            model_name=model_name,
            prompt_version=PROMPT_VERSION,
            error_code=error.code,
        )
        session.add(document)
        await session.commit()
        await session.refresh(document)
        raise

    missing_fields = [
        field
        for field, value in {
            "policy_number": facts.policy_number,
            "vehicle_registration": facts.vehicle_registration,
            "vehicle_make": facts.vehicle_make,
            "vehicle_model": facts.vehicle_model,
            "vehicle_year": facts.vehicle_year,
            "status": facts.status,
            "coverage_type": facts.coverage_type,
            "start_date": facts.start_date,
            "end_date": facts.end_date,
            "coverage_limit": facts.coverage_limit,
            "deductible": facts.deductible,
        }.items()
        if value is None
    ]
    supported_vehicle = (
        any(
            str(facts.vehicle_make).casefold() == str(vehicle["vehicle_make"]).casefold()
            and str(facts.vehicle_model).casefold() == str(vehicle["vehicle_model"]).casefold()
            and facts.vehicle_year == int(vehicle["vehicle_year"])
            for vehicle in DEMO_VEHICLES
        )
        if facts.vehicle_make and facts.vehicle_model and facts.vehicle_year
        else False
    )
    warnings: list[str] = []
    if missing_fields:
        warnings.append("Some required policy fields could not be extracted.")
    if not supported_vehicle:
        warnings.append("The vehicle is outside the supported demo catalog.")

    return PolicyExtractionResponse(
        document_id=document.id,
        parse_status=document.parse_status,
        extraction_status=document.extraction_status,
        extraction_method=document.extraction_method or "text",
        confidence=None,
        supported_vehicle=supported_vehicle,
        extracted_policy=facts,
        missing_fields=missing_fields,
        warnings=warnings,
    )


async def prepare_confirmed_policy(
    *,
    session: AsyncSession,
    registrant_email: str,
    policy_document_id: int,
    confirmed_policy: ConfirmedPolicyFacts,
    policy_ownership_verifier: PolicyOwnershipVerifier | None,
    allow_customer_confirmed_policy_demo: bool,
    customer_id: int | None = None,
) -> tuple[PolicyDocument, Policy]:
    if policy_ownership_verifier is None and not allow_customer_confirmed_policy_demo:
        raise PolicyOwnershipVerificationUnavailableError

    document_result = await session.execute(
        select(PolicyDocument).where(
            PolicyDocument.id == policy_document_id,
            PolicyDocument.extraction_status == "succeeded",
        )
    )
    document = document_result.scalar_one_or_none()
    if document is None or document.customer_id is not None:
        raise PolicyConfirmationError(
            "policy_document_not_ready",
            "The uploaded policy document could not be confirmed.",
        )

    extracted = document.extracted_json or {}
    normalized_confirmed = confirmed_policy.model_dump(mode="json")

    comparison_fields = (
        "policy_number",
        "vehicle_registration",
        "vehicle_make",
        "vehicle_model",
        "vehicle_year",
        "coverage_type",
        "coverage_limit",
        "deductible",
        "zero_depreciation",
        "start_date",
        "end_date",
    )
    required_extracted_fields = (
        "policy_number",
        "vehicle_registration",
        "vehicle_make",
        "vehicle_model",
        "vehicle_year",
        "coverage_type",
        "coverage_limit",
        "deductible",
        "start_date",
        "end_date",
    )
    missing_extracted_fields = [
        field for field in required_extracted_fields if extracted.get(field) is None
    ]
    if missing_extracted_fields:
        raise PolicyConfirmationError(
            "policy_extraction_incomplete",
            "Required policy details are missing; upload a clearer policy or contact support.",
        )
    for field in comparison_fields:
        extracted_value = extracted.get(field)
        confirmed_value = normalized_confirmed.get(field)
        if extracted_value is None:
            continue
        if isinstance(extracted_value, str):
            extracted_value = extracted_value.strip()
        if isinstance(confirmed_value, str):
            confirmed_value = confirmed_value.strip()
        if field == "vehicle_registration":
            extracted_value = normalize_registration(str(extracted_value))
            confirmed_value = normalize_registration(str(confirmed_value))
        if extracted_value != confirmed_value:
            raise PolicyConfirmationError(
                "policy_confirmation_mismatch",
                f"Confirmed policy field '{field}' does not match the extracted PDF.",
            )

    supported = any(
        (
            str(normalized_confirmed["vehicle_make"]).casefold()
            == str(vehicle["vehicle_make"]).casefold()
            and str(normalized_confirmed["vehicle_model"]).casefold()
            == str(vehicle["vehicle_model"]).casefold()
            and int(normalized_confirmed["vehicle_year"]) == int(vehicle["vehicle_year"])
        )
        for vehicle in DEMO_VEHICLES
    )
    if not supported:
        raise PolicyConfirmationError(
            "unsupported_policy_vehicle",
            "This vehicle is outside the supported demo catalog.",
        )

    normalized_policy_number = normalized_confirmed["policy_number"].strip().upper()
    existing_policy = await session.scalar(
        select(Policy).where(Policy.policy_number == normalized_policy_number)
    )
    if existing_policy is not None:
        raise PolicyAlreadyRegisteredError

    normalized_reg = normalize_registration(normalized_confirmed["vehicle_registration"])
    normalized_status = normalized_confirmed["status"].strip().casefold()
    start_date_val = date.fromisoformat(normalized_confirmed["start_date"])
    end_date_val = date.fromisoformat(normalized_confirmed["end_date"])
    if end_date_val < start_date_val:
        raise PolicyConfirmationError(
            "invalid_policy_dates",
            "Policy end date cannot precede its start date.",
        )

    if customer_id is not None and normalized_status == "active":
        same_customer_policies = (
            await session.scalars(
                select(Policy).where(
                    Policy.customer_id == customer_id,
                    Policy.status == "active",
                )
            )
        ).all()
        for existing in same_customer_policies:
            if (
                normalize_registration(existing.vehicle_registration) == normalized_reg
                and existing.start_date <= end_date_val
                and existing.end_date >= start_date_val
            ):
                raise OverlappingActivePolicyError

    verification_status = CUSTOMER_CONFIRMED_POLICY_STATUS
    authoritative: dict[str, object] | None = None
    if policy_ownership_verifier is not None:
        verify_rich = getattr(policy_ownership_verifier, "verify_policy", None)
        if callable(verify_rich):
            verification = await verify_rich(
                registrant_email=registrant_email,
                confirmed_policy=confirmed_policy,
            )
            if not verification.verified:
                rejection_code = verification.rejection_code or "ownership_mismatch"
                raise PolicyOwnershipVerificationRejectedError(
                    verification.rejection_reason
                    or "Policy could not be verified with the issuing insurer.",
                    code=rejection_code,
                    status_code=403 if rejection_code == "ownership_mismatch" else 422,
                    mismatch_fields=verification.mismatch_fields,
                )
            authoritative = verification.authoritative_policy
        else:
            if not await policy_ownership_verifier.verify_policy_ownership(
                registrant_email=registrant_email,
                confirmed_policy=confirmed_policy,
            ):
                raise PolicyOwnershipVerificationRejectedError
        verification_status = INDEPENDENTLY_VERIFIED_POLICY_STATUS

    insurer_name = (
        str(authoritative["insurer_name"])
        if authoritative and authoritative.get("insurer_name")
        else normalized_confirmed.get("insurer_name")
    )
    insured_name = (
        str(authoritative["insured_name"])
        if authoritative and authoritative.get("insured_name")
        else normalized_confirmed.get("insured_name")
    )
    variant = (
        str(authoritative["vehicle_variant"])
        if authoritative and authoritative.get("vehicle_variant")
        else normalized_confirmed.get("vehicle_variant")
    )
    fuel_type = (
        str(authoritative["fuel_type"])
        if authoritative and authoritative.get("fuel_type")
        else normalized_confirmed.get("fuel_type")
    )
    raw_idv = (
        authoritative.get("insured_declared_value")
        if authoritative and authoritative.get("insured_declared_value") is not None
        else normalized_confirmed.get("insured_declared_value")
    )
    raw_ncb = (
        authoritative.get("ncb_percentage")
        if authoritative and authoritative.get("ncb_percentage") is not None
        else normalized_confirmed.get("ncb_percentage")
    )
    raw_add_ons = (
        authoritative.get("add_ons")
        if authoritative and authoritative.get("add_ons") is not None
        else normalized_confirmed.get("add_ons", [])
    )

    policy = Policy(
        customer_id=customer_id or 0,
        policy_number=normalized_policy_number,
        vehicle_registration=normalized_reg,
        vehicle_make=normalized_confirmed["vehicle_make"].strip(),
        vehicle_model=normalized_confirmed["vehicle_model"].strip(),
        vehicle_year=int(normalized_confirmed["vehicle_year"]),
        status=normalized_status,
        coverage_type=normalized_confirmed["coverage_type"].strip().casefold(),
        start_date=start_date_val,
        end_date=end_date_val,
        coverage_limit=Decimal(str(normalized_confirmed["coverage_limit"])),
        deductible=Decimal(str(normalized_confirmed["deductible"])),
        zero_dep=bool(normalized_confirmed["zero_depreciation"]),
        insurer_name=insurer_name,
        insured_name=insured_name,
        variant=variant,
        fuel_type=fuel_type,
        insured_declared_value=(
            Decimal(str(raw_idv)) if raw_idv is not None else None
        ),
        ncb_percentage=(Decimal(str(raw_ncb)) if raw_ncb is not None else None),
        extras_json={"add_ons": list(raw_add_ons)},
        source_document_id=document.id,
        extraction_status="succeeded",
        extraction_confidence=document.extraction_confidence,
        verification_status=verification_status,
    )
    return document, policy


class PolicyService:
    def __init__(
        self,
        session: AsyncSession,
        policy_ownership_verifier: PolicyOwnershipVerifier | None = None,
        *,
        allow_customer_confirmed_policy_demo: bool = False,
    ) -> None:
        self._session = session
        self._policy_ownership_verifier = policy_ownership_verifier
        self._allow_customer_confirmed_policy_demo = allow_customer_confirmed_policy_demo

    async def add_policy_for_customer(
        self,
        *,
        customer: User,
        policy_document_id: int,
        confirmed_policy: ConfirmedPolicyFacts,
    ) -> Policy:
        document, policy = await prepare_confirmed_policy(
            session=self._session,
            registrant_email=customer.email,
            policy_document_id=policy_document_id,
            confirmed_policy=confirmed_policy,
            policy_ownership_verifier=self._policy_ownership_verifier,
            allow_customer_confirmed_policy_demo=self._allow_customer_confirmed_policy_demo,
            customer_id=customer.id,
        )
        document.customer_id = customer.id
        policy.customer_id = customer.id
        self._session.add(policy)
        try:
            await self._session.commit()
        except IntegrityError as error:
            await self._session.rollback()
            existing = await self._session.scalar(
                select(Policy).where(Policy.policy_number == policy.policy_number)
            )
            if existing is not None:
                raise PolicyAlreadyRegisteredError from error
            raise
        await self._session.refresh(policy)
        return policy

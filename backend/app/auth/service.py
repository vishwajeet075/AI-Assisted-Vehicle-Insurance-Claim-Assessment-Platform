from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.ownership import (
    PolicyOwnershipVerificationRejectedError,
    PolicyOwnershipVerificationUnavailableError,
    PolicyOwnershipVerifier,
)
from app.auth.passwords import hash_password, verify_password
from app.auth.roles import Role
from app.auth.schemas import ConfirmedPolicyFacts
from app.db.models import Policy, PolicyDocument, User
from app.policies.fixtures import DEMO_VEHICLES
from app.policies.verification import (
    CUSTOMER_CONFIRMED_POLICY_STATUS,
    INDEPENDENTLY_VERIFIED_POLICY_STATUS,
)
from app.repositories.users import UserRepository


class EmailAlreadyRegisteredError(Exception):
    pass


class PolicyConfirmationError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class PolicyAlreadyRegisteredError(Exception):
    pass


class AuthService:
    def __init__(
        self,
        session: AsyncSession,
        policy_ownership_verifier: PolicyOwnershipVerifier | None = None,
        *,
        allow_customer_confirmed_policy_demo: bool = False,
    ) -> None:
        self._session = session
        self._users = UserRepository(session)
        self._policy_ownership_verifier = policy_ownership_verifier
        self._allow_customer_confirmed_policy_demo = allow_customer_confirmed_policy_demo

    async def register_customer(
        self,
        email: str,
        password: str,
        policy_document_id: int,
        confirmed_policy: ConfirmedPolicyFacts,
    ) -> User:
        if (
            self._policy_ownership_verifier is None
            and not self._allow_customer_confirmed_policy_demo
        ):
            raise PolicyOwnershipVerificationUnavailableError
        if await self._users.get_by_email(email) is not None:
            raise EmailAlreadyRegisteredError
        document_result = await self._session.execute(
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
                extracted_value = (
                    str(extracted_value).replace(" ", "").upper()
                    if extracted_value is not None
                    else None
                )
                confirmed_value = (
                    str(confirmed_value).replace(" ", "").upper()
                    if confirmed_value is not None
                    else None
                )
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
                and int(normalized_confirmed["vehicle_year"])
                == int(vehicle["vehicle_year"])
            )
            for vehicle in DEMO_VEHICLES
        )
        if not supported:
            raise PolicyConfirmationError(
                "unsupported_policy_vehicle",
                "This vehicle is outside the supported demo catalog.",
            )
        existing_policy = await self._session.scalar(
            select(Policy).where(
                Policy.policy_number == normalized_confirmed["policy_number"].strip().upper()
            )
        )
        if existing_policy is not None:
            raise PolicyAlreadyRegisteredError

        verification_status = CUSTOMER_CONFIRMED_POLICY_STATUS
        if self._policy_ownership_verifier is not None:
            if not await self._policy_ownership_verifier.verify_policy_ownership(
                registrant_email=email,
                confirmed_policy=confirmed_policy,
            ):
                raise PolicyOwnershipVerificationRejectedError
            verification_status = INDEPENDENTLY_VERIFIED_POLICY_STATUS

        user = User(
            email=email,
            password_hash=hash_password(password),
            role=Role.CUSTOMER.value,
            is_active=True,
        )
        self._session.add(user)
        try:
            await self._session.flush()
            document.customer_id = user.id
            self._session.add(
                Policy(
                    customer_id=user.id,
                    policy_number=normalized_confirmed["policy_number"].strip().upper(),
                    vehicle_registration=normalized_confirmed[
                        "vehicle_registration"
                    ].replace(" ", "").upper(),
                    vehicle_make=normalized_confirmed["vehicle_make"].strip(),
                    vehicle_model=normalized_confirmed["vehicle_model"].strip(),
                    vehicle_year=int(normalized_confirmed["vehicle_year"]),
                    status=normalized_confirmed["status"].strip().casefold(),
                    coverage_type=normalized_confirmed["coverage_type"].strip().casefold(),
                    start_date=date.fromisoformat(normalized_confirmed["start_date"]),
                    end_date=date.fromisoformat(normalized_confirmed["end_date"]),
                    coverage_limit=Decimal(str(normalized_confirmed["coverage_limit"])),
                    deductible=Decimal(str(normalized_confirmed["deductible"])),
                    zero_dep=bool(normalized_confirmed["zero_depreciation"]),
                    insurer_name=normalized_confirmed.get("insurer_name"),
                    insured_name=normalized_confirmed.get("insured_name"),
                    variant=normalized_confirmed.get("vehicle_variant"),
                    fuel_type=normalized_confirmed.get("fuel_type"),
                    insured_declared_value=(
                        Decimal(str(normalized_confirmed["insured_declared_value"]))
                        if normalized_confirmed.get("insured_declared_value") is not None
                        else None
                    ),
                    ncb_percentage=(
                        Decimal(str(normalized_confirmed["ncb_percentage"]))
                        if normalized_confirmed.get("ncb_percentage") is not None
                        else None
                    ),
                    extras_json={"add_ons": normalized_confirmed.get("add_ons", [])},
                    source_document_id=document.id,
                    extraction_status="succeeded",
                    extraction_confidence=document.extraction_confidence,
                    verification_status=verification_status,
                )
            )
            await self._session.commit()
        except IntegrityError as error:
            await self._session.rollback()
            if await self._users.get_by_email(email) is not None:
                raise EmailAlreadyRegisteredError from error
            existing_policy = await self._session.scalar(
                select(Policy).where(
                    Policy.policy_number
                    == normalized_confirmed["policy_number"].strip().upper()
                )
            )
            if existing_policy is not None:
                raise PolicyAlreadyRegisteredError from error
            raise
        await self._session.refresh(user)
        return user

    async def authenticate(self, email: str, password: str) -> User | None:
        user = await self._users.get_by_email(email)
        if user is None or not user.is_active:
            return None
        if not verify_password(password, user.password_hash):
            return None
        return user

    async def get_active_user(self, user_id: int) -> User | None:
        user = await self._users.get_by_id(user_id)
        if user is None or not user.is_active:
            return None
        return user

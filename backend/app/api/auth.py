import hashlib

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.auth.ownership import (
    PolicyOwnershipVerificationRejectedError,
    PolicyOwnershipVerificationUnavailableError,
    PolicyOwnershipVerifier,
    allow_customer_confirmed_policy_demo,
    get_policy_ownership_verifier,
)
from app.auth.policy_extraction import (
    MAX_POLICY_PDF_BYTES,
    PROMPT_VERSION,
    PolicyExtractionError,
    PolicyPDFExtractor,
    validate_policy_pdf,
)
from app.auth.schemas import (
    AccessTokenResponse,
    Credentials,
    CustomerRegistration,
    PolicyExtractionResponse,
    UserResponse,
)
from app.auth.service import (
    AuthService,
    EmailAlreadyRegisteredError,
    PolicyAlreadyRegisteredError,
    PolicyConfirmationError,
)
from app.auth.tokens import create_access_token, ensure_jwt_configured
from app.core.config import get_settings
from app.db.models import PolicyDocument, User
from app.db.session import get_db_session
from app.evidence.dependencies import get_evidence_storage
from app.evidence.storage import LocalEvidenceStorage
from app.policies.fixtures import DEMO_VEHICLES

router = APIRouter(prefix="/auth", tags=["authentication"])


@router.post("/policy-extract", response_model=PolicyExtractionResponse)
async def extract_policy_document(
    file: UploadFile = File(...),
    session: AsyncSession = Depends(get_db_session),
    storage: LocalEvidenceStorage = Depends(get_evidence_storage),
    policy_ownership_verifier: PolicyOwnershipVerifier | None = Depends(
        get_policy_ownership_verifier
    ),
    allow_demo_confirmation: bool = Depends(allow_customer_confirmed_policy_demo),
) -> PolicyExtractionResponse:
    if policy_ownership_verifier is None and not allow_demo_confirmation:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Policy registration is paused until independent policy ownership "
                "verification is configured."
            ),
        )
    content = await file.read(MAX_POLICY_PDF_BYTES + 1)
    sha256 = hashlib.sha256(content).hexdigest()

    try:
        page_count = validate_policy_pdf(content)
    except PolicyExtractionError as error:
        raise HTTPException(status_code=422, detail=error.message) from error

    object_key = await storage.store_policy_document(content, ".pdf")
    settings = get_settings()
    extractor = PolicyPDFExtractor(
        api_key=settings.llm_api_key,
        base_url=settings.llm_base_url,
        model=settings.policy_extraction_model,
    )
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
            model_name=settings.policy_extraction_model,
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
            model_name=settings.policy_extraction_model,
            prompt_version=PROMPT_VERSION,
            error_code=error.code,
        )
        session.add(document)
        await session.commit()
        await session.refresh(document)
        raise HTTPException(
            status_code=503 if error.retryable else 422,
            detail=error.message,
        ) from error
    finally:
        await extractor.aclose()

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
    supported_vehicle = any(
        str(facts.vehicle_make).casefold() == str(vehicle["vehicle_make"]).casefold()
        and str(facts.vehicle_model).casefold() == str(vehicle["vehicle_model"]).casefold()
        and facts.vehicle_year == int(vehicle["vehicle_year"])
        for vehicle in DEMO_VEHICLES
    ) if facts.vehicle_make and facts.vehicle_model and facts.vehicle_year else False
    warnings = []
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


@router.post(
    "/register",
    response_model=AccessTokenResponse,
    status_code=status.HTTP_201_CREATED,
)
async def register_customer(
    credentials: CustomerRegistration,
    session: AsyncSession = Depends(get_db_session),
    policy_ownership_verifier: PolicyOwnershipVerifier | None = Depends(
        get_policy_ownership_verifier
    ),
    allow_demo_confirmation: bool = Depends(allow_customer_confirmed_policy_demo),
) -> AccessTokenResponse:
    if policy_ownership_verifier is None and not allow_demo_confirmation:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Policy registration is paused until independent policy ownership "
                "verification is configured."
            ),
        )
    ensure_jwt_configured()
    try:
        user = await AuthService(
            session,
            policy_ownership_verifier,
            allow_customer_confirmed_policy_demo=allow_demo_confirmation,
        ).register_customer(
            str(credentials.email),
            credentials.password,
            credentials.policy_document_id,
            credentials.confirmed_policy,
        )
    except PolicyOwnershipVerificationUnavailableError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Policy registration is paused until independent policy ownership "
                "verification is configured."
            ),
        ) from error
    except PolicyOwnershipVerificationRejectedError as error:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Policy ownership could not be independently verified.",
        ) from error
    except PolicyConfirmationError as error:
        raise HTTPException(
            status_code=422,
            detail=error.message,
        ) from error
    except EmailAlreadyRegisteredError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        ) from error
    except PolicyAlreadyRegisteredError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This policy number has already been registered.",
        ) from error

    return _token_response(user.id)


@router.post("/login", response_model=AccessTokenResponse)
async def login(
    credentials: Credentials,
    session: AsyncSession = Depends(get_db_session),
) -> AccessTokenResponse:
    ensure_jwt_configured()
    user = await AuthService(session).authenticate(str(credentials.email), credentials.password)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return _token_response(user.id)


@router.get("/me", response_model=UserResponse)
async def get_my_profile(user: User = Depends(get_current_user)) -> UserResponse:
    return _user_response(user)


def _token_response(user_id: int) -> AccessTokenResponse:
    settings = get_settings()
    return AccessTokenResponse(
        access_token=create_access_token(user_id),
        expires_in=settings.jwt_expiration_minutes * 60,
    )


def _user_response(user: User) -> UserResponse:
    return UserResponse(
        id=user.id,
        email=user.email,
        role=user.role,
        created_at=user.created_at,
    )

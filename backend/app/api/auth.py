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
    PolicyExtractionError,
    PolicyPDFExtractor,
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
from app.db.models import User
from app.db.session import get_db_session
from app.evidence.dependencies import get_evidence_storage
from app.evidence.storage import LocalEvidenceStorage
from app.policies.service import extract_policy_document_record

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
    settings = get_settings()
    extractor = PolicyPDFExtractor(
        api_key=settings.llm_api_key,
        base_url=settings.llm_base_url,
        model=settings.policy_extraction_model,
    )
    try:
        return await extract_policy_document_record(
            file=file,
            session=session,
            storage=storage,
            extractor=extractor,
            model_name=settings.policy_extraction_model,
        )
    except PolicyExtractionError as error:
        raise HTTPException(
            status_code=503 if error.retryable else 422,
            detail=error.message,
        ) from error
    finally:
        await extractor.aclose()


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
            detail=error.message,
        ) from error
    except PolicyOwnershipVerificationRejectedError as error:
        raise HTTPException(
            status_code=error.status_code,
            detail=error.message,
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

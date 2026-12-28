from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import require_roles
from app.auth.ownership import (
    PolicyOwnershipVerificationRejectedError,
    PolicyOwnershipVerificationUnavailableError,
    PolicyOwnershipVerifier,
    allow_customer_confirmed_policy_demo,
    get_policy_ownership_verifier,
)
from app.auth.policy_extraction import PolicyExtractionError, PolicyPDFExtractor
from app.auth.roles import Role
from app.auth.schemas import PolicyExtractionResponse
from app.core.config import get_settings
from app.db.models import Policy, User
from app.db.session import get_db_session
from app.evidence.dependencies import get_evidence_storage
from app.evidence.storage import LocalEvidenceStorage
from app.policies.fixtures import DEMO_VEHICLES
from app.policies.schemas import AddPolicyRequest, DemoVehicleResponse, PolicyResponse
from app.policies.service import (
    OverlappingActivePolicyError,
    PolicyAlreadyRegisteredError,
    PolicyConfirmationError,
    PolicyService,
    extract_policy_document_record,
)
from app.repositories.policies import PolicyRepository

router = APIRouter(prefix="/policies", tags=["policies"])


def _policy_response(policy: Policy, *, open_claim_count: int = 0) -> PolicyResponse:
    return PolicyResponse(
        id=policy.id,
        policy_number=policy.policy_number,
        vehicle_registration=policy.vehicle_registration,
        vehicle_make=policy.vehicle_make,
        vehicle_model=policy.vehicle_model,
        vehicle_year=policy.vehicle_year,
        status=policy.status,
        coverage_type=policy.coverage_type,
        start_date=policy.start_date,
        end_date=policy.end_date,
        coverage_limit=policy.coverage_limit,
        deductible=policy.deductible,
        zero_dep=policy.zero_dep,
        insurer_name=policy.insurer_name,
        verification_status=policy.verification_status,
        open_claim_count=open_claim_count,
    )


@router.get("/demo-vehicles", response_model=list[DemoVehicleResponse])
async def list_demo_vehicles() -> list[DemoVehicleResponse]:
    return [DemoVehicleResponse(**vehicle) for vehicle in DEMO_VEHICLES]


@router.get("/mine", response_model=list[PolicyResponse])
async def list_my_policies(
    user: User = Depends(require_roles(Role.CUSTOMER)),
    session: AsyncSession = Depends(get_db_session),
) -> list[PolicyResponse]:
    repo = PolicyRepository(session)
    policies = await repo.list_for_customer(user.id)
    open_counts = await repo.open_claim_counts_for_customer(user.id)
    return [
        _policy_response(policy, open_claim_count=open_counts.get(policy.id, 0))
        for policy in policies
    ]


@router.post("/extract", response_model=PolicyExtractionResponse)
async def extract_additional_policy_document(
    file: UploadFile = File(...),
    _user: User = Depends(require_roles(Role.CUSTOMER)),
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


@router.post("", response_model=PolicyResponse, status_code=status.HTTP_201_CREATED)
async def add_policy(
    request: AddPolicyRequest,
    user: User = Depends(require_roles(Role.CUSTOMER)),
    session: AsyncSession = Depends(get_db_session),
    policy_ownership_verifier: PolicyOwnershipVerifier | None = Depends(
        get_policy_ownership_verifier
    ),
    allow_demo_confirmation: bool = Depends(allow_customer_confirmed_policy_demo),
) -> PolicyResponse:
    try:
        policy = await PolicyService(
            session,
            policy_ownership_verifier,
            allow_customer_confirmed_policy_demo=allow_demo_confirmation,
        ).add_policy_for_customer(
            customer=user,
            policy_document_id=request.policy_document_id,
            confirmed_policy=request.confirmed_policy,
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
        raise HTTPException(status_code=422, detail=error.message) from error
    except PolicyAlreadyRegisteredError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This policy number has already been registered.",
        ) from error
    except OverlappingActivePolicyError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "An active policy with overlapping coverage dates already exists "
                "for this vehicle registration."
            ),
        ) from error
    return _policy_response(policy)

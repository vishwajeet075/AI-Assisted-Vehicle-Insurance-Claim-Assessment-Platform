from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user, require_roles
from app.auth.roles import Role
from app.db.models import ClaimDocument, ClaimImage, User
from app.db.session import get_db_session
from app.evidence.dependencies import get_evidence_storage
from app.evidence.schemas import (
    ClaimEvidenceResponse,
    DocumentEvidenceResponse,
    DocumentType,
    ImageEvidenceResponse,
)
from app.evidence.service import (
    DuplicateEvidenceError,
    EvidenceClaimNotEditableError,
    EvidenceClaimNotFoundError,
    EvidenceNotFoundError,
    EvidencePersistenceError,
    EvidenceService,
    EvidenceStorageError,
)
from app.evidence.storage import LocalEvidenceStorage
from app.evidence.validation import (
    MAX_DOCUMENT_SIZE_BYTES,
    MAX_IMAGE_SIZE_BYTES,
    EmptyEvidenceError,
    EvidenceTooLargeError,
    EvidenceValidationError,
    validate_evidence,
)

router = APIRouter(prefix="/claims/{claim_id}", tags=["claim evidence"])
IMAGE_MIME_TYPES = {"image/jpeg", "image/png", "image/webp"}
DOCUMENT_MIME_TYPES = IMAGE_MIME_TYPES | {"application/pdf"}


@router.post(
    "/images",
    response_model=ImageEvidenceResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_claim_image(
    claim_id: int,
    file: UploadFile = File(...),
    capture_source: Literal["gallery_upload", "live_camera"] = Form(default="gallery_upload"),
    user: User = Depends(require_roles(Role.CUSTOMER)),
    session: AsyncSession = Depends(get_db_session),
    storage: LocalEvidenceStorage = Depends(get_evidence_storage),
) -> ImageEvidenceResponse:
    upload = await _validate_file(file, IMAGE_MIME_TYPES, MAX_IMAGE_SIZE_BYTES)
    try:
        image = await EvidenceService(session, storage).upload_image(
            claim_id=claim_id,
            customer_id=user.id,
            upload=upload,
            capture_source=capture_source,
        )
    except (
        EvidenceClaimNotFoundError,
        EvidenceClaimNotEditableError,
        DuplicateEvidenceError,
        EvidenceStorageError,
        EvidencePersistenceError,
    ) as error:
        raise _service_error_response(error) from error
    return _image_response(image)


@router.post(
    "/documents",
    response_model=DocumentEvidenceResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_claim_document(
    claim_id: int,
    file: UploadFile = File(...),
    document_type: DocumentType = Form(default=DocumentType.GARAGE_ESTIMATE),
    user: User = Depends(require_roles(Role.CUSTOMER)),
    session: AsyncSession = Depends(get_db_session),
    storage: LocalEvidenceStorage = Depends(get_evidence_storage),
) -> DocumentEvidenceResponse:
    upload = await _validate_file(file, DOCUMENT_MIME_TYPES, MAX_DOCUMENT_SIZE_BYTES)
    try:
        document = await EvidenceService(session, storage).upload_document(
            claim_id=claim_id,
            customer_id=user.id,
            document_type=document_type,
            upload=upload,
        )
    except (
        EvidenceClaimNotFoundError,
        EvidenceClaimNotEditableError,
        DuplicateEvidenceError,
        EvidenceStorageError,
        EvidencePersistenceError,
    ) as error:
        raise _service_error_response(error) from error
    return _document_response(document)


@router.get("/evidence", response_model=ClaimEvidenceResponse)
async def list_claim_evidence(
    claim_id: int,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    storage: LocalEvidenceStorage = Depends(get_evidence_storage),
) -> ClaimEvidenceResponse:
    try:
        images, documents = await EvidenceService(session, storage).list_for_claim(
            claim_id, user
        )
    except EvidenceClaimNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Claim not found.",
        ) from error
    return ClaimEvidenceResponse(
        images=[_image_response(image) for image in images],
        documents=[_document_response(document) for document in documents],
    )


@router.get("/images/{evidence_id}/content", response_class=Response)
async def get_claim_image_content(
    claim_id: int,
    evidence_id: int,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    storage: LocalEvidenceStorage = Depends(get_evidence_storage),
) -> Response:
    try:
        image, content = await EvidenceService(session, storage).get_image_content(
            claim_id, evidence_id, user
        )
    except (
        EvidenceClaimNotFoundError,
        EvidenceNotFoundError,
        EvidenceStorageError,
        EvidencePersistenceError,
    ) as error:
        raise _service_error_response(error) from error
    return _content_response(evidence_id, image.mime_type, content)


@router.get("/documents/{evidence_id}/content", response_class=Response)
async def get_claim_document_content(
    claim_id: int,
    evidence_id: int,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    storage: LocalEvidenceStorage = Depends(get_evidence_storage),
) -> Response:
    try:
        document, content = await EvidenceService(session, storage).get_document_content(
            claim_id, evidence_id, user
        )
    except (
        EvidenceClaimNotFoundError,
        EvidenceNotFoundError,
        EvidenceStorageError,
        EvidencePersistenceError,
    ) as error:
        raise _service_error_response(error) from error
    return _content_response(evidence_id, document.mime_type, content)


@router.delete(
    "/images/{evidence_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
async def delete_claim_image(
    claim_id: int,
    evidence_id: int,
    user: User = Depends(require_roles(Role.CUSTOMER)),
    session: AsyncSession = Depends(get_db_session),
    storage: LocalEvidenceStorage = Depends(get_evidence_storage),
) -> Response:
    try:
        await EvidenceService(session, storage).delete_image(
            claim_id, evidence_id, user.id
        )
    except (
        EvidenceClaimNotFoundError,
        EvidenceClaimNotEditableError,
        EvidenceNotFoundError,
        EvidenceStorageError,
        EvidencePersistenceError,
    ) as error:
        raise _service_error_response(error) from error
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete(
    "/documents/{evidence_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
async def delete_claim_document(
    claim_id: int,
    evidence_id: int,
    user: User = Depends(require_roles(Role.CUSTOMER)),
    session: AsyncSession = Depends(get_db_session),
    storage: LocalEvidenceStorage = Depends(get_evidence_storage),
) -> Response:
    try:
        await EvidenceService(session, storage).delete_document(
            claim_id, evidence_id, user.id
        )
    except (
        EvidenceClaimNotFoundError,
        EvidenceClaimNotEditableError,
        EvidenceNotFoundError,
        EvidenceStorageError,
        EvidencePersistenceError,
    ) as error:
        raise _service_error_response(error) from error
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def _validate_file(
    file: UploadFile,
    allowed_mime_types: set[str],
    max_size_bytes: int,
):
    try:
        content = await file.read(max_size_bytes + 1)
        return validate_evidence(
            filename=file.filename,
            declared_mime_type=file.content_type,
            content=content,
            allowed_mime_types=allowed_mime_types,
            max_size_bytes=max_size_bytes,
        )
    except EvidenceTooLargeError as error:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=str(error),
        ) from error
    except EmptyEvidenceError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(error),
        ) from error
    except EvidenceValidationError as error:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=str(error),
        ) from error
    finally:
        await file.close()


def _service_error_response(error: Exception) -> HTTPException:
    if isinstance(error, (EvidenceClaimNotFoundError, EvidenceNotFoundError)):
        return HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Claim or evidence not found.",
        )
    if isinstance(error, EvidenceClaimNotEditableError):
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Evidence can only be uploaded to a draft claim or in response "
                "to an open evidence request."
            ),
        )
    if isinstance(error, DuplicateEvidenceError):
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This file has already been uploaded for the claim.",
        )
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Evidence storage or metadata persistence is unavailable.",
    )


def _content_response(evidence_id: int, mime_type: str, content: bytes) -> Response:
    suffix_by_mime_type = {
        "application/pdf": ".pdf",
        "image/jpeg": ".jpg",
        "image/png": ".png",
        "image/webp": ".webp",
    }
    suffix = suffix_by_mime_type.get(mime_type)
    if suffix is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Stored evidence has an unsupported media type.",
        )
    return Response(
        content=content,
        media_type=mime_type,
        headers={
            "Cache-Control": "private, no-store",
            "Content-Disposition": f'inline; filename="evidence-{evidence_id}'
            f'{suffix}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


def _image_response(image: ClaimImage) -> ImageEvidenceResponse:
    return ImageEvidenceResponse(
        id=image.id,
        mime_type=image.mime_type,
        sha256=image.sha256,
        size_bytes=image.size_bytes,
        quality_status=image.quality_status,
        forensics_metadata=image.forensics_metadata,
        created_at=image.created_at,
    )


def _document_response(document: ClaimDocument) -> DocumentEvidenceResponse:
    return DocumentEvidenceResponse(
        id=document.id,
        document_type=DocumentType(document.document_type),
        mime_type=document.mime_type,
        sha256=document.sha256,
        size_bytes=document.size_bytes,
        parse_status=document.parse_status,
        forensics_metadata=document.forensics_metadata,
        created_at=document.created_at,
    )

import hashlib
import logging

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.claims.schemas import ClaimStatus
from app.claims.service import ClaimNotFoundError, ClaimPersistenceError, ClaimService
from app.db.models import Claim, ClaimDocument, ClaimImage, User
from app.evidence.forensics import extract_document_forensics, extract_image_forensics
from app.evidence.perceptual import compute_image_dhash
from app.evidence.schemas import DocumentType
from app.evidence.storage import LocalEvidenceStorage
from app.evidence.validation import ValidatedEvidence
from app.repositories.claims import ClaimRepository, EvidenceRepository

logger = logging.getLogger(__name__)


class EvidenceClaimNotFoundError(Exception):
    pass


class EvidenceClaimNotEditableError(Exception):
    pass


class DuplicateEvidenceError(Exception):
    pass


class EvidenceNotFoundError(Exception):
    pass


class EvidenceStorageError(Exception):
    pass


class EvidencePersistenceError(Exception):
    pass


class EvidenceService:
    def __init__(
        self,
        session: AsyncSession,
        storage: LocalEvidenceStorage,
    ) -> None:
        self._session = session
        self._storage = storage
        self._claims = ClaimRepository(session)
        self._evidence = EvidenceRepository(session)

    async def upload_image(
        self,
        *,
        claim_id: int,
        customer_id: int,
        upload: ValidatedEvidence,
        capture_source: str = "gallery_upload",
    ) -> ClaimImage:
        claim = await self._uploadable_claim(claim_id, customer_id)
        sha256 = hashlib.sha256(upload.content).hexdigest()
        if await self._evidence.has_image_hash(claim.id, sha256):
            raise DuplicateEvidenceError

        object_key = await self._store(claim.id, upload)
        image = ClaimImage(
            claim_id=claim.id,
            object_key=object_key,
            mime_type=upload.mime_type,
            sha256=sha256,
            perceptual_hash=compute_image_dhash(upload.content),
            forensics_metadata=extract_image_forensics(
                upload.content,
                upload.mime_type,
                capture_source=capture_source,
            ),
            size_bytes=upload.size_bytes,
            quality_status="pending",
        )
        await self._persist_evidence(image)
        persisted = await self._evidence.get_image_by_id(image.id)
        if persisted is None:
            raise RuntimeError("Persisted image evidence could not be reloaded.")
        return persisted

    async def upload_document(
        self,
        *,
        claim_id: int,
        customer_id: int,
        document_type: DocumentType,
        upload: ValidatedEvidence,
    ) -> ClaimDocument:
        claim = await self._uploadable_claim(claim_id, customer_id)
        sha256 = hashlib.sha256(upload.content).hexdigest()
        if await self._evidence.has_document_hash(claim.id, sha256):
            raise DuplicateEvidenceError

        object_key = await self._store(claim.id, upload)
        document = ClaimDocument(
            claim_id=claim.id,
            object_key=object_key,
            document_type=document_type.value,
            mime_type=upload.mime_type,
            sha256=sha256,
            forensics_metadata=extract_document_forensics(upload.content, upload.mime_type),
            size_bytes=upload.size_bytes,
            parse_status="pending",
        )
        await self._persist_evidence(document)
        persisted = await self._evidence.get_document_by_id(document.id)
        if persisted is None:
            raise RuntimeError("Persisted document evidence could not be reloaded.")
        return persisted

    async def list_for_claim(
        self, claim_id: int, user: User
    ) -> tuple[list[ClaimImage], list[ClaimDocument]]:
        await self._visible_claim(claim_id, user)
        return (
            await self._evidence.list_images(claim_id),
            await self._evidence.list_documents(claim_id),
        )

    async def get_image_content(
        self, claim_id: int, evidence_id: int, user: User
    ) -> tuple[ClaimImage, bytes]:
        await self._visible_claim(claim_id, user)
        image = await self._evidence.get_image_by_id(evidence_id)
        if image is None or image.claim_id != claim_id:
            raise EvidenceNotFoundError
        return image, await self._read(image.object_key)

    async def get_document_content(
        self, claim_id: int, evidence_id: int, user: User
    ) -> tuple[ClaimDocument, bytes]:
        await self._visible_claim(claim_id, user)
        document = await self._evidence.get_document_by_id(evidence_id)
        if document is None or document.claim_id != claim_id:
            raise EvidenceNotFoundError
        return document, await self._read(document.object_key)

    async def delete_image(self, claim_id: int, evidence_id: int, customer_id: int) -> None:
        claim = await self._editable_claim(claim_id, customer_id)
        image = await self._evidence.get_image_by_id(evidence_id)
        if image is None or image.claim_id != claim.id:
            raise EvidenceNotFoundError
        await self._delete_evidence(image)

    async def delete_document(
        self, claim_id: int, evidence_id: int, customer_id: int
    ) -> None:
        claim = await self._editable_claim(claim_id, customer_id)
        document = await self._evidence.get_document_by_id(evidence_id)
        if document is None or document.claim_id != claim.id:
            raise EvidenceNotFoundError
        await self._delete_evidence(document)

    async def _visible_claim(self, claim_id: int, user: User) -> Claim:
        try:
            return await ClaimService(self._session).get_claim(claim_id, user)
        except ClaimNotFoundError as error:
            raise EvidenceClaimNotFoundError from error

    async def _editable_claim(self, claim_id: int, customer_id: int) -> Claim:
        claim = await self._claims.get_visible_by_id(claim_id, customer_id)
        if claim is None:
            raise EvidenceClaimNotFoundError
        if claim.status != ClaimStatus.DRAFT.value:
            raise EvidenceClaimNotEditableError
        return claim

    async def _uploadable_claim(self, claim_id: int, customer_id: int) -> Claim:
        claim = await self._claims.get_visible_by_id(claim_id, customer_id)
        if claim is None:
            raise EvidenceClaimNotFoundError
        if claim.status == ClaimStatus.DRAFT.value:
            return claim
        if claim.status == ClaimStatus.ACTION_REQUIRED.value:
            try:
                if await ClaimService(self._session).can_upload_requested_evidence(
                    claim_id,
                    customer_id,
                ):
                    return claim
            except ClaimPersistenceError as error:
                raise EvidencePersistenceError from error
        raise EvidenceClaimNotEditableError

    async def _store(self, claim_id: int, upload: ValidatedEvidence) -> str:
        try:
            return await self._storage.store(claim_id, upload.content, upload.suffix)
        except OSError as error:
            raise EvidenceStorageError from error

    async def _read(self, object_key: str) -> bytes:
        try:
            return await self._storage.read(object_key)
        except OSError as error:
            raise EvidenceStorageError from error

    async def _delete_evidence(self, evidence: ClaimImage | ClaimDocument) -> None:
        object_key = evidence.object_key
        content = await self._read(object_key)
        try:
            await self._storage.delete(object_key)
        except OSError as error:
            raise EvidenceStorageError from error

        try:
            await self._session.delete(evidence)
            await self._session.commit()
        except SQLAlchemyError as error:
            await self._session.rollback()
            try:
                await self._storage.restore(object_key, content)
            except OSError:
                logger.exception("Could not restore evidence file after metadata deletion failed.")
            raise EvidencePersistenceError from error

    async def _persist_evidence(
        self, evidence: ClaimImage | ClaimDocument
    ) -> None:
        object_key = evidence.object_key
        self._session.add(evidence)
        try:
            await self._session.flush()
            await self._session.refresh(evidence)
            await self._session.commit()
        except SQLAlchemyError as error:
            await self._session.rollback()
            try:
                await self._storage.delete(object_key)
            except OSError:
                logger.exception(
                    "Could not remove evidence file after metadata persistence failed."
                )
            raise EvidencePersistenceError from error

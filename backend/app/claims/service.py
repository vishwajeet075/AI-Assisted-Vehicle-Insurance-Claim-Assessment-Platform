import logging
from datetime import datetime
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.roles import Role
from app.claims.lifecycle import transition_claim_status
from app.claims.schemas import ClaimStatus
from app.db.models import Claim, ClaimReview, User, WorkflowRun
from app.evidence.storage import LocalEvidenceStorage
from app.repositories.claims import ClaimRepository, EvidenceRepository
from app.repositories.policies import PolicyRepository
from app.repositories.workflow_audit import WorkflowAuditRepository
from app.repositories.workflows import WorkflowRunRepository

logger = logging.getLogger(__name__)


class PolicyNotAvailableError(Exception):
    pass


class ClaimNotFoundError(Exception):
    pass


class ClaimAlreadySubmittedError(Exception):
    pass


class MissingRequiredEvidenceError(Exception):
    pass


class ClaimResubmissionNotAllowedError(Exception):
    pass


class ClaimNotEditableError(Exception):
    pass


class ClaimDeletionError(Exception):
    pass


class ClaimPersistenceError(Exception):
    pass


class ClaimService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._claims = ClaimRepository(session)
        self._evidence = EvidenceRepository(session)
        self._policies = PolicyRepository(session)

    async def create_claim(
        self,
        *,
        customer_id: int,
        policy_number: str,
        incident_at: datetime | None,
        description: str,
        reported_repair_amount: Decimal | None,
    ) -> Claim:
        policy = await self._policies.get_by_number_for_customer(policy_number, customer_id)
        if policy is None:
            raise PolicyNotAvailableError

        claim = Claim(
            customer_id=customer_id,
            policy_id=policy.id,
            claim_number=f"CLM-{uuid4().hex.upper()}",
            status=ClaimStatus.DRAFT.value,
            incident_at=incident_at,
            description=description,
            reported_repair_amount=reported_repair_amount,
        )
        self._session.add(claim)
        await self._session.commit()
        persisted_claim = await self._claims.get_by_id(claim.id)
        if persisted_claim is None:
            raise RuntimeError("Created claim could not be reloaded.")
        return persisted_claim

    async def get_claim(self, claim_id: int, user: User) -> Claim:
        customer_id = user.id if user.role == Role.CUSTOMER.value else None
        claim = await self._claims.get_visible_by_id(claim_id, customer_id)
        if claim is None:
            raise ClaimNotFoundError
        if user.role == Role.CUSTOMER.value or user.role == Role.ADMIN.value:
            return claim

        run = await WorkflowRunRepository(self._session).get_latest_for_claim(claim_id)
        if run is None:
            raise ClaimNotFoundError
        workflows = WorkflowRunRepository(self._session)
        previously_reviewed = await workflows.has_review_by_user(
            claim_id=claim_id,
            reviewer_id=user.id,
            reviewer_role=user.role,
        )
        if user.role == Role.CLAIMS_OFFICER.value:
            is_manual_review = (
                claim.status == "under_review"
                and run.status == "review_required"
                and run.route in {"manual_review", "fraud_cleared_review"}
            )
            is_auto_approved = (
                claim.status == "approved"
                and run.route == "auto_approve"
            )
            is_unclassified_failure = (
                claim.status == "under_review"
                and run.status in {"failed", "failed_validation"}
                and run.route is None
            )
            if not (
                is_manual_review
                or is_auto_approved
                or is_unclassified_failure
                or previously_reviewed
            ):
                raise ClaimNotFoundError
        elif user.role == Role.FRAUD_INVESTIGATOR.value:
            is_fraud_review = (
                claim.status == "under_review"
                and run.status == "review_required"
                and run.route == "fraud_investigation"
            )
            if not (is_fraud_review or previously_reviewed):
                raise ClaimNotFoundError
        return claim

    async def list_claims(
        self,
        *,
        user: User,
        status: ClaimStatus | None,
        policy_number: str | None = None,
        limit: int,
        offset: int,
    ) -> tuple[list[Claim], int]:
        customer_id = user.id if user.role == Role.CUSTOMER.value else None
        return await self._claims.list_claims(
            customer_id=customer_id,
            status=status.value if status else None,
            policy_number=policy_number,
            limit=limit,
            offset=offset,
        )

    async def submit_claim(self, claim_id: int, customer_id: int) -> Claim:
        claim = await self._claims.get_visible_by_id(claim_id, customer_id)
        if claim is None:
            raise ClaimNotFoundError
        if claim.status != ClaimStatus.DRAFT.value:
            raise ClaimAlreadySubmittedError
        if not await self._evidence.has_required_submission_evidence(claim_id):
            raise MissingRequiredEvidenceError

        claim.status = transition_claim_status(
            claim.status,
            ClaimStatus.PROCESSING,
        ).value
        await WorkflowAuditRepository(self._session).record_timeline_event(
            claim_id=claim.id,
            event_key=f"claim:{claim.id}:initial-submission",
            event_type="claim_submitted",
        )
        await self._session.commit()
        submitted_claim = await self._claims.get_by_id(claim.id)
        if submitted_claim is None:
            raise RuntimeError("Submitted claim could not be reloaded.")
        return submitted_claim

    async def can_upload_requested_evidence(
        self,
        claim_id: int,
        customer_id: int,
    ) -> bool:
        claim = await self._claims.get_visible_by_id(claim_id, customer_id)
        if claim is None:
            return False
        context = await self._open_evidence_request(claim)
        if context is None:
            return False
        _, review = context
        if review.evidence_snapshot is None:
            images = await self._evidence.list_images(claim.id)
            documents = await self._evidence.list_documents(claim.id)
            review.evidence_snapshot = {
                "image_ids": [image.id for image in images],
                "document_ids": [document.id for document in documents],
            }
            try:
                await self._session.commit()
            except SQLAlchemyError as error:
                await self._session.rollback()
                logger.exception(
                    "Could not initialize evidence baseline for claim %s.",
                    claim_id,
                )
                raise ClaimPersistenceError from error
        return True

    async def can_resubmit_claim(self, claim_id: int, customer_id: int) -> bool:
        claim = await self._claims.get_visible_by_id(claim_id, customer_id)
        if claim is None:
            return False
        context = await self._open_evidence_request(claim)
        if context is None:
            return False
        _, review = context
        if review.evidence_snapshot is None:
            return False
        snapshot = review.evidence_snapshot
        previous_images = set(snapshot.get("image_ids", []))
        previous_documents = set(snapshot.get("document_ids", []))
        images = await self._evidence.list_images(claim.id)
        documents = await self._evidence.list_documents(claim.id)
        return any(image.id not in previous_images for image in images) or any(
            document.id not in previous_documents for document in documents
        )

    async def resubmit_claim(self, claim_id: int, customer_id: int) -> Claim:
        claim = await self._claims.get_visible_by_id(claim_id, customer_id)
        if claim is None:
            raise ClaimNotFoundError
        if not await self.can_resubmit_claim(claim_id, customer_id):
            raise ClaimResubmissionNotAllowedError

        previous_run = await WorkflowRunRepository(self._session).get_latest_for_claim(claim_id)
        if previous_run is None:
            raise ClaimResubmissionNotAllowedError
        target_status = transition_claim_status(
            claim.status,
            ClaimStatus.PROCESSING,
        ).value
        try:
            result = await self._session.execute(
                update(Claim)
                .where(
                    Claim.id == claim_id,
                    Claim.customer_id == customer_id,
                    Claim.status == ClaimStatus.ACTION_REQUIRED.value,
                )
                .values(status=target_status)
            )
            if result.rowcount != 1:
                await self._session.rollback()
                raise ClaimResubmissionNotAllowedError
            await WorkflowAuditRepository(self._session).record_timeline_event(
                claim_id=claim_id,
                workflow_run_id=previous_run.run_id,
                event_key=f"claim:{claim_id}:resubmission:{previous_run.run_id}",
                event_type="additional_evidence_submitted",
            )
            await self._session.commit()
            await self._session.refresh(claim)
        except ClaimResubmissionNotAllowedError:
            raise
        except SQLAlchemyError as error:
            await self._session.rollback()
            logger.exception("Could not begin resubmission for claim %s.", claim_id)
            raise ClaimPersistenceError from error
        return claim

    async def _open_evidence_request(
        self,
        claim: Claim,
    ) -> tuple[WorkflowRun, ClaimReview] | None:
        if claim.status != ClaimStatus.ACTION_REQUIRED.value:
            return None
        run = await WorkflowRunRepository(self._session).get_latest_for_claim(claim.id)
        if run is None or run.status != "needs_input":
            return None
        review = await WorkflowAuditRepository(self._session).get_latest_review(run.run_id)
        if review is None or review.decision != "request_more_evidence":
            return None
        return run, review

    async def delete_claim(
        self,
        claim_id: int,
        customer_id: int,
        storage: LocalEvidenceStorage,
    ) -> None:
        claim = await self._claims.get_visible_by_id(claim_id, customer_id)
        if claim is None:
            raise ClaimNotFoundError
        if claim.status != ClaimStatus.DRAFT.value:
            raise ClaimNotEditableError

        evidence = [
            *await self._evidence.list_images(claim_id),
            *await self._evidence.list_documents(claim_id),
        ]
        stored_files: list[tuple[str, bytes]] = []
        try:
            for item in evidence:
                stored_files.append((item.object_key, await storage.read(item.object_key)))
        except OSError as error:
            raise ClaimDeletionError from error

        deleted_files: list[tuple[str, bytes]] = []
        try:
            for object_key, content in stored_files:
                await storage.delete(object_key)
                deleted_files.append((object_key, content))
            await self._session.delete(claim)
            await self._session.commit()
        except OSError as error:
            await self._session.rollback()
            await self._restore_files(storage, deleted_files)
            raise ClaimDeletionError from error
        except SQLAlchemyError as error:
            await self._session.rollback()
            await self._restore_files(storage, deleted_files)
            raise ClaimPersistenceError from error

    @staticmethod
    async def _restore_files(
        storage: LocalEvidenceStorage,
        files: list[tuple[str, bytes]],
    ) -> None:
        for object_key, content in files:
            try:
                await storage.restore(object_key, content)
            except OSError:
                logger.exception("Could not restore evidence after draft claim deletion failed.")

from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.db.models import (
    Claim,
    ClaimDocument,
    ClaimHistory,
    ClaimImage,
    EstimateExtraction,
    EstimateExtractionItem,
    Policy,
    WorkflowRun,
)
from app.evidence.forensics import evaluate_claim_evidence_forensics
from app.evidence.perceptual import dhash_hamming_distance


class ClaimRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_id(self, claim_id: int) -> Claim | None:
        result = await self._session.execute(
            select(Claim)
            .options(joinedload(Claim.policy))
            .where(Claim.id == claim_id)
        )
        return result.scalar_one_or_none()

    async def get_visible_by_id(
        self, claim_id: int, customer_id: int | None = None
    ) -> Claim | None:
        query = select(Claim).options(joinedload(Claim.policy)).where(Claim.id == claim_id)
        if customer_id is not None:
            query = query.where(Claim.customer_id == customer_id)
        result = await self._session.execute(query)
        return result.scalar_one_or_none()

    async def list_claims(
        self,
        *,
        customer_id: int | None,
        status: str | None,
        policy_number: str | None = None,
        limit: int,
        offset: int,
    ) -> tuple[list[Claim], int]:
        filters = []
        if customer_id is not None:
            filters.append(Claim.customer_id == customer_id)
        if status is not None:
            if status == "submitted":
                filters.append(Claim.status != "draft")
            else:
                filters.append(Claim.status == status)
        if policy_number:
            normalized_policy = policy_number.strip().upper()
            filters.append(Claim.policy.has(Policy.policy_number == normalized_policy))

        total = await self._session.scalar(
            select(func.count()).select_from(Claim).where(*filters)
        )
        result = await self._session.execute(
            select(Claim)
            .options(joinedload(Claim.policy))
            .where(*filters)
            .order_by(Claim.created_at.desc(), Claim.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(result.scalars().all()), int(total or 0)

    async def get_by_claim_number(self, claim_number: str) -> Claim | None:
        result = await self._session.execute(
            select(Claim).where(Claim.claim_number == claim_number)
        )
        return result.scalar_one_or_none()


class EvidenceRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_images(self, claim_id: int) -> list[ClaimImage]:
        result = await self._session.execute(
            select(ClaimImage)
            .where(ClaimImage.claim_id == claim_id)
            .order_by(ClaimImage.id)
        )
        return list(result.scalars().all())

    async def list_documents(self, claim_id: int) -> list[ClaimDocument]:
        result = await self._session.execute(
            select(ClaimDocument)
            .where(ClaimDocument.claim_id == claim_id)
            .order_by(ClaimDocument.id)
        )
        return list(result.scalars().all())

    async def get_image_by_id(self, evidence_id: int) -> ClaimImage | None:
        return await self._session.get(ClaimImage, evidence_id)

    async def get_document_by_id(self, evidence_id: int) -> ClaimDocument | None:
        return await self._session.get(ClaimDocument, evidence_id)

    async def has_image_hash(self, claim_id: int, sha256: str) -> bool:
        result = await self._session.execute(
            select(ClaimImage.id).where(
                ClaimImage.claim_id == claim_id,
                ClaimImage.sha256 == sha256,
            )
        )
        return result.scalar_one_or_none() is not None

    async def has_document_hash(self, claim_id: int, sha256: str) -> bool:
        result = await self._session.execute(
            select(ClaimDocument.id).where(
                ClaimDocument.claim_id == claim_id,
                ClaimDocument.sha256 == sha256,
            )
        )
        return result.scalar_one_or_none() is not None

    async def find_reused_evidence_matches(
        self,
        claim_id: int,
    ) -> list[dict[str, object]]:
        """Return other claims that share an identical uploaded image or document hash."""
        matches: list[dict[str, object]] = []
        image_hashes = select(ClaimImage.sha256).where(ClaimImage.claim_id == claim_id)
        image_rows = await self._session.execute(
            select(Claim.id, Claim.claim_number, ClaimImage.sha256)
            .join(ClaimImage, ClaimImage.claim_id == Claim.id)
            .where(ClaimImage.claim_id != claim_id, ClaimImage.sha256.in_(image_hashes))
            .distinct()
            .limit(10)
        )
        for other_claim_id, claim_number, _sha256 in image_rows.all():
            matches.append(
                {
                    "claim_id": int(other_claim_id),
                    "claim_number": str(claim_number),
                    "kind": "image",
                }
            )

        document_hashes = select(ClaimDocument.sha256).where(
            ClaimDocument.claim_id == claim_id
        )
        document_rows = await self._session.execute(
            select(Claim.id, Claim.claim_number, ClaimDocument.sha256)
            .join(ClaimDocument, ClaimDocument.claim_id == Claim.id)
            .where(
                ClaimDocument.claim_id != claim_id,
                ClaimDocument.sha256.in_(document_hashes),
            )
            .distinct()
            .limit(10)
        )
        for other_claim_id, claim_number, _sha256 in document_rows.all():
            matches.append(
                {
                    "claim_id": int(other_claim_id),
                    "claim_number": str(claim_number),
                    "kind": "document",
                }
            )
        return matches

    async def find_similar_images_by_dhash(
        self,
        claim_id: int,
        *,
        max_distance: int = 6,
    ) -> list[dict[str, object]]:
        current_rows = (
            await self._session.execute(
                select(ClaimImage.sha256, ClaimImage.perceptual_hash).where(
                    ClaimImage.claim_id == claim_id,
                    ClaimImage.perceptual_hash.is_not(None),
                )
            )
        ).all()
        if not current_rows:
            return []

        other_rows = (
            await self._session.execute(
                select(
                    Claim.id,
                    Claim.claim_number,
                    ClaimImage.sha256,
                    ClaimImage.perceptual_hash,
                )
                .join(ClaimImage, ClaimImage.claim_id == Claim.id)
                .where(
                    ClaimImage.claim_id != claim_id,
                    ClaimImage.perceptual_hash.is_not(None),
                )
                .order_by(Claim.id.desc())
                .limit(200)
            )
        ).all()
        seen_claims: set[int] = set()
        matches: list[dict[str, object]] = []
        for other_claim_id, claim_number, other_sha, other_dhash in other_rows:
            cid = int(other_claim_id)
            if cid in seen_claims or not other_dhash:
                continue
            for cur_sha, cur_dhash in current_rows:
                if not cur_dhash or other_sha == cur_sha:
                    continue
                dist = dhash_hamming_distance(str(cur_dhash), str(other_dhash))
                if dist <= max_distance:
                    seen_claims.add(cid)
                    matches.append(
                        {
                            "claim_id": cid,
                            "claim_number": str(claim_number),
                            "distance": dist,
                        }
                    )
                    break
        return matches

    async def has_required_submission_evidence(self, claim_id: int) -> bool:
        image_id = await self._session.scalar(
            select(ClaimImage.id).where(ClaimImage.claim_id == claim_id).limit(1)
        )
        estimate_id = await self._session.scalar(
            select(ClaimDocument.id)
            .where(
                ClaimDocument.claim_id == claim_id,
                ClaimDocument.document_type == "garage_estimate",
            )
            .limit(1)
        )
        return image_id is not None and estimate_id is not None

    async def inspect_evidence_forensics(
        self,
        claim_id: int,
        *,
        incident_at: str | date | datetime | None = None,
    ) -> dict[str, object]:
        """Evaluate persisted EXIF and PDF forensics metadata for a claim's uploaded evidence."""
        images = await self.list_images(claim_id)
        documents = await self.list_documents(claim_id)
        image_items = [
            {
                "evidence_id": image.id,
                "forensics_metadata": image.forensics_metadata,
            }
            for image in images
            if isinstance(image.forensics_metadata, dict)
        ]
        document_items = [
            {
                "evidence_id": doc.id,
                "document_type": doc.document_type,
                "forensics_metadata": doc.forensics_metadata,
            }
            for doc in documents
            if isinstance(doc.forensics_metadata, dict)
        ]
        return evaluate_claim_evidence_forensics(
            image_items=image_items,
            document_items=document_items,
            incident_at=incident_at,
        )


class ClaimHistoryRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_for_customer(self, customer_id: int) -> list[ClaimHistory]:
        result = await self._session.execute(
            select(ClaimHistory)
            .where(ClaimHistory.customer_id == customer_id)
            .order_by(ClaimHistory.claim_date.desc(), ClaimHistory.id.desc())
        )
        return list(result.scalars().all())

    async def count_for_customer(
        self,
        customer_id: int,
        *,
        current_claim_id: int,
    ) -> int:
        historical_count = int(
            await self._session.scalar(
                select(func.count())
                .select_from(ClaimHistory)
                .where(ClaimHistory.customer_id == customer_id)
            )
            or 0
        )
        resolved_claim_count = int(
            await self._session.scalar(
                select(func.count())
                .select_from(Claim)
                .where(
                    Claim.customer_id == customer_id,
                    Claim.id != current_claim_id,
                    Claim.status.in_(("approved", "rejected", "fraud_confirmed")),
                )
            )
            or 0
        )
        return historical_count + resolved_claim_count

    async def count_fraud_confirmed_for_customer(
        self,
        customer_id: int,
        *,
        current_claim_id: int,
    ) -> int:
        return int(
            await self._session.scalar(
                select(func.count())
                .select_from(Claim)
                .where(
                    Claim.customer_id == customer_id,
                    Claim.id != current_claim_id,
                    Claim.status == "fraud_confirmed",
                )
            )
            or 0
        )

    async def summarize_policy_context(
        self,
        *,
        customer_id: int,
        current_claim_id: int,
        incident_at: str | None,
    ) -> tuple[int, list[dict[str, object]], list[dict[str, object]]]:
        current_claim = await self._session.get(Claim, current_claim_id)
        if current_claim is None:
            return 0, [], []
        policy_id = current_claim.policy_id
        same_policy_prior_count = int(
            await self._session.scalar(
                select(func.count())
                .select_from(Claim)
                .where(
                    Claim.customer_id == customer_id,
                    Claim.policy_id == policy_id,
                    Claim.id != current_claim_id,
                    Claim.status.in_(("approved", "rejected", "fraud_confirmed")),
                )
            )
            or 0
        )
        related_rows = (
            await self._session.execute(
                select(Claim.id, Claim.claim_number, Claim.status, Claim.incident_at)
                .where(
                    Claim.customer_id == customer_id,
                    Claim.policy_id == policy_id,
                    Claim.id != current_claim_id,
                )
                .order_by(Claim.id.desc())
                .limit(25)
            )
        ).all()
        target_incident_date: date | None = None
        if isinstance(incident_at, str) and len(incident_at) >= 10:
            try:
                target_incident_date = date.fromisoformat(incident_at[:10])
            except ValueError:
                target_incident_date = None

        open_claims: list[dict[str, object]] = []
        same_incident_claims: list[dict[str, object]] = []
        for other_id, claim_number, other_status, other_incident in related_rows:
            entry: dict[str, object] = {
                "claim_id": int(other_id),
                "claim_number": str(claim_number),
                "status": str(other_status),
            }
            if other_status in {"draft", "processing", "under_review", "action_required"}:
                open_claims.append(entry)
            if (
                target_incident_date is not None
                and other_status != "rejected"
                and other_incident is not None
                and other_incident.date() == target_incident_date
            ):
                same_incident_claims.append(entry)
        return same_policy_prior_count, open_claims, same_incident_claims

    async def find_cross_account_vehicle_claims(
        self,
        *,
        current_claim_id: int,
        customer_id: int,
    ) -> list[dict[str, object]]:
        current_claim = await self._session.execute(
            select(Claim)
            .options(joinedload(Claim.policy))
            .where(Claim.id == current_claim_id)
        )
        claim = current_claim.scalar_one_or_none()
        if claim is None or claim.policy is None:
            return []
        norm_reg = claim.policy.vehicle_registration.replace(" ", "").strip().upper()
        if not norm_reg:
            return []
        rows = (
            await self._session.execute(
                select(Claim.id, Claim.claim_number, Claim.status, Claim.customer_id)
                .join(Policy, Claim.policy_id == Policy.id)
                .where(
                    Claim.id != current_claim_id,
                    Claim.customer_id != customer_id,
                    Claim.status != "draft",
                    func.upper(func.replace(Policy.vehicle_registration, " ", "")) == norm_reg,
                )
                .order_by(Claim.id.desc())
                .limit(10)
            )
        ).all()
        return [
            {
                "claim_id": int(other_id),
                "claim_number": str(claim_number),
                "status": str(other_status),
            }
            for other_id, claim_number, other_status, _other_customer in rows
        ]

    async def find_repeat_claimed_parts(
        self,
        *,
        current_claim_id: int,
        window_days: int = 180,
    ) -> list[dict[str, object]]:
        current_claim = await self._session.execute(
            select(Claim)
            .options(joinedload(Claim.policy))
            .where(Claim.id == current_claim_id)
        )
        claim = current_claim.scalar_one_or_none()
        if claim is None or claim.policy is None:
            return []
        norm_reg = claim.policy.vehicle_registration.replace(" ", "").strip().upper()
        if not norm_reg:
            return []
        cutoff = datetime.now(UTC) - timedelta(days=window_days)
        rows = (
            await self._session.execute(
                select(
                    EstimateExtractionItem.normalized_part_key,
                    Claim.id,
                    Claim.claim_number,
                    Claim.status,
                )
                .join(
                    EstimateExtraction,
                    EstimateExtractionItem.estimate_extraction_id == EstimateExtraction.id,
                )
                .join(WorkflowRun, EstimateExtraction.workflow_run_id == WorkflowRun.id)
                .join(Claim, WorkflowRun.claim_id == Claim.id)
                .join(Policy, Claim.policy_id == Policy.id)
                .where(
                    Claim.id != current_claim_id,
                    Claim.status.in_(("approved", "under_review", "processing", "fraud_confirmed")),
                    Claim.created_at >= cutoff,
                    EstimateExtractionItem.category == "part",
                    EstimateExtractionItem.normalized_part_key.is_not(None),
                    func.upper(func.replace(Policy.vehicle_registration, " ", "")) == norm_reg,
                )
                .distinct()
                .limit(50)
            )
        ).all()
        return [
            {
                "part_key": str(part_key),
                "claim_id": int(other_id),
                "claim_number": str(claim_number),
                "status": str(other_status),
            }
            for part_key, other_id, claim_number, other_status in rows
            if part_key
        ]

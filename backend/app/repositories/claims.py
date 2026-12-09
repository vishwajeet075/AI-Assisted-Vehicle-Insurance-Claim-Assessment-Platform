from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.db.models import Claim, ClaimDocument, ClaimHistory, ClaimImage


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

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Claim, Policy


class PolicyRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_policy_number(self, policy_number: str) -> Policy | None:
        result = await self._session.execute(
            select(Policy).where(Policy.policy_number == policy_number)
        )
        return result.scalar_one_or_none()

    async def get_by_number_for_customer(
        self, policy_number: str, customer_id: int
    ) -> Policy | None:
        result = await self._session.execute(
            select(Policy).where(
                Policy.policy_number == policy_number,
                Policy.customer_id == customer_id,
            )
        )
        return result.scalar_one_or_none()

    async def list_for_customer(self, customer_id: int) -> list[Policy]:
        result = await self._session.execute(
            select(Policy).where(Policy.customer_id == customer_id).order_by(Policy.id)
        )
        return list(result.scalars().all())

    async def open_claim_counts_for_customer(self, customer_id: int) -> dict[int, int]:
        rows = await self._session.execute(
            select(Claim.policy_id, func.count(Claim.id))
            .where(
                Claim.customer_id == customer_id,
                Claim.status.in_(("draft", "processing", "under_review", "action_required")),
            )
            .group_by(Claim.policy_id)
        )
        return {int(policy_id): int(count) for policy_id, count in rows.all()}

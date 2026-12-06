from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Policy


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

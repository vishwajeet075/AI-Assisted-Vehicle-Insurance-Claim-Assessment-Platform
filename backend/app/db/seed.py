import asyncio
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import ClaimHistory, Policy, RepairPriceReference, User
from app.db.repair_price_seed import (
    REPAIR_PRICE_REFERENCES,
    RETIRED_REPAIR_PRICE_VERSIONS,
)
from app.db.session import dispose_database_engine, get_session_factory
from app.policies.fixtures import POLICY_FIXTURES

SEED_CUSTOMER_EMAIL = "demo.customer@example.test"
POLICIES = POLICY_FIXTURES
HISTORY = (
    {
        "mock_reference": "HIST001",
        "claim_date": date(2024, 3, 10),
        "claim_type": "accidental_damage",
        "reported_amount": Decimal("18000.00"),
        "outcome": "settled",
    },
    {
        "mock_reference": "HIST002",
        "claim_date": date(2025, 2, 20),
        "claim_type": "windshield",
        "reported_amount": Decimal("7500.00"),
        "outcome": "settled",
    },
)


async def _upsert(
    session: AsyncSession,
    model: type[Any],
    lookup_field: str,
    lookup_value: Any,
    values: dict[str, Any],
) -> Any:
    result = await session.execute(
        select(model).where(getattr(model, lookup_field) == lookup_value)
    )
    instance = result.scalar_one_or_none()
    if instance is None:
        instance = model(**values)
        session.add(instance)
    else:
        for field, value in values.items():
            if field != lookup_field:
                setattr(instance, field, value)
    return instance


async def seed_database(
    session_factory: async_sessionmaker[AsyncSession] | None = None,
) -> None:
    if session_factory is None:
        session_factory = get_session_factory()
    async with session_factory() as session, session.begin():
        await session.execute(
            update(RepairPriceReference)
            .where(
                RepairPriceReference.fixture_version.in_(
                    RETIRED_REPAIR_PRICE_VERSIONS
                )
            )
            .values(active=False)
        )
        customer = await _upsert(
            session,
            User,
            "email",
            SEED_CUSTOMER_EMAIL,
            {
                "email": SEED_CUSTOMER_EMAIL,
                "password_hash": None,
                "role": "customer",
            },
        )
        await session.flush()

        for policy_data in POLICIES:
            await _upsert(
                session,
                Policy,
                "policy_number",
                policy_data["policy_number"],
                {"customer_id": customer.id, **policy_data},
            )

        for reference_data in REPAIR_PRICE_REFERENCES:
            await _upsert(
                session,
                RepairPriceReference,
                "reference_key",
                reference_data["reference_key"],
                reference_data,
            )

        for history_data in HISTORY:
            await _upsert(
                session,
                ClaimHistory,
                "mock_reference",
                history_data["mock_reference"],
                {"customer_id": customer.id, **history_data},
            )


async def main() -> None:
    try:
        await seed_database()
    finally:
        await dispose_database_engine()


if __name__ == "__main__":
    asyncio.run(main())

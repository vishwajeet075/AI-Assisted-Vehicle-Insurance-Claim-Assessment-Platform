import asyncio
import os
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.auth.passwords import hash_password

from app.db.models import (
    CatalogPriceEntry,
    ClaimHistory,
    Policy,
    RepairPriceReference,
    RepairTaxonomy,
    User,
    VehicleCatalog,
)
from app.db.repair_catalog_seed import (
    CATALOG_PRICE_ENTRIES,
    REPAIR_TAXONOMY_ENTRIES,
    VEHICLE_CATALOG_ENTRIES,
)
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

        for role_name, email_var, pass_var in (
            ("claims_officer", "APP_SEED_OFFICER_EMAIL", "APP_SEED_OFFICER_PASSWORD"),
            (
                "fraud_investigator",
                "APP_SEED_INVESTIGATOR_EMAIL",
                "APP_SEED_INVESTIGATOR_PASSWORD",
            ),
        ):
            staff_email = os.environ.get(email_var, "").strip()
            staff_password = os.environ.get(pass_var, "")
            if staff_email and len(staff_password) >= 12:
                await _upsert(
                    session,
                    User,
                    "email",
                    staff_email,
                    {
                        "email": staff_email,
                        "password_hash": hash_password(staff_password),
                        "role": role_name,
                        "is_active": True,
                    },
                )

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

        vehicle_ids: dict[tuple[str, str], int] = {}
        for vehicle_data in VEHICLE_CATALOG_ENTRIES:
            existing_vehicle = await session.scalar(
                select(VehicleCatalog).where(
                    VehicleCatalog.make == vehicle_data["make"],
                    VehicleCatalog.model == vehicle_data["model"],
                    VehicleCatalog.year_from == vehicle_data["year_from"],
                    VehicleCatalog.year_to == vehicle_data["year_to"],
                )
            )
            if existing_vehicle is None:
                existing_vehicle = VehicleCatalog(**vehicle_data)
                session.add(existing_vehicle)
                await session.flush()
            else:
                for field, value in vehicle_data.items():
                    setattr(existing_vehicle, field, value)
            vehicle_ids[(vehicle_data["make"], vehicle_data["model"])] = existing_vehicle.id

        taxonomy_ids: dict[str, int] = {}
        for tax_data in REPAIR_TAXONOMY_ENTRIES:
            tax_obj = await _upsert(
                session,
                RepairTaxonomy,
                "scope_key",
                tax_data["scope_key"],
                tax_data,
            )
            await session.flush()
            taxonomy_ids[tax_data["scope_key"]] = tax_obj.id

        for entry_data in CATALOG_PRICE_ENTRIES:
            payload = {
                "entry_key": entry_data["entry_key"],
                "taxonomy_id": taxonomy_ids[entry_data["scope_key"]],
                "vehicle_catalog_id": (
                    vehicle_ids[entry_data["vehicle_key"]]
                    if entry_data["vehicle_key"] is not None
                    else None
                ),
                "vehicle_class": entry_data["vehicle_class"],
                "variant_scope": entry_data["variant_scope"],
                "price_basis": entry_data["price_basis"],
                "minimum_amount": entry_data["minimum_amount"],
                "maximum_amount": entry_data["maximum_amount"],
                "currency": entry_data["currency"],
                "region": entry_data["region"],
                "unit": entry_data["unit"],
                "gst_rate_pct": entry_data["gst_rate_pct"],
                "source_title": entry_data["source_title"],
                "source_url": entry_data["source_url"],
                "source_observed_at": entry_data["source_observed_at"],
                "reference_origin": entry_data["reference_origin"],
                "catalog_version": entry_data["catalog_version"],
                "active": entry_data["active"],
            }
            await _upsert(
                session,
                CatalogPriceEntry,
                "entry_key",
                payload["entry_key"],
                payload,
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

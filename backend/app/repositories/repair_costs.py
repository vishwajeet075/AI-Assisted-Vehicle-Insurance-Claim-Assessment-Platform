from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models import (
    CatalogPriceEntry,
    RepairCostMaster,
    RepairPriceReference,
    RepairTaxonomy,
    VehicleCatalog,
)


class RepairCostRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_active_by_part_keys(
        self, part_keys: Sequence[str]
    ) -> list[RepairCostMaster]:
        if not part_keys:
            return []

        result = await self._session.execute(
            select(RepairCostMaster)
            .where(
                RepairCostMaster.part_key.in_(part_keys),
                RepairCostMaster.active.is_(True),
            )
            .order_by(RepairCostMaster.part_key)
        )
        return list(result.scalars().all())

    async def list_active(self) -> list[RepairCostMaster]:
        result = await self._session.execute(
            select(RepairCostMaster)
            .where(RepairCostMaster.active.is_(True))
            .order_by(RepairCostMaster.part_key)
        )
        return list(result.scalars().all())


class RepairPriceReferenceRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_active(self) -> list[RepairPriceReference]:
        result = await self._session.execute(
            select(RepairPriceReference)
            .where(RepairPriceReference.active.is_(True))
            .order_by(
                RepairPriceReference.scope_type,
                RepairPriceReference.scope_key,
                RepairPriceReference.make,
                RepairPriceReference.model,
                RepairPriceReference.model_year,
                RepairPriceReference.vehicle_class,
                RepairPriceReference.price_basis,
            )
        )
        return list(result.scalars().all())


class NormalizedRepairCatalogRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_active_bundle(
        self,
    ) -> tuple[list[VehicleCatalog], list[RepairTaxonomy], list[CatalogPriceEntry]]:
        vehicles = list(
            (
                await self._session.execute(
                    select(VehicleCatalog)
                    .where(VehicleCatalog.active.is_(True))
                    .order_by(VehicleCatalog.make, VehicleCatalog.model, VehicleCatalog.year_from)
                )
            )
            .scalars()
            .all()
        )
        taxonomy = list(
            (
                await self._session.execute(
                    select(RepairTaxonomy)
                    .where(RepairTaxonomy.active.is_(True))
                    .order_by(RepairTaxonomy.scope_type, RepairTaxonomy.scope_key)
                )
            )
            .scalars()
            .all()
        )
        entries = list(
            (
                await self._session.execute(
                    select(CatalogPriceEntry)
                    .options(
                        selectinload(CatalogPriceEntry.taxonomy),
                        selectinload(CatalogPriceEntry.vehicle_catalog),
                    )
                    .where(CatalogPriceEntry.active.is_(True))
                    .order_by(CatalogPriceEntry.entry_key)
                )
            )
            .scalars()
            .all()
        )
        return vehicles, taxonomy, entries

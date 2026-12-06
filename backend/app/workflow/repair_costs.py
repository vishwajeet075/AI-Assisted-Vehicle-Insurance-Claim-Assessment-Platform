from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from urllib.parse import urlsplit

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.repositories.repair_costs import RepairPriceReferenceRepository
from app.workflow.agents import AgentExecutionError


@dataclass(frozen=True)
class RepairPriceReference:
    reference_key: str
    scope_type: str
    scope_key: str
    make: str | None
    model: str | None
    model_year: int | None
    vehicle_class: str | None
    price_basis: str
    minimum_amount: Decimal
    maximum_amount: Decimal
    currency: str
    region: str
    unit: str
    source_title: str
    source_url: str | None
    source_observed_at: date | None
    fixture_version: str
    reference_origin: str = "public_source"


@dataclass(frozen=True)
class RepairCostCatalog:
    prices: dict[str, Decimal]
    version: str
    references: tuple[RepairPriceReference, ...] = ()


class RepairCostCatalogLoader:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def load(self) -> RepairCostCatalog:
        try:
            async with self._session_factory() as session:
                records = await RepairPriceReferenceRepository(session).list_active()
        except SQLAlchemyError as error:
            raise AgentExecutionError(
                "repair_cost_catalog_unavailable",
                "The repair-cost reference data could not be retrieved.",
                retryable=True,
            ) from error

        if not records:
            return RepairCostCatalog(prices={}, version="repair-kb-empty")
        versions = {record.fixture_version for record in records}
        currencies = {record.currency for record in records}
        regions = {record.region for record in records}
        if (
            len(versions) != 1
            or not next(iter(versions), "")
            or currencies != {"INR"}
            or regions != {"IN"}
        ):
            raise AgentExecutionError(
                "repair_cost_catalog_invalid",
                "Repair-cost reference data has mixed versions, currencies, or regions.",
            )
        references: list[RepairPriceReference] = []
        for record in records:
            if (
                record.scope_type not in {"part", "operation"}
                or not record.scope_key
                or record.minimum_amount <= 0
                or record.maximum_amount < record.minimum_amount
                or not record.source_title
                or record.reference_origin not in {"public_source", "educational_fixture"}
                or (
                    record.reference_origin == "public_source"
                    and (
                        not record.source_url
                        or urlsplit(record.source_url).scheme != "https"
                        or not urlsplit(record.source_url).netloc
                        or record.source_observed_at is None
                    )
                )
                or (
                    record.reference_origin == "educational_fixture"
                    and (
                        record.source_url is not None
                        or record.source_observed_at is not None
                        or record.price_basis != "illustrative"
                    )
                )
                or (
                    record.reference_origin == "public_source"
                    and record.price_basis == "illustrative"
                )
                or record.price_basis
                not in (
                    {"oem", "aftermarket", "illustrative"}
                    if record.scope_type == "part"
                    else {"standard", "illustrative"}
                )
                or record.unit not in {"each", "per_job", "per_vehicle"}
                or (
                    record.scope_type == "part"
                    and (
                        not all((record.make, record.model, record.model_year))
                        or record.vehicle_class is not None
                    )
                )
                or (
                    record.scope_type == "operation"
                    and (
                        not record.vehicle_class
                        or any((record.make, record.model, record.model_year))
                    )
                )
            ):
                raise AgentExecutionError(
                    "repair_cost_catalog_invalid",
                    "Repair-cost reference data contains invalid scope, price, or provenance.",
                )
            references.append(
                RepairPriceReference(
                    reference_key=record.reference_key,
                    scope_type=record.scope_type,
                    scope_key=record.scope_key,
                    make=record.make,
                    model=record.model,
                    model_year=record.model_year,
                    vehicle_class=record.vehicle_class,
                    price_basis=record.price_basis,
                    minimum_amount=record.minimum_amount,
                    maximum_amount=record.maximum_amount,
                    currency=record.currency,
                    region=record.region,
                    unit=record.unit,
                    source_title=record.source_title,
                    source_url=record.source_url,
                    source_observed_at=record.source_observed_at,
                    fixture_version=record.fixture_version,
                    reference_origin=record.reference_origin,
                )
            )
        return RepairCostCatalog(
            prices={},
            version=next(iter(versions)),
            references=tuple(references),
        )

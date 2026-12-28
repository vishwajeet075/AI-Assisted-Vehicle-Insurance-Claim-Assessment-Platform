from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from urllib.parse import urlsplit

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.repositories.repair_costs import (
    NormalizedRepairCatalogRepository,
    RepairPriceReferenceRepository,
)
from app.workflow.agents import AgentExecutionError


@dataclass(frozen=True)
class VehicleCatalogEntry:
    make: str
    model: str
    year_from: int
    year_to: int
    vehicle_class: str
    segment: str = "mass"


@dataclass(frozen=True)
class RepairTaxonomyEntry:
    scope_type: str
    scope_key: str
    display_name: str
    material_type: str
    default_depreciation_pct: Decimal = Decimal("0.00")
    is_consumable: bool = False
    synonyms: tuple[str, ...] = ()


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
    year_from: int | None = None
    year_to: int | None = None
    variant_scope: str = "all"
    gst_rate_pct: Decimal = Decimal("18.00")
    material_type: str | None = None
    default_depreciation_pct: Decimal = Decimal("0.00")
    is_consumable: bool = False


@dataclass(frozen=True)
class RepairCostCatalog:
    prices: dict[str, Decimal]
    version: str
    references: tuple[RepairPriceReference, ...] = ()
    vehicles: tuple[VehicleCatalogEntry, ...] = ()
    taxonomy: dict[str, RepairTaxonomyEntry] = field(default_factory=dict)

    @property
    def part_keys(self) -> set[str]:
        keys = set(self.prices)
        keys.update(
            key
            for key, item in self.taxonomy.items()
            if item.scope_type == "part"
        )
        return keys


def _validate_reference_record(
    *,
    scope_type: str,
    scope_key: str,
    minimum_amount: Decimal,
    maximum_amount: Decimal,
    source_title: str,
    reference_origin: str,
    source_url: str | None,
    source_observed_at: date | None,
    price_basis: str,
    unit: str,
    currency: str,
    region: str,
    make: str | None,
    model: str | None,
    year_ok: bool,
    vehicle_class: str | None,
) -> None:
    if (
        currency != "INR"
        or region != "IN"
        or scope_type not in {"part", "operation", "consumable"}
        or not scope_key
        or minimum_amount <= 0
        or maximum_amount < minimum_amount
        or not source_title
        or reference_origin not in {"public_source", "educational_fixture", "insurer_schedule"}
        or (
            reference_origin == "public_source"
            and (
                not source_url
                or urlsplit(source_url).scheme != "https"
                or not urlsplit(source_url).netloc
                or source_observed_at is None
            )
        )
        or (
            reference_origin == "educational_fixture"
            and (
                source_url is not None
                or source_observed_at is not None
                or price_basis != "illustrative"
            )
        )
        or (reference_origin == "public_source" and price_basis == "illustrative")
        or price_basis
        not in (
            {"oem", "aftermarket", "illustrative"}
            if scope_type == "part"
            else {"standard", "illustrative"}
        )
        or unit not in {"each", "per_panel", "per_job", "per_hour", "per_vehicle"}
        or (
            scope_type == "part"
            and (not make or not model or not year_ok or vehicle_class is not None)
        )
        or (
            scope_type in {"operation", "consumable"}
            and (not vehicle_class or any((make, model)))
        )
    ):
        raise AgentExecutionError(
            "repair_cost_catalog_invalid",
            "Repair-cost reference data contains invalid scope, price, or provenance.",
        )


class RepairCostCatalogLoader:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def load(self) -> RepairCostCatalog:
        try:
            async with self._session_factory() as session:
                if hasattr(session, "execute"):
                    vehicles, taxonomy_rows, entries = await NormalizedRepairCatalogRepository(
                        session
                    ).list_active_bundle()
                    if entries:
                        return self._build_normalized_catalog(vehicles, taxonomy_rows, entries)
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
            _validate_reference_record(
                scope_type=record.scope_type,
                scope_key=record.scope_key,
                minimum_amount=record.minimum_amount,
                maximum_amount=record.maximum_amount,
                source_title=record.source_title,
                reference_origin=record.reference_origin,
                source_url=record.source_url,
                source_observed_at=record.source_observed_at,
                price_basis=record.price_basis,
                unit=record.unit,
                currency=record.currency,
                region=record.region,
                make=record.make,
                model=record.model,
                year_ok=record.model_year is not None,
                vehicle_class=record.vehicle_class,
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

    def _build_normalized_catalog(
        self,
        vehicle_rows: list[object],
        taxonomy_rows: list[object],
        entry_rows: list[object],
    ) -> RepairCostCatalog:
        vehicles = tuple(
            VehicleCatalogEntry(
                make=row.make,
                model=row.model,
                year_from=row.year_from,
                year_to=row.year_to,
                vehicle_class=row.vehicle_class,
                segment=row.segment,
            )
            for row in vehicle_rows
        )
        taxonomy = {
            row.scope_key: RepairTaxonomyEntry(
                scope_type=row.scope_type,
                scope_key=row.scope_key,
                display_name=row.display_name,
                material_type=row.material_type,
                default_depreciation_pct=row.default_depreciation_pct,
                is_consumable=bool(row.is_consumable),
                synonyms=tuple(row.synonyms_json or ()),
            )
            for row in taxonomy_rows
        }
        references: list[RepairPriceReference] = []
        versions: set[str] = set()
        for entry in entry_rows:
            tax = entry.taxonomy
            veh = entry.vehicle_catalog
            make = veh.make if veh is not None else None
            model = veh.model if veh is not None else None
            year_from = veh.year_from if veh is not None else None
            year_to = veh.year_to if veh is not None else None
            _validate_reference_record(
                scope_type=tax.scope_type,
                scope_key=tax.scope_key,
                minimum_amount=entry.minimum_amount,
                maximum_amount=entry.maximum_amount,
                source_title=entry.source_title,
                reference_origin=entry.reference_origin,
                source_url=entry.source_url,
                source_observed_at=entry.source_observed_at,
                price_basis=entry.price_basis,
                unit=entry.unit,
                currency=entry.currency,
                region=entry.region,
                make=make,
                model=model,
                year_ok=(year_from is not None and year_to is not None),
                vehicle_class=entry.vehicle_class,
            )
            if not entry.catalog_version:
                raise AgentExecutionError(
                    "repair_cost_catalog_invalid",
                    "Catalog price entry is missing a catalog_version.",
                )
            versions.add(entry.catalog_version)
            references.append(
                RepairPriceReference(
                    reference_key=entry.entry_key,
                    scope_type=tax.scope_type,
                    scope_key=tax.scope_key,
                    make=make,
                    model=model,
                    model_year=year_from,
                    vehicle_class=entry.vehicle_class,
                    price_basis=entry.price_basis,
                    minimum_amount=entry.minimum_amount,
                    maximum_amount=entry.maximum_amount,
                    currency=entry.currency,
                    region=entry.region,
                    unit=entry.unit,
                    source_title=entry.source_title,
                    source_url=entry.source_url,
                    source_observed_at=entry.source_observed_at,
                    fixture_version=entry.catalog_version,
                    reference_origin=entry.reference_origin,
                    year_from=year_from,
                    year_to=year_to,
                    variant_scope=entry.variant_scope,
                    gst_rate_pct=entry.gst_rate_pct,
                    material_type=tax.material_type,
                    default_depreciation_pct=tax.default_depreciation_pct,
                    is_consumable=bool(tax.is_consumable),
                )
            )
        return RepairCostCatalog(
            prices={},
            version=sorted(versions)[-1] if versions else "repair-kb-empty",
            references=tuple(references),
            vehicles=vehicles,
            taxonomy=taxonomy,
        )

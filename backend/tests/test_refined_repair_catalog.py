import asyncio
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.base import Base
from app.db.models import CatalogPriceEntry, RepairTaxonomy, VehicleCatalog
from app.db.repair_catalog_seed import (
    CATALOG_PRICE_ENTRIES,
    REPAIR_TAXONOMY_ENTRIES,
    VEHICLE_CATALOG_ENTRIES,
)
from app.db.seed import seed_database
from app.workflow.repair_costs import RepairCostCatalogLoader
from app.workflow.repair_knowledge_base import (
    calculate_material_parts_depreciation,
    estimate_from_repair_knowledge_base,
)


def test_normalized_catalog_seed_loads_year_ranges_synonyms_and_gst() -> None:
    async def exercise() -> None:
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            sf = async_sessionmaker(engine, expire_on_commit=False)
            await seed_database(sf)

            async with sf() as session:
                vehicle_cnt = await session.scalar(
                    select(func.count()).select_from(VehicleCatalog)
                )
                assert vehicle_cnt == len(VEHICLE_CATALOG_ENTRIES)
                taxonomy_cnt = await session.scalar(
                    select(func.count()).select_from(RepairTaxonomy)
                )
                assert taxonomy_cnt == len(REPAIR_TAXONOMY_ENTRIES)
                assert await session.scalar(
                    select(func.count()).select_from(CatalogPriceEntry)
                ) == len(CATALOG_PRICE_ENTRIES)

            catalog = await RepairCostCatalogLoader(sf).load()
            assert catalog.version == "repair-kb-2026-12-v3"
            assert "RADIATOR" in catalog.part_keys
            assert "AC_CONDENSER" in catalog.part_keys
            assert "CONSUMABLES" in catalog.taxonomy
            assert catalog.taxonomy["BUMPER"].material_type == "plastic_nylon_rubber"
            assert catalog.taxonomy["WINDSHIELD"].default_depreciation_pct == Decimal("0.00")

            # Year-range lookup: 2023 Tata Nexon matches 2020-2023 Nexon catalog!
            state = {
                "vehicle_make": "Tata",
                "vehicle_model": "Nexon",
                "vehicle_year": 2023,
                "estimate_extraction": {
                    "status": "succeeded",
                    "line_items": [
                        {
                            "description": "Engine Cooling Radiator Assy",
                            "category": "part",
                            "normalized_part_key": None,
                            "quantity": 1,
                            "line_total": 7500.0,
                        },
                        {
                            "description": "Coolant & Fasteners Kit",
                            "category": "other",
                            "normalized_part_key": None,
                            "quantity": 1,
                            "line_total": 1800.0,
                        },
                        {
                            "description": "2-Panel Painting & Refinish",
                            "category": "paint",
                            "normalized_part_key": None,
                            "quantity": 2,
                            "line_total": 7000.0,
                        },
                        {
                            "description": "GST 18%",
                            "category": "tax",
                            "normalized_part_key": None,
                            "quantity": None,
                            "line_total": 2934.0,
                        },
                    ],
                },
            }
            result = estimate_from_repair_knowledge_base(state, catalog)
            assert result["evidence_coverage"] == 1.0
            assert result["uncovered_scopes"] == []
            assert "part:RADIATOR:1" in result["scope_keys"]
            assert "consumable:CONSUMABLES:2" in result["scope_keys"]
            assert "operation:PAINTING:3" in result["scope_keys"]
            # Painting per_panel x 2 panels (2500-5500 -> 5000-11000)
            paint_est = next(
                s for s in result["scope_estimates"] if s["scope"] == "operation:PAINTING:3"
            )
            assert paint_est["expected_min"] == 5000.0
            assert paint_est["expected_max"] == 11000.0
            assert result["tax_validation"]["status"] == "ok"

            # Excessive GST test: INR 15,000 tax on ~23k pre-tax ceiling
            inflated_state = {
                **state,
                "estimate_extraction": {
                    "status": "succeeded",
                    "line_items": [
                        *state["estimate_extraction"]["line_items"][:-1],
                        {
                            "description": "GST",
                            "category": "tax",
                            "normalized_part_key": None,
                            "quantity": None,
                            "line_total": 15000.0,
                        },
                    ],
                },
            }
            inflated = estimate_from_repair_knowledge_base(inflated_state, catalog)
            assert inflated["tax_validation"]["status"] == "excessive"

            # Material-aware depreciation test (2-year vehicle: plastic 50%, glass 0%, metal 20%)
            deduction, note = calculate_material_parts_depreciation(
                catalog=catalog,
                line_items=[
                    {"category": "part", "normalized_part_key": "BUMPER", "line_total": 10000.0},
                    {"category": "part", "normalized_part_key": "WINDSHIELD", "line_total": 5000.0},
                    {"category": "part", "normalized_part_key": "HOOD", "line_total": 10000.0},
                ],
                age_years=2,
                reported_basis=Decimal("25000.00"),
            )
            # 10000*0.50 + 5000*0.00 + 10000*0.20 = 5000 + 0 + 2000 = 7000
            assert deduction == Decimal("7000.00")
            assert note is not None and "material-based depreciation" in note.lower()
        finally:
            await engine.dispose()

    asyncio.run(exercise())

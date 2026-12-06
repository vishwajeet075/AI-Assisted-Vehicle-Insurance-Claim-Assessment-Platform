from datetime import date
from decimal import Decimal

from app.db.repair_price_seed import REPAIR_PRICE_REFERENCES
from app.workflow.repair_costs import RepairCostCatalog, RepairPriceReference
from app.workflow.repair_knowledge_base import estimate_from_repair_knowledge_base


def _reference(
    *,
    key: str,
    scope_type: str,
    scope_key: str,
    minimum: str,
    maximum: str,
    basis: str,
    unit: str,
    make: str | None = None,
    model: str | None = None,
    year: int | None = None,
    vehicle_class: str | None = None,
    reference_origin: str = "public_source",
) -> RepairPriceReference:
    is_public = reference_origin == "public_source"
    return RepairPriceReference(
        reference_key=key,
        scope_type=scope_type,
        scope_key=scope_key,
        make=make,
        model=model,
        model_year=year,
        vehicle_class=vehicle_class,
        price_basis=basis,
        minimum_amount=Decimal(minimum),
        maximum_amount=Decimal(maximum),
        currency="INR",
        region="IN",
        unit=unit,
        source_title=f"Verified source for {scope_key}",
        source_url=f"https://example.test/{key}" if is_public else None,
        source_observed_at=date(2026, 1, 15) if is_public else None,
        fixture_version="repair-kb-v1",
        reference_origin=reference_origin,
    )


def test_pricing_uses_only_exact_vehicle_garage_lines_and_known_operations() -> None:
    catalog = RepairCostCatalog(
        prices={},
        version="repair-kb-v1",
        references=(
            _reference(
                key="bumper-oem",
                scope_type="part",
                scope_key="BUMPER",
                minimum="100",
                maximum="120",
                basis="oem",
                unit="each",
                make="Tata",
                model="Nexon",
                year=2022,
            ),
            _reference(
                key="bumper-aftermarket",
                scope_type="part",
                scope_key="BUMPER",
                minimum="80",
                maximum="90",
                basis="aftermarket",
                unit="each",
                make="Tata",
                model="Nexon",
                year=2022,
            ),
            _reference(
                key="headlight-oem",
                scope_type="part",
                scope_key="HEADLIGHT",
                minimum="300",
                maximum="350",
                basis="oem",
                unit="each",
                make="Tata",
                model="Nexon",
                year=2022,
            ),
            _reference(
                key="denting-hatchback",
                scope_type="operation",
                scope_key="DENTING",
                minimum="5000",
                maximum="7000",
                basis="standard",
                unit="per_job",
                vehicle_class="compact_suv",
            ),
        ),
    )
    state = {
        "vehicle_make": "Tata",
        "vehicle_model": "Nexon",
        "vehicle_year": 2022,
        "damage_result": {"status": "succeeded", "damaged_parts": ["HEADLIGHT"]},
        "estimate_extraction": {
            "status": "succeeded",
            "line_items": [
                {
                    "description": "Bumper replacement",
                    "category": "part",
                    "normalized_part_key": "BUMPER",
                    "quantity": 2,
                    "line_total": 400,
                },
                {
                    "description": "Denting Labour",
                    "category": "labor",
                    "normalized_part_key": None,
                    "quantity": None,
                    "line_total": 6000,
                },
                {
                    "description": "GST",
                    "category": "tax",
                    "normalized_part_key": None,
                    "quantity": None,
                    "line_total": 100,
                },
                {
                    "description": "Discount",
                    "category": "discount",
                    "normalized_part_key": None,
                    "quantity": None,
                    "line_total": 20,
                },
            ],
        },
    }

    result = estimate_from_repair_knowledge_base(state, catalog)

    assert result["expected_min"] == 5240.0
    assert result["expected_max"] == 7320.0
    assert result["evidence_coverage"] == 1.0
    assert result["uncovered_scopes"] == []
    assert result["part_keys"] == ["BUMPER"]
    assert {source["price_basis"] for source in result["sources"]} == {
        "oem",
        "aftermarket",
        "standard",
    }
    assert result["scope_estimates"] == [
        {
            "line_number": 1,
            "scope": "part:BUMPER:1",
            "expected_min": 160.0,
            "expected_max": 240.0,
            "source_ids": [
                "bumper-oem:part:BUMPER:1",
                "bumper-aftermarket:part:BUMPER:1",
            ],
        },
        {
            "line_number": 2,
            "scope": "operation:DENTING:2",
            "expected_min": 5000.0,
            "expected_max": 7000.0,
            "source_ids": ["denting-hatchback:operation:DENTING:2"],
        },
    ]


def test_missing_exact_vehicle_reference_is_unpriced_not_proxied() -> None:
    catalog = RepairCostCatalog(
        prices={},
        version="repair-kb-v1",
        references=(
            _reference(
                key="bumper-other-year",
                scope_type="part",
                scope_key="BUMPER",
                minimum="100",
                maximum="120",
                basis="oem",
                unit="each",
                make="Tata",
                model="Nexon",
                year=2021,
            ),
        ),
    )
    state = {
        "vehicle_make": "Tata",
        "vehicle_model": "Nexon",
        "vehicle_year": 2022,
        "estimate_extraction": {
            "status": "succeeded",
            "line_items": [
                {
                    "description": "Bumper replacement",
                    "category": "part",
                    "normalized_part_key": "BUMPER",
                    "quantity": 1,
                    "line_total": 100,
                }
            ],
        },
    }

    result = estimate_from_repair_knowledge_base(state, catalog)

    assert result["expected_min"] is None
    assert result["expected_max"] is None
    assert result["evidence_coverage"] == 0.0
    assert result["uncovered_scopes"] == ["part:BUMPER:1"]
    assert result["sources"] == []


def test_educational_references_fill_gaps_without_overriding_public_prices() -> None:
    catalog = RepairCostCatalog(
        prices={},
        version="repair-kb-v2",
        references=(
            _reference(
                key="bumper-public",
                scope_type="part",
                scope_key="BUMPER",
                minimum="100",
                maximum="120",
                basis="oem",
                unit="each",
                make="Tata",
                model="Nexon",
                year=2022,
            ),
            _reference(
                key="bumper-educational",
                scope_type="part",
                scope_key="BUMPER",
                minimum="50",
                maximum="60",
                basis="illustrative",
                unit="each",
                make="Tata",
                model="Nexon",
                year=2022,
                reference_origin="educational_fixture",
            ),
            _reference(
                key="painting-educational",
                scope_type="operation",
                scope_key="PAINTING",
                minimum="250",
                maximum="400",
                basis="illustrative",
                unit="per_job",
                vehicle_class="compact_suv",
                reference_origin="educational_fixture",
            ),
        ),
    )
    state = {
        "vehicle_make": "Tata",
        "vehicle_model": "Nexon",
        "vehicle_year": 2022,
        "estimate_extraction": {
            "status": "succeeded",
            "line_items": [
                {
                    "description": "Bumper replacement",
                    "category": "part",
                    "normalized_part_key": "BUMPER",
                    "quantity": 1,
                    "line_total": 110,
                },
                {
                    "description": "Painting Labour",
                    "category": "labor",
                    "normalized_part_key": None,
                    "quantity": None,
                    "line_total": 300,
                },
            ],
        },
    }

    result = estimate_from_repair_knowledge_base(state, catalog)

    assert result["expected_min"] == 350.0
    assert result["expected_max"] == 520.0
    assert result["evidence_coverage"] == 1.0
    assert {source["reference_origin"] for source in result["sources"]} == {
        "public_source",
        "educational_fixture",
    }
    assert {source["scope"] for source in result["sources"]} == {
        "part:BUMPER:1",
        "operation:PAINTING:2",
    }
    assert "not verified market quotations" in result["notes"]


def test_seeded_demo_catalog_covers_the_logged_tata_repair_scopes() -> None:
    references = tuple(
        RepairPriceReference(
            **{
                key: value
                for key, value in reference_data.items()
                if key != "active"
            }
        )
        for reference_data in REPAIR_PRICE_REFERENCES
    )
    catalog = RepairCostCatalog(
        prices={},
        version="repair-kb-2026-11-v2",
        references=references,
    )
    state = {
        "vehicle_make": "Tata",
        "vehicle_model": "Nexon",
        "vehicle_year": 2022,
        "estimate_extraction": {
            "status": "succeeded",
            "line_items": [
                {
                    "description": "Rear Bumper Assembly Replacement",
                    "category": "part",
                    "normalized_part_key": "BUMPER",
                    "quantity": 1,
                    "line_total": 12000,
                },
                {
                    "description": "Rear Bumper Lower Garnish",
                    "category": "part",
                    "normalized_part_key": "GARNISH",
                    "quantity": 1,
                    "line_total": 2000,
                },
                {
                    "description": "Rear Bumper Brackets and Clips",
                    "category": "part",
                    "normalized_part_key": "BRACKET",
                    "quantity": 1,
                    "line_total": 1000,
                },
                {
                    "description": "Rear Reflector Set Replacement",
                    "category": "part",
                    "normalized_part_key": "REFLECTOR",
                    "quantity": 1,
                    "line_total": 1000,
                },
                {
                    "description": "Rear Panel Alignment Labour",
                    "category": "labor",
                    "normalized_part_key": None,
                    "quantity": None,
                    "line_total": 2500,
                },
                {
                    "description": "Denting Labour",
                    "category": "labor",
                    "normalized_part_key": None,
                    "quantity": None,
                    "line_total": 2500,
                },
                {
                    "description": "Painting Labour",
                    "category": "labor",
                    "normalized_part_key": None,
                    "quantity": None,
                    "line_total": 3500,
                },
                {
                    "description": "Mechanical Inspection",
                    "category": "fee",
                    "normalized_part_key": None,
                    "quantity": None,
                    "line_total": 800,
                },
                {
                    "description": "Wheel Alignment Check",
                    "category": "fee",
                    "normalized_part_key": None,
                    "quantity": None,
                    "line_total": 1000,
                },
            ],
        },
    }

    result = estimate_from_repair_knowledge_base(state, catalog)

    assert result["evidence_coverage"] == 1.0
    assert result["uncovered_scopes"] == []
    assert result["expected_min"] is not None
    assert result["expected_max"] is not None
    assert len(result["sources"]) == 9
    assert "operation:PAINTING:7" in result["scope_keys"]
    assert all(
        source["reference_origin"] == "educational_fixture"
        for source in result["sources"]
    )

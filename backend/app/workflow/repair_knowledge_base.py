import re
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from app.workflow.parts import canonical_part_key
from app.workflow.repair_costs import RepairCostCatalog, RepairPriceReference
from app.workflow.state import ClaimState, MarketEstimateResult, MarketEstimateSource

_VEHICLE_CLASSES = {
    ("tata", "nexon"): "compact_suv",
    ("maruti suzuki", "baleno"): "hatchback",
    ("hyundai", "i20"): "hatchback",
}

_OPERATION_ALIASES = {
    "PANEL_ALIGNMENT": ("PANEL ALIGNMENT", "REAR PANEL ALIGNMENT", "CHASSIS ALIGNMENT"),
    "ALIGNMENT": ("ALIGNMENT", "WHEEL ALIGNMENT", "ALIGNMENT CHECK", "BALANCING"),
    "DENTING": ("DENTING", "DENT REPAIR", "PANEL BEATING", "TINKERING"),
    "INSPECTION": ("INSPECTION", "MECHANICAL CHECK", "DIAGNOSTIC CHECK", "SCANNING"),
    "PAINTING": ("PAINTING", "PAINT", "PAINT LABOUR", "PAINT LABOR", "REFINISH"),
    "LABOR": ("LABOUR", "LABOR", "WORKMANSHIP", "R R CHARGES", "FITTING"),
    "CALIBRATION": ("CALIBRATION", "SENSOR CALIBRATION", "HEADLIGHT AIMING"),
    "GLASS_FITTING": ("GLASS FITTING", "WINDSHIELD FITTING", "GLASS BONDING"),
}
_NORMALIZE_TEXT = re.compile(r"[^A-Z0-9]+")


def _normalize_make(value: str) -> str:
    compact = "".join(ch for ch in value.casefold() if ch.isalnum())
    return {"maruti": "marutisuzuki", "tatamotors": "tata"}.get(compact, compact)


def expected_vehicle_class(
    make: object,
    model: object,
    *,
    year: int | None = None,
    catalog: RepairCostCatalog | None = None,
) -> str | None:
    if not isinstance(make, str) or not isinstance(model, str):
        return None
    normalized_make = make.strip().casefold()
    normalized_model = model.strip().casefold()
    if not normalized_make or not normalized_model:
        return None

    if catalog is not None and catalog.vehicles:
        target_make = _normalize_make(make)
        target_model = "".join(ch for ch in normalized_model if ch.isalnum())
        for entry in catalog.vehicles:
            entry_make = _normalize_make(entry.make)
            entry_model = "".join(ch for ch in entry.model.casefold() if ch.isalnum())
            if entry_make == target_make and entry_model == target_model:
                if year is None or entry.year_from <= year <= entry.year_to:
                    return entry.vehicle_class

    return _VEHICLE_CLASSES.get((normalized_make, normalized_model))


def estimate_from_repair_knowledge_base(
    state: ClaimState,
    catalog: RepairCostCatalog,
) -> MarketEstimateResult:
    extraction = state.get("estimate_extraction")
    if extraction is None or extraction.get("status") != "succeeded":
        return _unavailable_result("A successfully extracted garage estimate is required.")

    vehicle_make = state.get("vehicle_make", "").strip()
    vehicle_model = state.get("vehicle_model", "").strip()
    vehicle_year = state.get("vehicle_year")
    if not vehicle_make or not vehicle_model or vehicle_year is None:
        return _unavailable_result("Vehicle make, model, and year are required.")

    vehicle_class = expected_vehicle_class(
        vehicle_make,
        vehicle_model,
        year=int(vehicle_year),
        catalog=catalog,
    )
    line_items = extraction.get("line_items", [])
    scopes: list[dict[str, object]] = []
    adjustments: dict[str, Decimal] = {
        "tax": Decimal("0"),
        "discount": Decimal("0"),
    }

    for index, item in enumerate(line_items, start=1):
        category = str(item.get("category", "other"))
        description = str(item.get("description", ""))
        amount = Decimal(str(item.get("line_total", 0) or 0))
        adjustment_category = (
            category
            if category in adjustments
            else _adjustment_for_description(description)
        )
        if adjustment_category is not None:
            adjustments[adjustment_category] += (
                abs(amount) if adjustment_category == "discount" else amount
            )
            continue

        if category == "part":
            part_key = canonical_part_key(str(item.get("normalized_part_key") or ""))
            if not part_key:
                part_key = _taxonomy_key_for_description(
                    catalog, description, allowed_types={"part", "consumable"}
                ) or ""
            tax_entry = catalog.taxonomy.get(part_key)
            scope_type = (
                tax_entry.scope_type
                if tax_entry is not None
                else ("consumable" if part_key == "CONSUMABLES" else "part")
            )
            scopes.append(
                {
                    "line_number": index,
                    "description": description,
                    "line_total": amount,
                    "scope": f"{scope_type}:{part_key or 'unmapped'}:{index}",
                    "scope_type": scope_type,
                    "scope_key": part_key or None,
                    "category": "other" if scope_type == "consumable" else "parts",
                    "quantity": Decimal(str(item.get("quantity") or 1)),
                }
            )
            continue

        consumable_key = _taxonomy_key_for_description(
            catalog, description, allowed_types={"consumable"}
        )
        if consumable_key is not None:
            scopes.append(
                {
                    "line_number": index,
                    "description": description,
                    "line_total": amount,
                    "scope": f"consumable:{consumable_key}:{index}",
                    "scope_type": "consumable",
                    "scope_key": consumable_key,
                    "category": "other",
                    "quantity": Decimal(str(item.get("quantity") or 1)),
                }
            )
            continue

        operation_key = _operation_for_description(description, catalog=catalog)
        scopes.append(
            {
                "line_number": index,
                "description": description,
                "line_total": amount,
                "scope": f"operation:{operation_key or 'unmapped'}:{index}",
                "scope_type": "operation",
                "scope_key": operation_key,
                "category": category,
                "quantity": (
                    Decimal(str(item["quantity"]))
                    if item.get("quantity") is not None
                    else None
                ),
            }
        )

    breakdown: dict[str, tuple[Decimal, Decimal]] = {}
    uncovered: list[str] = []
    selected_sources: dict[str, MarketEstimateSource] = {}
    scope_estimates: list[dict[str, object]] = []
    total_minimum = Decimal("0")
    total_maximum = Decimal("0")
    pre_tax_ceiling = Decimal("0")

    for scope in scopes:
        matching = _matching_references(
            catalog.references,
            scope_type=str(scope["scope_type"]),
            scope_key=scope["scope_key"],
            vehicle_class=vehicle_class,
            vehicle_make=vehicle_make,
            vehicle_model=vehicle_model,
            vehicle_year=int(vehicle_year),
        )
        public_references = [
            reference for reference in matching if reference.reference_origin == "public_source"
        ]
        if public_references:
            matching = public_references
        quantity = scope["quantity"]
        if not matching or not _quantity_supported(quantity):
            uncovered.append(str(scope["scope"]))
            pre_tax_ceiling += max(Decimal("0"), Decimal(str(scope["line_total"])))
            scope_estimates.append(
                {
                    "line_number": scope["line_number"],
                    "scope": scope["scope"],
                    "expected_min": None,
                    "expected_max": None,
                    "source_ids": [],
                }
            )
            continue

        multiplier = (
            quantity
            if quantity is not None
            and matching[0].unit in {"each", "per_panel", "per_hour", "per_vehicle"}
            else Decimal("1")
        )
        minimum = min(reference.minimum_amount for reference in matching) * multiplier
        maximum = max(reference.maximum_amount for reference in matching) * multiplier
        category = str(scope["category"])
        previous = breakdown.get(category, (Decimal("0"), Decimal("0")))
        breakdown[category] = (previous[0] + minimum, previous[1] + maximum)
        total_minimum += minimum
        total_maximum += maximum
        pre_tax_ceiling += maximum
        scope_source_ids: list[str] = []
        for reference in matching:
            source = _source_for(reference, str(scope["scope"]))
            selected_sources[f"{reference.reference_key}:{scope['scope']}"] = source
            scope_source_ids.append(source["source_id"])
        scope_estimates.append(
            {
                "line_number": scope["line_number"],
                "scope": scope["scope"],
                "expected_min": float(minimum),
                "expected_max": float(maximum),
                "source_ids": scope_source_ids,
            }
        )

    for category, amount in adjustments.items():
        if amount == 0:
            continue
        signed = -amount if category == "discount" else amount
        breakdown[category] = (signed, signed)
        total_minimum += signed
        total_maximum += signed

    tax_validation = _validate_tax(adjustments["tax"], pre_tax_ceiling)
    coverage = (len(scopes) - len(uncovered)) / len(scopes) if scopes else 0.0
    complete = bool(scopes) and not uncovered
    return {
        "status": "succeeded",
        "knowledge_base_version": catalog.version,
        "part_keys": list(
            dict.fromkeys(
                str(scope["scope_key"])
                for scope in scopes
                if scope["scope_type"] == "part" and scope["scope_key"]
            )
        ),
        "expected_min": float(total_minimum) if complete else None,
        "expected_max": float(total_maximum) if complete else None,
        "evidence_coverage": coverage,
        "scope_keys": [str(scope["scope"]) for scope in scopes],
        "scope_estimates": scope_estimates,
        "uncovered_scopes": uncovered,
        "cost_breakdown": {
            category: {"minimum": float(values[0]), "maximum": float(values[1])}
            for category, values in breakdown.items()
        },
        "tax_validation": tax_validation,
        "source_ids": sorted(source["source_id"] for source in selected_sources.values()),
        "sources": list(selected_sources.values()),
        "notes": _catalog_notes(
            catalog,
            scopes,
            uncovered,
            used_educational_references=any(
                source["reference_origin"] == "educational_fixture"
                for source in selected_sources.values()
            ),
            tax_validation=tax_validation,
        ),
    }


def _matching_references(
    references: tuple[RepairPriceReference, ...],
    *,
    scope_type: str,
    scope_key: object,
    vehicle_class: str | None,
    vehicle_make: str,
    vehicle_model: str,
    vehicle_year: int,
) -> list[RepairPriceReference]:
    if not scope_key:
        return []
    if scope_type == "part":
        target_make = _normalize_make(vehicle_make)
        target_model = "".join(ch for ch in vehicle_model.casefold() if ch.isalnum())
        matches: list[RepairPriceReference] = []
        for reference in references:
            if reference.scope_type != "part" or reference.scope_key != scope_key:
                continue
            if not reference.make or not reference.model:
                continue
            if _normalize_make(reference.make) != target_make:
                continue
            ref_model = "".join(ch for ch in reference.model.casefold() if ch.isalnum())
            if ref_model != target_model:
                continue
            if reference.year_from is not None and reference.year_to is not None:
                if not (reference.year_from <= vehicle_year <= reference.year_to):
                    continue
            elif reference.model_year != vehicle_year:
                continue
            matches.append(reference)
        return matches

    if vehicle_class is None:
        return []
    return [
        reference
        for reference in references
        if reference.scope_type == scope_type
        and reference.scope_key == scope_key
        and reference.vehicle_class == vehicle_class
    ]


def _quantity_supported(quantity: Decimal | None) -> bool:
    if quantity is not None and quantity <= 0:
        return False
    return True


def _taxonomy_key_for_description(
    catalog: RepairCostCatalog,
    description: str,
    *,
    allowed_types: set[str],
) -> str | None:
    if not catalog.taxonomy:
        return None
    normalized = f" {_NORMALIZE_TEXT.sub(' ', description.upper()).strip()} "
    if not normalized.strip():
        return None
    best_match: tuple[int, str] | None = None
    for entry in catalog.taxonomy.values():
        if entry.scope_type not in allowed_types:
            continue
        candidates = (entry.scope_key.replace("_", " "), *entry.synonyms)
        for alias in candidates:
            clean_alias = _NORMALIZE_TEXT.sub(" ", alias.upper()).strip()
            if not clean_alias:
                continue
            if f" {clean_alias} " in normalized:
                score = len(clean_alias)
                if best_match is None or score > best_match[0]:
                    best_match = (score, entry.scope_key)
    return best_match[1] if best_match is not None else None


def _operation_for_description(
    description: str,
    *,
    catalog: RepairCostCatalog | None = None,
) -> str | None:
    if catalog is not None:
        matched = _taxonomy_key_for_description(
            catalog, description, allowed_types={"operation"}
        )
        if matched is not None:
            return matched
    normalized = _NORMALIZE_TEXT.sub(" ", description.upper()).strip()
    for operation, aliases in _OPERATION_ALIASES.items():
        if any(
            _NORMALIZE_TEXT.sub(" ", alias.upper()).strip() in normalized
            for alias in aliases
        ):
            return operation
    return None


def _adjustment_for_description(description: str) -> str | None:
    words = set(_NORMALIZE_TEXT.sub(" ", description.upper()).split())
    if words.intersection({"GST", "CGST", "SGST", "IGST", "TAX"}):
        return "tax"
    if words.intersection({"DISCOUNT", "REBATE"}):
        return "discount"
    return None


def _validate_tax(reported_tax: Decimal, pre_tax_ceiling: Decimal) -> dict[str, Any]:
    if reported_tax <= 0:
        return {"status": "none", "reported_tax": 0.0, "max_expected_tax": 0.0}
    max_expected_tax = (pre_tax_ceiling * Decimal("0.28")).quantize(Decimal("0.01"))
    excessive = pre_tax_ceiling > 0 and reported_tax > (max_expected_tax + Decimal("250.00"))
    return {
        "status": "excessive" if excessive else "ok",
        "reported_tax": float(reported_tax),
        "max_expected_tax": float(max_expected_tax),
    }


def calculate_material_parts_depreciation(
    *,
    catalog: RepairCostCatalog | None,
    line_items: list[dict[str, object]],
    age_years: int,
    reported_basis: Decimal,
) -> tuple[Decimal, str | None]:
    part_items = [
        item
        for item in line_items
        if isinstance(item, dict) and item.get("category") == "part"
    ]
    if not part_items:
        return Decimal("0.00"), None

    if catalog is None or not catalog.taxonomy:
        part_total = sum(
            (
                max(Decimal("0.00"), Decimal(str(item.get("line_total", 0) or 0)))
                for item in part_items
            ),
            Decimal("0.00"),
        )
        if part_total <= 0:
            return Decimal("0.00"), None
        part_total = min(part_total, reported_basis)
        if age_years == 0:
            return Decimal("0.00"), "Current-year vehicle: no parts depreciation deducted."
        rate = min(Decimal("0.50"), Decimal("0.10") * Decimal(age_years))
        deduction = (part_total * rate).quantize(Decimal("0.01"))
        percent = int(rate * Decimal("100"))
        return (
            deduction,
            f"Applied {percent}% age-based depreciation on parts (labor, paint, and tax exempt).",
        )

    metal_rate = (
        min(Decimal("0.50"), Decimal("0.10") * Decimal(age_years))
        if age_years > 0
        else Decimal("0.00")
    )
    total_deduction = Decimal("0.00")
    total_part_value = Decimal("0.00")
    for item in part_items:
        amount = max(Decimal("0.00"), Decimal(str(item.get("line_total", 0) or 0)))
        if amount <= 0:
            continue
        total_part_value += amount
        part_key = canonical_part_key(str(item.get("normalized_part_key") or ""))
        if not part_key:
            part_key = _taxonomy_key_for_description(
                catalog, str(item.get("description", "")), allowed_types={"part", "consumable"}
            ) or ""
        tax_entry = catalog.taxonomy.get(part_key)
        if tax_entry is not None and tax_entry.material_type in {
            "plastic_nylon_rubber",
            "electrical",
            "fiberglass",
            "consumable",
            "glass",
        }:
            rate = (tax_entry.default_depreciation_pct / Decimal("100")).quantize(Decimal("0.0001"))
        else:
            rate = metal_rate
        total_deduction += amount * rate

    if total_part_value <= 0:
        return Decimal("0.00"), None
    capped_deduction = min(total_deduction.quantize(Decimal("0.01")), reported_basis)
    return (
        capped_deduction,
        "Applied catalog material-based depreciation "
        "(plastic/electrical 50%, glass 0%, metal age-based; labor and tax exempt).",
    )


def _source_for(
    reference: RepairPriceReference,
    scope: str,
) -> MarketEstimateSource:
    unit_price = (
        f"INR {reference.minimum_amount:,.2f}"
        if reference.minimum_amount == reference.maximum_amount
        else f"INR {reference.minimum_amount:,.2f}-{reference.maximum_amount:,.2f}"
    )
    return {
        "source_id": f"{reference.reference_key}:{scope}",
        "scope": scope,
        "title": reference.source_title,
        "url": reference.source_url,
        "query": f"repair-catalog:{reference.fixture_version}",
        "excerpt": f"{unit_price} per {reference.unit}; price basis: {reference.price_basis}.",
        "retrieved_at": datetime.now(UTC).isoformat(),
        "published_date": (
            reference.source_observed_at.isoformat()
            if reference.source_observed_at is not None
            else None
        ),
        "reference_origin": reference.reference_origin,
        "price_basis": reference.price_basis,
        "unit": reference.unit,
    }


def _catalog_notes(
    catalog: RepairCostCatalog,
    scopes: list[dict[str, object]],
    uncovered: list[str],
    *,
    used_educational_references: bool = False,
    tax_validation: dict[str, Any] | None = None,
) -> str:
    tax_note = (
        " Reported tax exceeds the 28% GST ceiling for the pre-tax repair total "
        "and requires invoice review."
        if tax_validation and tax_validation.get("status") == "excessive"
        else " Extracted tax and discount amounts are carried through from the garage estimate."
    )
    advisory_note = (
        " Benchmark ranges for unquoted operations/parts are advisory catalog references."
        if used_educational_references
        else ""
    )
    if not scopes:
        return (
            f"Repair knowledge base {catalog.version} found no repair or operation lines "
            "to price." + tax_note
        )
    covered = len(scopes) - len(uncovered)
    if uncovered:
        return (
            f"Repair knowledge base {catalog.version} matched {covered} of {len(scopes)} "
            "garage repair scopes. Uncovered scopes remain unpriced and require "
            "claims-officer review." + tax_note + advisory_note
        )
    return (
        f"All {len(scopes)} garage repair scopes matched references in repair knowledge base "
        f"{catalog.version}." + tax_note + advisory_note
    )


def _unavailable_result(message: str) -> MarketEstimateResult:
    return {
        "status": "succeeded",
        "expected_min": None,
        "expected_max": None,
        "evidence_coverage": 0.0,
        "scope_keys": [],
        "uncovered_scopes": [message],
        "cost_breakdown": {},
        "source_ids": [],
        "sources": [],
        "notes": message,
    }

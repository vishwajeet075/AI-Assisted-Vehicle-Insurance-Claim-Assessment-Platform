import re
from datetime import UTC, datetime
from decimal import Decimal

from app.workflow.parts import canonical_part_key
from app.workflow.repair_costs import RepairCostCatalog, RepairPriceReference
from app.workflow.state import ClaimState, MarketEstimateResult, MarketEstimateSource

_VEHICLE_CLASSES = {
    ("tata", "nexon"): "compact_suv",
    ("maruti suzuki", "baleno"): "hatchback",
    ("hyundai", "i20"): "hatchback",
}


def expected_vehicle_class(make: object, model: object) -> str | None:
    if not isinstance(make, str) or not isinstance(model, str):
        return None
    normalized_make = make.strip().casefold()
    normalized_model = model.strip().casefold()
    if not normalized_make or not normalized_model:
        return None
    return _VEHICLE_CLASSES.get((normalized_make, normalized_model))

_OPERATION_ALIASES = {
    "PANEL_ALIGNMENT": ("PANEL ALIGNMENT", "REAR PANEL ALIGNMENT"),
    "ALIGNMENT": ("ALIGNMENT", "WHEEL ALIGNMENT", "ALIGNMENT CHECK"),
    "DENTING": ("DENTING", "DENT REPAIR", "PANEL BEATING"),
    "INSPECTION": ("INSPECTION", "MECHANICAL CHECK", "DIAGNOSTIC CHECK"),
    "PAINTING": ("PAINTING", "PAINT", "PAINT LABOUR", "PAINT LABOR"),
    "LABOR": ("LABOUR", "LABOR", "WORKMANSHIP"),
}
_NORMALIZE_TEXT = re.compile(r"[^A-Z0-9]+")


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

    vehicle_class = _VEHICLE_CLASSES.get(
        (vehicle_make.casefold(), vehicle_model.casefold())
    )
    line_items = extraction.get("line_items", [])
    scopes: list[dict[str, object]] = []
    adjustments: dict[str, Decimal] = {
        "tax": Decimal("0"),
        "discount": Decimal("0"),
    }

    for index, item in enumerate(line_items, start=1):
        category = item.get("category", "other")
        amount = Decimal(str(item.get("line_total", 0) or 0))
        adjustment_category = (
            category
            if category in adjustments
            else _adjustment_for_description(item.get("description", ""))
        )
        if adjustment_category is not None:
            adjustments[adjustment_category] += (
                abs(amount) if adjustment_category == "discount" else amount
            )
            continue

        if category == "part":
            part_key = canonical_part_key(item.get("normalized_part_key") or "")
            scopes.append(
                {
                    "line_number": index,
                    "description": item.get("description", ""),
                    "scope": f"part:{part_key or 'unmapped'}:{index}",
                    "scope_type": "part",
                    "scope_key": part_key or None,
                    "category": "parts",
                    "quantity": Decimal(str(item.get("quantity") or 1)),
                }
            )
            continue

        operation_key = _operation_for_description(item.get("description", ""))
        scopes.append(
            {
                "line_number": index,
                "description": item.get("description", ""),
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

    for scope in scopes:
        matching = _matching_references(
            catalog.references,
            scope_type=str(scope["scope_type"]),
            scope_key=scope["scope_key"],
            vehicle_class=vehicle_class,
            vehicle_make=vehicle_make,
            vehicle_model=vehicle_model,
            vehicle_year=vehicle_year,
        )
        public_references = [
            reference for reference in matching if reference.reference_origin == "public_source"
        ]
        if public_references:
            matching = public_references
        quantity = scope["quantity"]
        if not matching or not _quantity_supported(quantity):
            uncovered.append(str(scope["scope"]))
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
            if quantity is not None and matching[0].unit in {"each", "per_hour", "per_vehicle"}
            else Decimal("1")
        )
        minimum = min(reference.minimum_amount for reference in matching) * multiplier
        maximum = max(reference.maximum_amount for reference in matching) * multiplier
        category = str(scope["category"])
        previous = breakdown.get(category, (Decimal("0"), Decimal("0")))
        breakdown[category] = (previous[0] + minimum, previous[1] + maximum)
        total_minimum += minimum
        total_maximum += maximum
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
        return [
            reference
            for reference in references
            if reference.scope_type == "part"
            and reference.scope_key == scope_key
            and reference.make is not None
            and reference.model is not None
            and reference.model_year == vehicle_year
            and reference.make.casefold() == vehicle_make.casefold()
            and reference.model.casefold() == vehicle_model.casefold()
        ]
    if vehicle_class is None:
        return []
    return [
        reference
        for reference in references
        if reference.scope_type == "operation"
        and reference.scope_key == scope_key
        and reference.vehicle_class == vehicle_class
    ]


def _quantity_supported(
    quantity: Decimal | None,
) -> bool:
    if quantity is not None and quantity <= 0:
        return False
    return True


def _operation_for_description(description: str) -> str | None:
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
    used_educational_references: bool,
) -> str:
    tax_disclaimer = (
        " Extracted tax and discount amounts are carried through from the garage estimate; "
        "they are not independently validated by this catalog."
    )
    educational_disclaimer = (
        " Benchmark ranges for unquoted operations/parts are advisory catalog references."
        if used_educational_references
        else ""
    )
    if not scopes:
        return (
            f"Repair knowledge base {catalog.version} found no repair or operation lines "
            "to price." + tax_disclaimer
        )
    covered = len(scopes) - len(uncovered)
    if uncovered:
        return (
            f"Repair knowledge base {catalog.version} has references for "
            f"{covered} of {len(scopes)} garage repair scopes. Uncovered scopes remain "
            "unpriced and require claims-officer review."
            + tax_disclaimer
            + educational_disclaimer
        )
    return (
        f"All {len(scopes)} garage repair scopes matched references in repair knowledge "
        f"base {catalog.version}. Price basis remains visible per source."
        + tax_disclaimer
        + educational_disclaimer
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

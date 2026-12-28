from datetime import date
from decimal import Decimal
from typing import Any

from app.db.repair_price_seed import REPAIR_PRICE_REFERENCES

_CATALOG_VERSION = "repair-kb-2026-12-v3"
_OBSERVED_AT = date(2026, 11, 26)

VEHICLE_CATALOG_ENTRIES: tuple[dict[str, Any], ...] = (
    {
        "make": "Tata",
        "model": "Nexon",
        "year_from": 2020,
        "year_to": 2023,
        "vehicle_class": "compact_suv",
        "segment": "mass",
        "active": True,
    },
    {
        "make": "Maruti Suzuki",
        "model": "Baleno",
        "year_from": 2019,
        "year_to": 2023,
        "vehicle_class": "hatchback",
        "segment": "mass",
        "active": True,
    },
    {
        "make": "Hyundai",
        "model": "i20",
        "year_from": 2020,
        "year_to": 2023,
        "vehicle_class": "hatchback",
        "segment": "mass",
        "active": True,
    },
)

REPAIR_TAXONOMY_ENTRIES: tuple[dict[str, Any], ...] = (
    {
        "scope_type": "part",
        "scope_key": "BUMPER",
        "display_name": "Front / Rear Bumper Cover",
        "material_type": "plastic_nylon_rubber",
        "default_depreciation_pct": Decimal("50.00"),
        "is_consumable": False,
        "synonyms_json": ["FRONT BUMPER", "REAR BUMPER", "BUMPER COVER", "BUMPER ASSY"],
    },
    {
        "scope_type": "part",
        "scope_key": "HEADLIGHT",
        "display_name": "Headlamp / Headlight Assembly",
        "material_type": "electrical",
        "default_depreciation_pct": Decimal("50.00"),
        "is_consumable": False,
        "synonyms_json": ["HEADLAMP", "HEAD LIGHT", "HEADLAMP ASSY", "PROJECTOR HEADLAMP"],
    },
    {
        "scope_type": "part",
        "scope_key": "TAILLIGHT",
        "display_name": "Taillight / Tail Lamp Assembly",
        "material_type": "electrical",
        "default_depreciation_pct": Decimal("50.00"),
        "is_consumable": False,
        "synonyms_json": ["TAIL LIGHT", "TAIL LAMP", "REAR LIGHT", "COMBINATION LAMP"],
    },
    {
        "scope_type": "part",
        "scope_key": "FENDER",
        "display_name": "Front Fender / Wing Panel",
        "material_type": "metal",
        "default_depreciation_pct": Decimal("0.00"),
        "is_consumable": False,
        "synonyms_json": ["FRONT FENDER", "FENDER PANEL", "WHEEL ARCH", "WING"],
    },
    {
        "scope_type": "part",
        "scope_key": "HOOD",
        "display_name": "Engine Hood / Bonnet Panel",
        "material_type": "metal",
        "default_depreciation_pct": Decimal("0.00"),
        "is_consumable": False,
        "synonyms_json": ["BONNET", "BONNET HOOD", "HOOD PANEL", "ENGINE HOOD"],
    },
    {
        "scope_type": "part",
        "scope_key": "DOOR",
        "display_name": "Front / Rear Door Shell",
        "material_type": "metal",
        "default_depreciation_pct": Decimal("0.00"),
        "is_consumable": False,
        "synonyms_json": ["FRONT DOOR", "REAR DOOR", "DOOR SHELL", "DOOR ASSY"],
    },
    {
        "scope_type": "part",
        "scope_key": "SIDE_MIRROR",
        "display_name": "ORVM / Side Mirror Assembly",
        "material_type": "plastic_nylon_rubber",
        "default_depreciation_pct": Decimal("50.00"),
        "is_consumable": False,
        "synonyms_json": ["ORVM", "SIDE VIEW MIRROR", "WING MIRROR", "DOOR MIRROR"],
    },
    {
        "scope_type": "part",
        "scope_key": "WINDSHIELD",
        "display_name": "Front / Rear Windshield Glass",
        "material_type": "glass",
        "default_depreciation_pct": Decimal("0.00"),
        "is_consumable": False,
        "synonyms_json": [
            "WINDSCREEN",
            "FRONT WINDSHIELD GLASS",
            "REAR WINDSHIELD GLASS",
            "WS GLASS",
        ],
    },
    {
        "scope_type": "part",
        "scope_key": "GRILLE",
        "display_name": "Front Radiator Grille",
        "material_type": "plastic_nylon_rubber",
        "default_depreciation_pct": Decimal("50.00"),
        "is_consumable": False,
        "synonyms_json": ["FRONT GRILLE", "RADIATOR GRILLE", "LOWER GRILLE"],
    },
    {
        "scope_type": "part",
        "scope_key": "QUARTER_PANEL",
        "display_name": "Rear Quarter Panel",
        "material_type": "metal",
        "default_depreciation_pct": Decimal("0.00"),
        "is_consumable": False,
        "synonyms_json": ["REAR QUARTER PANEL", "QTR PANEL", "SIDE BODY PANEL"],
    },
    {
        "scope_type": "part",
        "scope_key": "TRUNK",
        "display_name": "Tailgate / Trunk / Dicky Lid",
        "material_type": "metal",
        "default_depreciation_pct": Decimal("0.00"),
        "is_consumable": False,
        "synonyms_json": ["TAILGATE", "DICKY", "DICKY LID", "BOOT LID", "TRUNK LID"],
    },
    {
        "scope_type": "part",
        "scope_key": "WHEEL",
        "display_name": "Alloy / Steel Wheel Rim",
        "material_type": "metal",
        "default_depreciation_pct": Decimal("0.00"),
        "is_consumable": False,
        "synonyms_json": ["ALLOY WHEEL", "WHEEL RIM", "STEEL WHEEL"],
    },
    {
        "scope_type": "part",
        "scope_key": "TIRE",
        "display_name": "Tubeless Tire / Tyre",
        "material_type": "plastic_nylon_rubber",
        "default_depreciation_pct": Decimal("50.00"),
        "is_consumable": False,
        "synonyms_json": ["TYRE", "TUBELESS TYRE", "RADIAL TIRE"],
    },
    {
        "scope_type": "part",
        "scope_key": "FOG_LAMP",
        "display_name": "Fog Lamp Assembly",
        "material_type": "electrical",
        "default_depreciation_pct": Decimal("50.00"),
        "is_consumable": False,
        "synonyms_json": ["FOG LIGHT", "FOG LAMP ASSEMBLY", "DRL FOG LAMP"],
    },
    {
        "scope_type": "part",
        "scope_key": "REFLECTOR",
        "display_name": "Bumper Reflector",
        "material_type": "plastic_nylon_rubber",
        "default_depreciation_pct": Decimal("50.00"),
        "is_consumable": False,
        "synonyms_json": ["REAR REFLECTOR", "REFLECTOR SET", "BUMPER REFLECTOR"],
    },
    {
        "scope_type": "part",
        "scope_key": "GARNISH",
        "display_name": "Chrome / Bumper Garnish Molding",
        "material_type": "plastic_nylon_rubber",
        "default_depreciation_pct": Decimal("50.00"),
        "is_consumable": False,
        "synonyms_json": ["LOWER GARNISH", "BUMPER GARNISH", "TAILGATE GARNISH"],
    },
    {
        "scope_type": "part",
        "scope_key": "CLIP",
        "display_name": "Mounting Clips & Retainers",
        "material_type": "plastic_nylon_rubber",
        "default_depreciation_pct": Decimal("50.00"),
        "is_consumable": False,
        "synonyms_json": ["BUMPER CLIP", "RETAINER CLIP", "CLIPS KIT"],
    },
    {
        "scope_type": "part",
        "scope_key": "BRACKET",
        "display_name": "Mounting Bracket / Stay",
        "material_type": "plastic_nylon_rubber",
        "default_depreciation_pct": Decimal("50.00"),
        "is_consumable": False,
        "synonyms_json": ["BUMPER BRACKET", "HEADLAMP BRACKET", "MOUNTING BRACKET"],
    },
    {
        "scope_type": "part",
        "scope_key": "SKID_PLATE",
        "display_name": "Lower Skid Plate / Diffuser",
        "material_type": "plastic_nylon_rubber",
        "default_depreciation_pct": Decimal("50.00"),
        "is_consumable": False,
        "synonyms_json": ["FRONT SKID PLATE", "REAR SKID PLATE", "BUMPER DIFFUSER"],
    },
    {
        "scope_type": "part",
        "scope_key": "RADIATOR",
        "display_name": "Engine Cooling Radiator Assembly",
        "material_type": "metal",
        "default_depreciation_pct": Decimal("0.00"),
        "is_consumable": False,
        "synonyms_json": ["RADIATOR ASSY", "COOLING RADIATOR", "RADIATOR CORE"],
    },
    {
        "scope_type": "part",
        "scope_key": "AC_CONDENSER",
        "display_name": "A/C Condenser Assembly",
        "material_type": "metal",
        "default_depreciation_pct": Decimal("0.00"),
        "is_consumable": False,
        "synonyms_json": ["CONDENSER", "AC CONDENSER COIL", "AIR CONDITIONING CONDENSER"],
    },
    {
        "scope_type": "part",
        "scope_key": "COOLING_FAN",
        "display_name": "Radiator Cooling Fan & Shroud",
        "material_type": "electrical",
        "default_depreciation_pct": Decimal("50.00"),
        "is_consumable": False,
        "synonyms_json": ["RADIATOR FAN", "FAN SHROUD", "COOLING FAN ASSY"],
    },
    {
        "scope_type": "part",
        "scope_key": "INTERCOOLER",
        "display_name": "Turbo Intercooler Assembly",
        "material_type": "metal",
        "default_depreciation_pct": Decimal("0.00"),
        "is_consumable": False,
        "synonyms_json": ["CHARGE AIR COOLER", "INTERCOOLER ASSY"],
    },
    {
        "scope_type": "part",
        "scope_key": "AIRBAG",
        "display_name": "SRS Airbag Module",
        "material_type": "electrical",
        "default_depreciation_pct": Decimal("50.00"),
        "is_consumable": False,
        "synonyms_json": ["SRS AIRBAG", "DRIVER AIRBAG", "PASSENGER AIRBAG", "AIRBAG KIT"],
    },
    {
        "scope_type": "part",
        "scope_key": "SUSPENSION_ARM",
        "display_name": "Lower Suspension Arm / Strut",
        "material_type": "metal",
        "default_depreciation_pct": Decimal("0.00"),
        "is_consumable": False,
        "synonyms_json": ["LOWER ARM", "CONTROL ARM", "SHOCK ABSORBER", "STRUT ASSY"],
    },
    {
        "scope_type": "part",
        "scope_key": "WIPER",
        "display_name": "Windshield Wiper Arm & Blade",
        "material_type": "plastic_nylon_rubber",
        "default_depreciation_pct": Decimal("50.00"),
        "is_consumable": False,
        "synonyms_json": ["WIPER BLADE", "WIPER ARM", "WINDSHIELD WIPER"],
    },
    {
        "scope_type": "consumable",
        "scope_key": "CONSUMABLES",
        "display_name": "Fluids, Coolant, Gas & Fasteners",
        "material_type": "consumable",
        "default_depreciation_pct": Decimal("100.00"),
        "is_consumable": True,
        "synonyms_json": [
            "COOLANT",
            "ENGINE OIL",
            "AC GAS",
            "REFRIGERANT",
            "NUTS AND BOLTS",
            "FASTENERS",
            "SEALANT",
            "ADHESIVE",
            "CONSUMABLE",
            "CONSUMABLES",
        ],
    },
    {
        "scope_type": "operation",
        "scope_key": "PANEL_ALIGNMENT",
        "display_name": "Panel Alignment & Fitment",
        "material_type": "labor",
        "default_depreciation_pct": Decimal("0.00"),
        "is_consumable": False,
        "synonyms_json": ["PANEL ALIGNMENT", "REAR PANEL ALIGNMENT", "CHASSIS ALIGNMENT"],
    },
    {
        "scope_type": "operation",
        "scope_key": "ALIGNMENT",
        "display_name": "Wheel Alignment & Balancing",
        "material_type": "labor",
        "default_depreciation_pct": Decimal("0.00"),
        "is_consumable": False,
        "synonyms_json": ["ALIGNMENT", "WHEEL ALIGNMENT", "ALIGNMENT CHECK", "BALANCING"],
    },
    {
        "scope_type": "operation",
        "scope_key": "DENTING",
        "display_name": "Denting & Panel Beating",
        "material_type": "labor",
        "default_depreciation_pct": Decimal("0.00"),
        "is_consumable": False,
        "synonyms_json": ["DENTING", "DENT REPAIR", "PANEL BEATING", "TINKERING"],
    },
    {
        "scope_type": "operation",
        "scope_key": "INSPECTION",
        "display_name": "Diagnostic & Mechanical Inspection",
        "material_type": "labor",
        "default_depreciation_pct": Decimal("0.00"),
        "is_consumable": False,
        "synonyms_json": ["INSPECTION", "MECHANICAL CHECK", "DIAGNOSTIC CHECK", "SCANNING"],
    },
    {
        "scope_type": "operation",
        "scope_key": "LABOR",
        "display_name": "R&R Mechanical & Body Labor",
        "material_type": "labor",
        "default_depreciation_pct": Decimal("0.00"),
        "is_consumable": False,
        "synonyms_json": ["LABOUR", "LABOR", "WORKMANSHIP", "R R CHARGES", "FITTING"],
    },
    {
        "scope_type": "operation",
        "scope_key": "PAINTING",
        "display_name": "Panel Painting & Refinishing",
        "material_type": "paint",
        "default_depreciation_pct": Decimal("0.00"),
        "is_consumable": False,
        "synonyms_json": ["PAINTING", "PAINT", "PAINT LABOUR", "PAINT LABOR", "REFINISH"],
    },
    {
        "scope_type": "operation",
        "scope_key": "CALIBRATION",
        "display_name": "Sensor & Headlamp Calibration",
        "material_type": "labor",
        "default_depreciation_pct": Decimal("0.00"),
        "is_consumable": False,
        "synonyms_json": ["CALIBRATION", "SENSOR CALIBRATION", "HEADLIGHT AIMING"],
    },
    {
        "scope_type": "operation",
        "scope_key": "GLASS_FITTING",
        "display_name": "Windshield Glass Bonding & Fitting",
        "material_type": "labor",
        "default_depreciation_pct": Decimal("0.00"),
        "is_consumable": False,
        "synonyms_json": ["GLASS FITTING", "WINDSHIELD FITTING", "GLASS BONDING"],
    },
)

_EXTENDED_PART_PRICES: dict[tuple[str, str], dict[str, tuple[str, str, Decimal]]] = {
    ("Tata", "Nexon"): {
        "RADIATOR": ("5500", "9500", Decimal("28.00")),
        "AC_CONDENSER": ("4800", "8500", Decimal("28.00")),
        "COOLING_FAN": ("4200", "7500", Decimal("28.00")),
        "INTERCOOLER": ("6500", "11000", Decimal("28.00")),
        "AIRBAG": ("12000", "22000", Decimal("28.00")),
        "SUSPENSION_ARM": ("3200", "6800", Decimal("28.00")),
        "WIPER": ("650", "1400", Decimal("18.00")),
    },
    ("Maruti Suzuki", "Baleno"): {
        "RADIATOR": ("4200", "7800", Decimal("28.00")),
        "AC_CONDENSER": ("3800", "7200", Decimal("28.00")),
        "COOLING_FAN": ("3200", "6000", Decimal("28.00")),
        "INTERCOOLER": ("5000", "8500", Decimal("28.00")),
        "AIRBAG": ("10500", "19500", Decimal("28.00")),
        "SUSPENSION_ARM": ("2600", "5500", Decimal("28.00")),
        "WIPER": ("550", "1200", Decimal("18.00")),
    },
    ("Hyundai", "i20"): {
        "RADIATOR": ("4600", "8400", Decimal("28.00")),
        "AC_CONDENSER": ("4100", "7600", Decimal("28.00")),
        "COOLING_FAN": ("3500", "6500", Decimal("28.00")),
        "INTERCOOLER": ("5500", "9500", Decimal("28.00")),
        "AIRBAG": ("11000", "20500", Decimal("28.00")),
        "SUSPENSION_ARM": ("2900", "6000", Decimal("28.00")),
        "WIPER": ("600", "1300", Decimal("18.00")),
    },
}

_EXTENDED_CLASS_OPERATIONS: dict[str, dict[str, tuple[str, str, str]]] = {
    "compact_suv": {
        "CALIBRATION": ("1200", "2500", "per_job"),
        "GLASS_FITTING": ("1400", "2800", "per_job"),
        "CONSUMABLES": ("900", "2800", "per_vehicle"),
    },
    "hatchback": {
        "CALIBRATION": ("1000", "2200", "per_job"),
        "GLASS_FITTING": ("1200", "2400", "per_job"),
        "CONSUMABLES": ("750", "2200", "per_vehicle"),
    },
}


def build_catalog_price_seed_rows() -> tuple[dict[str, Any], ...]:
    rows: list[dict[str, Any]] = []
    for ref in REPAIR_PRICE_REFERENCES:
        scope_type = str(ref["scope_type"])
        scope_key = str(ref["scope_key"])
        if scope_type == "part":
            gst = Decimal("18.00") if scope_key in {"WINDSHIELD", "WIPER"} else Decimal("28.00")
            rows.append(
                {
                    "entry_key": str(ref["reference_key"]).replace(
                        ref["fixture_version"], _CATALOG_VERSION
                    ),
                    "scope_key": scope_key,
                    "vehicle_key": (str(ref["make"]), str(ref["model"])),
                    "vehicle_class": None,
                    "variant_scope": "all",
                    "price_basis": str(ref["price_basis"]),
                    "minimum_amount": ref["minimum_amount"],
                    "maximum_amount": ref["maximum_amount"],
                    "currency": "INR",
                    "region": "IN",
                    "unit": str(ref["unit"]),
                    "gst_rate_pct": gst,
                    "source_title": str(ref["source_title"]),
                    "source_url": ref["source_url"],
                    "source_observed_at": ref["source_observed_at"],
                    "reference_origin": str(ref["reference_origin"]),
                    "catalog_version": _CATALOG_VERSION,
                    "active": True,
                }
            )
        else:
            unit = "per_panel" if scope_key in {"PAINTING", "DENTING"} else str(ref["unit"])
            rows.append(
                {
                    "entry_key": str(ref["reference_key"]).replace(
                        ref["fixture_version"], _CATALOG_VERSION
                    ),
                    "scope_key": scope_key,
                    "vehicle_key": None,
                    "vehicle_class": str(ref["vehicle_class"]),
                    "variant_scope": "all",
                    "price_basis": str(ref["price_basis"]),
                    "minimum_amount": ref["minimum_amount"],
                    "maximum_amount": ref["maximum_amount"],
                    "currency": "INR",
                    "region": "IN",
                    "unit": unit,
                    "gst_rate_pct": Decimal("18.00"),
                    "source_title": str(ref["source_title"]),
                    "source_url": ref["source_url"],
                    "source_observed_at": ref["source_observed_at"],
                    "reference_origin": str(ref["reference_origin"]),
                    "catalog_version": _CATALOG_VERSION,
                    "active": True,
                }
            )

    for (make, model), part_map in _EXTENDED_PART_PRICES.items():
        for part_key, (min_amt, max_amt, gst) in part_map.items():
            entry_key = (
                f"part:{make}:{model}:{part_key}:illustrative:in:{_CATALOG_VERSION}"
            ).replace(" ", "_").lower()
            rows.append(
                {
                    "entry_key": entry_key,
                    "scope_key": part_key,
                    "vehicle_key": (make, model),
                    "vehicle_class": None,
                    "variant_scope": "all",
                    "price_basis": "illustrative",
                    "minimum_amount": Decimal(min_amt),
                    "maximum_amount": Decimal(max_amt),
                    "currency": "INR",
                    "region": "IN",
                    "unit": "each",
                    "gst_rate_pct": gst,
                    "source_title": "Catalog extended mechanical/crash benchmark",
                    "source_url": None,
                    "source_observed_at": None,
                    "reference_origin": "educational_fixture",
                    "catalog_version": _CATALOG_VERSION,
                    "active": True,
                }
            )

    for vehicle_class, op_map in _EXTENDED_CLASS_OPERATIONS.items():
        for scope_key, (min_amt, max_amt, unit) in op_map.items():
            entry_key = (
                f"class:{vehicle_class}:{scope_key}:illustrative:in:{_CATALOG_VERSION}"
            ).lower()
            rows.append(
                {
                    "entry_key": entry_key,
                    "scope_key": scope_key,
                    "vehicle_key": None,
                    "vehicle_class": vehicle_class,
                    "variant_scope": "all",
                    "price_basis": "illustrative",
                    "minimum_amount": Decimal(min_amt),
                    "maximum_amount": Decimal(max_amt),
                    "currency": "INR",
                    "region": "IN",
                    "unit": unit,
                    "gst_rate_pct": Decimal("18.00"),
                    "source_title": "Catalog class-level operation/consumable benchmark",
                    "source_url": None,
                    "source_observed_at": None,
                    "reference_origin": "educational_fixture",
                    "catalog_version": _CATALOG_VERSION,
                    "active": True,
                }
            )

    return tuple(rows)


CATALOG_PRICE_ENTRIES = build_catalog_price_seed_rows()
__all__ = [
    "CATALOG_PRICE_ENTRIES",
    "REPAIR_TAXONOMY_ENTRIES",
    "VEHICLE_CATALOG_ENTRIES",
    "_OBSERVED_AT",
]

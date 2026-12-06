from datetime import date
from decimal import Decimal
from typing import Any

_OBSERVED_AT = date(2026, 11, 26)
_VERSION = "repair-kb-2026-11-v2"
RETIRED_REPAIR_PRICE_VERSIONS = ("repair-kb-2026-11-v1",)

_SOURCES = {
    ("Tata", "Nexon"): (
        "CarDekho Tata Nexon 2020-2023 Genuine Spare Parts Price List (last-recorded prices)",
        "https://www.cardekho.com/tata/nexon-2020-2023/spare-parts-price",
    ),
    ("Maruti Suzuki", "Baleno"): (
        "CarDekho Maruti Suzuki Baleno 2015-2022 Genuine Spare Parts Price List "
        "(last-recorded prices)",
        "https://www.cardekho.com/maruti-baleno-2015-2022/spare-parts-price.htm",
    ),
    ("Hyundai", "i20"): (
        "CarDekho Hyundai i20 2020-2023 Genuine Spare Parts Price List (last-recorded prices)",
        "https://www.cardekho.com/hyundai-i20-2020-2023/spare-parts-price.htm",
    ),
}


def _part(
    make: str,
    model: str,
    year: int,
    part_key: str,
    minimum: str,
    maximum: str | None = None,
) -> dict[str, Any]:
    title, url = _SOURCES[(make, model)]
    minimum_amount = Decimal(minimum)
    maximum_amount = Decimal(maximum or minimum)
    reference_key = (
        f"part:{make}:{model}:{year}:{part_key}:oem:IN:{_VERSION}"
    ).replace(" ", "_").lower()
    return {
        "reference_key": reference_key,
        "scope_type": "part",
        "scope_key": part_key,
        "make": make,
        "model": model,
        "model_year": year,
        "vehicle_class": None,
        "price_basis": "oem",
        "minimum_amount": minimum_amount,
        "maximum_amount": maximum_amount,
        "currency": "INR",
        "region": "IN",
        "unit": "each",
        "source_title": title,
        "source_url": url,
        "source_observed_at": _OBSERVED_AT,
        "reference_origin": "public_source",
        "fixture_version": _VERSION,
        "active": True,
    }


# Single prices remain point references; ranges only combine source-listed variants.
_SOURCE_BACKED_PART_REFERENCES = (
    _part("Tata", "Nexon", 2022, "HOOD", "23000"),
    _part("Tata", "Nexon", 2022, "FENDER", "4278"),
    _part("Tata", "Nexon", 2022, "HEADLIGHT", "6871"),
    _part("Tata", "Nexon", 2022, "TAILLIGHT", "2951"),
    _part("Tata", "Nexon", 2022, "FOG_LAMP", "2750", "6347"),
    _part("Tata", "Nexon", 2022, "SIDE_MIRROR", "5888"),
    _part("Maruti Suzuki", "Baleno", 2021, "BUMPER", "1990", "4480"),
    _part("Maruti Suzuki", "Baleno", 2021, "HOOD", "4096"),
    _part("Maruti Suzuki", "Baleno", 2021, "WINDSHIELD", "3982", "4480"),
    _part("Maruti Suzuki", "Baleno", 2021, "FENDER", "1472"),
    _part("Maruti Suzuki", "Baleno", 2021, "HEADLIGHT", "3982", "21844"),
    _part("Maruti Suzuki", "Baleno", 2021, "TAILLIGHT", "2844"),
    _part("Maruti Suzuki", "Baleno", 2021, "DOOR", "6291", "8714"),
    _part("Maruti Suzuki", "Baleno", 2021, "TRUNK", "6400"),
    _part("Maruti Suzuki", "Baleno", 2021, "FOG_LAMP", "4690"),
    _part("Maruti Suzuki", "Baleno", 2021, "SIDE_MIRROR", "1120"),
    _part("Hyundai", "i20", 2020, "BUMPER", "1625", "2412"),
    _part("Hyundai", "i20", 2020, "HOOD", "3929"),
    _part("Hyundai", "i20", 2020, "WINDSHIELD", "2649", "3584"),
    _part("Hyundai", "i20", 2020, "FENDER", "1459"),
    _part("Hyundai", "i20", 2020, "HEADLIGHT", "4748"),
    _part("Hyundai", "i20", 2020, "TAILLIGHT", "1920"),
    _part("Hyundai", "i20", 2020, "DOOR", "6334", "7770"),
    _part("Hyundai", "i20", 2020, "TRUNK", "3776"),
    _part("Hyundai", "i20", 2020, "FOG_LAMP", "2512"),
    _part("Hyundai", "i20", 2020, "SIDE_MIRROR", "3401"),
)

_EDUCATIONAL_PART_PRICES: dict[
    tuple[str, str, int], dict[str, tuple[str, str]]
] = {
    ("Tata", "Nexon", 2022): {
        "BUMPER": ("9000", "16000"),
        "DOOR": ("8000", "18000"),
        "WINDSHIELD": ("5000", "9000"),
        "GRILLE": ("2500", "5500"),
        "QUARTER_PANEL": ("9000", "18000"),
        "TRUNK": ("10000", "22000"),
        "WHEEL": ("4000", "8000"),
        "TIRE": ("4500", "9000"),
        "REFLECTOR": ("800", "2000"),
        "GARNISH": ("1000", "3000"),
        "CLIP": ("100", "400"),
        "BRACKET": ("500", "1800"),
        "SKID_PLATE": ("2500", "6000"),
    },
    ("Maruti Suzuki", "Baleno", 2021): {
        "GRILLE": ("1500", "3500"),
        "QUARTER_PANEL": ("7000", "14000"),
        "WHEEL": ("3000", "7000"),
        "TIRE": ("3500", "7000"),
        "REFLECTOR": ("500", "1500"),
        "GARNISH": ("800", "2200"),
        "CLIP": ("75", "300"),
        "BRACKET": ("400", "1200"),
        "SKID_PLATE": ("1800", "4500"),
    },
    ("Hyundai", "i20", 2020): {
        "GRILLE": ("1800", "4000"),
        "QUARTER_PANEL": ("6500", "14000"),
        "WHEEL": ("3500", "7500"),
        "TIRE": ("4000", "8000"),
        "REFLECTOR": ("500", "1400"),
        "GARNISH": ("800", "2200"),
        "CLIP": ("75", "300"),
        "BRACKET": ("400", "1200"),
        "SKID_PLATE": ("1800", "4500"),
    },
}

_SOURCE_BACKED_PART_KEYS = {
    (
        str(reference["make"]),
        str(reference["model"]),
        int(reference["model_year"]),
        str(reference["scope_key"]),
    )
    for reference in _SOURCE_BACKED_PART_REFERENCES
}
_EDUCATIONAL_SOURCE_TITLE = (
    "Illustrative educational estimate; not a verified market quote"
)


def _educational_part_references() -> tuple[dict[str, Any], ...]:
    return tuple(
        {
            "reference_key": (
                f"part:{make}:{model}:{year}:{part_key}:illustrative:IN:{_VERSION}"
            )
            .replace(" ", "_")
            .lower(),
            "scope_type": "part",
            "scope_key": part_key,
            "make": make,
            "model": model,
            "model_year": year,
            "vehicle_class": None,
            "price_basis": "illustrative",
            "minimum_amount": Decimal(minimum),
            "maximum_amount": Decimal(maximum),
            "currency": "INR",
            "region": "IN",
            "unit": "each",
            "source_title": _EDUCATIONAL_SOURCE_TITLE,
            "source_url": None,
            "source_observed_at": None,
            "reference_origin": "educational_fixture",
            "fixture_version": _VERSION,
            "active": True,
        }
        for (make, model, year), part_prices in _EDUCATIONAL_PART_PRICES.items()
        for part_key, (minimum, maximum) in part_prices.items()
        if (make, model, year, part_key) not in _SOURCE_BACKED_PART_KEYS
    )


_EDUCATIONAL_OPERATION_PRICES = {
    "compact_suv": {
        "PANEL_ALIGNMENT": ("1800", "4000"),
        "ALIGNMENT": ("800", "1600"),
        "DENTING": ("1500", "4000"),
        "INSPECTION": ("500", "1200"),
        "LABOR": ("800", "2200"),
        "PAINTING": ("2500", "5500"),
    },
    "hatchback": {
        "PANEL_ALIGNMENT": ("1500", "3500"),
        "ALIGNMENT": ("700", "1400"),
        "DENTING": ("1200", "3200"),
        "INSPECTION": ("400", "1000"),
        "LABOR": ("600", "1800"),
        "PAINTING": ("2200", "4800"),
    },
}


def _educational_operation_references() -> tuple[dict[str, Any], ...]:
    return tuple(
        {
            "reference_key": (
                f"operation:{vehicle_class}:{operation}:illustrative:IN:{_VERSION}"
            ).lower(),
            "scope_type": "operation",
            "scope_key": operation,
            "make": None,
            "model": None,
            "model_year": None,
            "vehicle_class": vehicle_class,
            "price_basis": "illustrative",
            "minimum_amount": Decimal(minimum),
            "maximum_amount": Decimal(maximum),
            "currency": "INR",
            "region": "IN",
            "unit": "per_job",
            "source_title": _EDUCATIONAL_SOURCE_TITLE,
            "source_url": None,
            "source_observed_at": None,
            "reference_origin": "educational_fixture",
            "fixture_version": _VERSION,
            "active": True,
        }
        for vehicle_class, operations in _EDUCATIONAL_OPERATION_PRICES.items()
        for operation, (minimum, maximum) in operations.items()
    )


REPAIR_PRICE_REFERENCES = (
    _SOURCE_BACKED_PART_REFERENCES
    + _educational_part_references()
    + _educational_operation_references()
)

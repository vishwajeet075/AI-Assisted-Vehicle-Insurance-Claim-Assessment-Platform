import re

SUPPORTED_PART_KEYS = frozenset(
    {
        "BUMPER",
        "HEADLIGHT",
        "TAILLIGHT",
        "FENDER",
        "HOOD",
        "DOOR",
        "SIDE_MIRROR",
        "WINDSHIELD",
        "GRILLE",
        "QUARTER_PANEL",
        "TRUNK",
        "WHEEL",
        "TIRE",
        "FOG_LAMP",
        "REFLECTOR",
        "GARNISH",
        "CLIP",
        "BRACKET",
        "SKID_PLATE",
    }
)

PART_SYNONYMS = {
    "BONNET": "HOOD",
    "BONNET_HOOD": "HOOD",
    "BUMPER_COVER": "BUMPER",
    "FRONT_BUMPER": "BUMPER",
    "HEADLAMP": "HEADLIGHT",
    "FOG_LIGHT": "FOG_LAMP",
    "FOG_LAMP_ASSEMBLY": "FOG_LAMP",
    "FRONT_DOOR": "DOOR",
    "HEAD_LIGHT": "HEADLIGHT",
    "BUMPER_BRACKET": "BRACKET",
    "BUMPER_CLIP": "CLIP",
    "REAR_REFLECTOR": "REFLECTOR",
    "REFLECTOR_SET": "REFLECTOR",
    "LOWER_GARNISH": "GARNISH",
    "BUMPER_GARNISH": "GARNISH",
    "SKID_PLATE": "SKID_PLATE",
    "MIRROR": "SIDE_MIRROR",
    "REAR_BUMPER": "BUMPER",
    "REAR_DOOR": "DOOR",
    "REAR_WINDSHIELD_GLASS": "WINDSHIELD",
    "REAR_LIGHT": "TAILLIGHT",
    "SIDE_MIRROR": "SIDE_MIRROR",
    "SIDE_VIEW_MIRROR": "SIDE_MIRROR",
    "TAIL_LIGHT": "TAILLIGHT",
    "FRONT_WINDSHIELD_GLASS": "WINDSHIELD",
    "DICKY": "TRUNK",
    "WHEEL_ARCH": "FENDER",
    "WING": "FENDER",
    "WING_MIRROR": "SIDE_MIRROR",
    "WINDSCREEN": "WINDSHIELD",
    "ORVM": "SIDE_MIRROR",
    "TAILGATE": "TRUNK",
    "BOOT_LID": "TRUNK",
    "DICKY_LID": "TRUNK",
    "RADIATOR_ASSEMBLY": "RADIATOR",
    "RADIATOR_ASSY": "RADIATOR",
    "COOLING_RADIATOR": "RADIATOR",
    "CONDENSER": "AC_CONDENSER",
    "AC_CONDENSER_COIL": "AC_CONDENSER",
    "RADIATOR_FAN": "COOLING_FAN",
    "FAN_SHROUD": "COOLING_FAN",
    "CHARGE_AIR_COOLER": "INTERCOOLER",
    "SRS_AIRBAG": "AIRBAG",
    "LOWER_ARM": "SUSPENSION_ARM",
    "CONTROL_ARM": "SUSPENSION_ARM",
    "STRUT_ASSEMBLY": "SUSPENSION_ARM",
    "SHOCK_ABSORBER": "SUSPENSION_ARM",
    "WIPER_BLADE": "WIPER",
    "WIPER_ARM": "WIPER",
    "COOLANT": "CONSUMABLES",
    "ENGINE_OIL": "CONSUMABLES",
    "NUTS_AND_BOLTS": "CONSUMABLES",
    "FASTENERS": "CONSUMABLES",
}


def canonical_part_key(value: str) -> str:
    key = re.sub(r"[^A-Z0-9]+", "_", value.strip().upper()).strip("_")
    return PART_SYNONYMS.get(key, key)


def normalize_detected_part(value: str, supported_parts: set[str]) -> str | None:
    part = canonical_part_key(value)
    return part if part in supported_parts else None


def supported_part_keys(catalog_parts: set[str] | None = None) -> set[str]:
    return set(SUPPORTED_PART_KEYS) | {
        canonical_part_key(part) for part in (catalog_parts or set())
    }


def part_search_terms(value: str) -> set[str]:
    canonical = canonical_part_key(value)
    terms = {canonical.replace("_", " ").casefold()}
    terms.update(
        alias.replace("_", " ").casefold()
        for alias, target in PART_SYNONYMS.items()
        if canonical_part_key(target) == canonical
    )
    return terms


def mentioned_part_keys(
    description: str,
    supported_parts: set[str] | None = None,
) -> list[str]:
    """Return canonical supported part keys explicitly named in a repair line."""
    normalized = re.sub(r"[^a-z0-9]+", " ", description.casefold()).strip()
    if not normalized:
        return []
    candidates = sorted(supported_parts or SUPPORTED_PART_KEYS)
    matched: list[str] = []
    for part in candidates:
        terms = part_search_terms(part)
        if any(re.search(rf"\b{re.escape(term)}s?\b", normalized) for term in terms):
            if part == "WHEEL" and re.search(r"\bwheel\s+alignment\b", normalized):
                continue
            matched.append(part)
    return matched

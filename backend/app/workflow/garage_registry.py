from __future__ import annotations

import re
from dataclasses import dataclass

_GSTIN_RE = re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z]\dZ[A-Z\d]\b")


@dataclass(frozen=True)
class EmpaneledGarage:
    partner_id: str
    canonical_name: str
    aliases: tuple[str, ...]
    city: str
    tier: str = "network_authorized"


EMPANELED_GARAGES: tuple[EmpaneledGarage, ...] = (
    EmpaneledGarage(
        partner_id="GAR-HYN-NSK-01",
        canonical_name="Sahyadri Authorized Hyundai Bodyshop",
        aliases=("sahyadri authorized hyundai", "sahyadri hyundai"),
        city="Nashik",
    ),
    EmpaneledGarage(
        partner_id="GAR-HYN-MUM-02",
        canonical_name="Claimwise Authorized Hyundai Hub",
        aliases=("claimwise authorized hyundai", "claimwise hyundai hub"),
        city="Mumbai",
    ),
    EmpaneledGarage(
        partner_id="GAR-MSZ-PUN-03",
        canonical_name="Konkan Motors Authorized Workshop",
        aliases=("konkan motors", "maruti suzuki arena konkan"),
        city="Pune",
    ),
    EmpaneledGarage(
        partner_id="GAR-TAT-PUN-04",
        canonical_name="Concorde Tata Authorized Service",
        aliases=("concorde tata", "tata motors concorde"),
        city="Pune",
    ),
)


def _normalize(value: str | None) -> str:
    return " ".join((value or "").casefold().split())


def verify_garage_provenance(garage_name: str | None) -> dict[str, object]:
    """Check whether an extracted repair garage matches an empaneled network partner."""
    cleaned = " ".join((garage_name or "").split())
    if not cleaned:
        return {
            "status": "missing_garage_name",
            "garage_name": None,
            "partner_id": None,
            "city": None,
            "note": "No workshop name was extracted from the estimate document.",
        }

    norm = _normalize(cleaned)
    gst_match = _GSTIN_RE.search(cleaned.upper())
    for partner in EMPANELED_GARAGES:
        if any(alias in norm for alias in partner.aliases):
            return {
                "status": "empaneled_network",
                "garage_name": cleaned,
                "partner_id": partner.partner_id,
                "matched_partner": partner.canonical_name,
                "city": partner.city,
                "gstin_detected": gst_match.group(0) if gst_match else None,
                "note": (
                    f"Matched empaneled network partner {partner.canonical_name} "
                    f"({partner.partner_id}, {partner.city})."
                ),
            }

    return {
        "status": "unverified_external",
        "garage_name": cleaned,
        "partner_id": None,
        "city": None,
        "gstin_detected": gst_match.group(0) if gst_match else None,
        "note": (
            f"Workshop '{cleaned}' is not in the empaneled network registry; "
            "external estimates require staff verification before approval."
        ),
    }

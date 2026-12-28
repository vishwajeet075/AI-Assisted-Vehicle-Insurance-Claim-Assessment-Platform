from __future__ import annotations

import asyncio
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from app.workflow.agents import MockClaimAgents
from app.workflow.graph import build_claim_graph
from app.workflow.repair_costs import RepairCostCatalog, RepairPriceReference, RepairTaxonomyEntry
from app.workflow.schemas import ClaimWorkflowInput

GOLDEN_CASES_PATH = Path(__file__).resolve().with_name("golden_cases.json")


def _build_eval_catalog() -> RepairCostCatalog:
    part_specs = [
        ("BUMPER", "7000", "16000"),
        ("HEADLIGHT", "2500", "6000"),
        ("HOOD", "8000", "15000"),
    ]
    vehicles = [
        ("Tata", "Nexon", 2022, "compact_suv"),
        ("Hyundai", "i20", 2020, "hatchback"),
        ("Maruti Suzuki", "Baleno", 2021, "hatchback"),
    ]
    op_specs = [
        ("operation", "LABOR", "1000", "4000", "standard", "per_job"),
        ("consumable", "CONSUMABLES", "500", "2500", "standard", "per_job"),
    ]
    refs = tuple(
        [
            RepairPriceReference(
                reference_key=f"part:{sk}:{make}:{model}:{yr}",
                scope_type="part",
                scope_key=sk,
                make=make,
                model=model,
                model_year=yr,
                vehicle_class=vc,
                price_basis="aftermarket",
                minimum_amount=Decimal(lo),
                maximum_amount=Decimal(hi),
                currency="INR",
                region="IN",
                unit="each",
                source_title=f"Golden Catalog {make} {model} {sk}",
                source_url=None,
                source_observed_at=None,
                reference_origin="public_source",
                fixture_version="eval-kb-v1",
            )
            for sk, lo, hi in part_specs
            for make, model, yr, vc in vehicles
        ]
        + [
            RepairPriceReference(
                reference_key=f"{st}:{sk}:{vc}",
                scope_type=st,
                scope_key=sk,
                make=None,
                model=None,
                model_year=None,
                vehicle_class=vc,
                price_basis=basis,
                minimum_amount=Decimal(lo),
                maximum_amount=Decimal(hi),
                currency="INR",
                region="IN",
                unit=unit,
                source_title=f"Golden Catalog {sk} ({vc})",
                source_url=None,
                source_observed_at=None,
                reference_origin="public_source",
                fixture_version="eval-kb-v1",
            )
            for st, sk, lo, hi, basis, unit in op_specs
            for vc in ("compact_suv", "hatchback")
        ]
    )
    tax = {
        "BUMPER": RepairTaxonomyEntry(
            scope_type="part",
            scope_key="BUMPER",
            display_name="Bumper",
            material_type="plastic_nylon_rubber",
            default_depreciation_pct=Decimal("50.00"),
            is_consumable=False,
            synonyms=("BUMPER", "FRONT BUMPER"),
        ),
        "HEADLIGHT": RepairTaxonomyEntry(
            scope_type="part",
            scope_key="HEADLIGHT",
            display_name="Headlight",
            material_type="electrical",
            default_depreciation_pct=Decimal("50.00"),
            is_consumable=False,
            synonyms=("HEADLIGHT", "HEADLAMP"),
        ),
        "HOOD": RepairTaxonomyEntry(
            scope_type="part",
            scope_key="HOOD",
            display_name="Hood",
            material_type="metal",
            default_depreciation_pct=Decimal("0.00"),
            is_consumable=False,
            synonyms=("HOOD", "BONNET"),
        ),
        "LABOR": RepairTaxonomyEntry(
            scope_type="operation",
            scope_key="LABOR",
            display_name="R&R Labor",
            material_type="labor",
            default_depreciation_pct=Decimal("0.00"),
            is_consumable=False,
            synonyms=("LABOR", "LABOUR", "LABOR CHARGES"),
        ),
        "CONSUMABLES": RepairTaxonomyEntry(
            scope_type="consumable",
            scope_key="CONSUMABLES",
            display_name="Workshop Consumables",
            material_type="consumable",
            default_depreciation_pct=Decimal("100.00"),
            is_consumable=True,
            synonyms=("CONSUMABLE", "CONSUMABLES", "GREASE"),
        ),
    }
    return RepairCostCatalog(
        version="eval-kb-v1",
        prices={"BUMPER": Decimal("11500"), "HEADLIGHT": Decimal("4000"), "HOOD": Decimal("12000")},
        references=refs,
        taxonomy=tax,
    )


def _make_case_agents(case: dict[str, Any]) -> MockClaimAgents:
    pol = case["policy"]
    dmg = case["damage"]
    est = case["estimate"]
    forn = case["forensics"]
    intake = case.get("intake") or {}

    class EvalCaseAgents(MockClaimAgents):
        async def claim_intake(self, state):
            res = await super().claim_intake(state)
            return {**res, **intake}

        async def policy_verification(self, state):
            return {
                "status": "succeeded",
                "eligible": pol["eligible"],
                "verification_status": "verified_via_insurer_api",
                "coverage_type": pol["coverage_type"],
                "coverage_limit": pol["coverage_limit"],
                "deductible": pol["deductible"],
                "zero_depreciation": pol["zero_depreciation"],
                "insured_declared_value": pol["insured_declared_value"],
                "add_ons": pol["add_ons"],
                "behavior_flags": [],
            }

        async def damage_assessment(self, state):
            return {
                "status": "succeeded",
                "damaged_parts": dmg["damaged_parts"],
                "severity": dmg["severity"],
                "confidence": dmg["confidence"],
                "observed_vehicle_class": dmg["observed_vehicle_class"],
                "observed_registration": dmg["observed_registration"],
                "photo_authenticity": dmg["photo_authenticity"],
            }

        async def estimate_extraction(self, state):
            items = [
                {
                    "description": it["description"],
                    "category": it["category"],
                    "normalized_part_key": it["normalized_part_key"],
                    "quantity": 1,
                    "unit_amount": it["line_total"],
                    "line_total": it["line_total"],
                    "confidence": 0.95,
                    "source_page": 1,
                }
                for it in est["line_items"]
            ]
            out: dict[str, Any] = {
                "status": "succeeded",
                "reported_amount": case["reported_repair_amount"],
                "manual_reported_amount": case["reported_repair_amount"],
                "currency": "INR",
                "extraction_method": "pdf_vision_llm",
                "garage_name": est["garage_name"],
                "estimate_date": est.get("estimate_date"),
                "document_incident_date": est.get("document_incident_date"),
                "line_items": items,
            }
            if est.get("document_vehicle"):
                out["document_vehicle"] = est["document_vehicle"]
            return out

        async def claim_history(self, state):
            return {
                "status": "succeeded",
                "prior_claim_count": 0,
                "prior_fraud_confirmed_count": 0,
                "reused_evidence_matches": [],
                "perceptually_similar_evidence": forn.get("perceptually_similar_evidence", []),
                "evidence_forensics": {
                    "status": "succeeded",
                    "images": [{"evidence_id": 1, "flags": forn.get("flags", [])}],
                    "documents": [],
                    "forensics_flags": forn.get("flags", []),
                    "tamper_signals": forn.get("tamper_signals", []),
                    "has_live_or_hardware_provenance": forn.get(
                        "has_live_or_hardware_provenance", False
                    ),
                    "unverified_gallery_upload": forn.get("unverified_gallery_upload", False),
                    "warnings": [],
                },
            }

        async def fraud_analysis(self, state):
            est_val = state.get("estimate_validation") or {}
            timeline = est_val.get("timeline_conflicts") or []
            recon = (est_val.get("evidence_reconciliation") or {}).get("overall_authenticity")
            indicators: list[str] = []
            if timeline:
                indicators.append("incident_timeline_mismatch")
            if (
                est_val.get("vehicle_registration_conflict")
                or est_val.get("document_vehicle_conflict")
                or recon == "blocked_synthetic_or_duplicate"
            ):
                indicators.append("other_evidence_mismatch")
            return {
                "status": "succeeded",
                "anomaly_indicators": indicators,
                "summary": "Grounded cross-evidence check completed for evaluation.",
            }

    return EvalCaseAgents()


async def _evaluate_case(case: dict[str, Any], catalog: RepairCostCatalog) -> dict[str, Any]:
    async def load_cat() -> RepairCostCatalog:
        return catalog

    veh = case["vehicle"]
    pol = case["policy"]
    graph = build_claim_graph(
        _make_case_agents(case),
        MemorySaver(),
        repair_cost_loader=load_cat,
        market_research_enabled=True,
    )
    state = ClaimWorkflowInput(
        claim_id=900,
        customer_id=1,
        policy_number=pol["policy_number"],
        vehicle_make=veh["make"],
        vehicle_model=veh["model"],
        vehicle_year=veh["year"],
        vehicle_registration=veh["registration"],
        incident_at=case["incident_at"],
        description=case["description"],
        evidence_refs=[
            {"evidence_id": 1, "kind": "image"},
            {"evidence_id": 2, "kind": "garage_estimate"},
        ],
        reported_repair_amount=case["reported_repair_amount"],
    ).to_state(f"eval-run-{case['case_id']}", f"eval-thread-{case['case_id']}")

    result = await graph.ainvoke(
        state, config={"configurable": {"thread_id": state["thread_id"]}}
    )
    exp = case["expected"]
    initial_route = result.get("route")
    est_val = result.get("estimate_validation") or {}
    fraud = result.get("fraud_result") or {}
    if exp.get("resume_approve") and result.get("workflow_status") == "review_required":
        result = await graph.ainvoke(
            Command(
                resume={
                    "decision": "approve",
                    "reason": "Officer approved policy-adjusted deduction",
                    "reviewer_id": "eval-officer",
                    "reviewer_role": "claims_officer",
                    "recommended_route": initial_route or "manual_review",
                    "evidence_snapshot": {"image_ids": [1], "document_ids": [2]},
                }
            ),
            config={"configurable": {"thread_id": state["thread_id"]}},
        )
    settle = result.get("settlement_result") or {}
    clauses = {c["clause_id"] for c in (est_val.get("cited_policy_clauses") or [])}
    blocked = (fraud.get("approval_eligibility") or {}).get("status") == "blocked"
    score = fraud.get("score")

    checks: dict[str, bool] = {}
    if "route" in exp:
        checks["route_match"] = initial_route == exp["route"]
    if "approval_blocked" in exp:
        checks["approval_gate_match"] = blocked == exp["approval_blocked"]
    if "risk_min" in exp:
        checks["risk_floor_match"] = isinstance(score, int) and score >= exp["risk_min"]
    if "risk_max" in exp:
        checks["risk_ceiling_match"] = isinstance(score, int) and score <= exp["risk_max"]
    if "overall_authenticity" in exp:
        recon_auth = (est_val.get("evidence_reconciliation") or {}).get("overall_authenticity")
        checks["reconciliation_match"] = recon_auth == exp["overall_authenticity"]
    if "ctl_risk" in exp:
        checks["ctl_flag_match"] = (
            bool(est_val.get("constructive_total_loss_risk")) == exp["ctl_risk"]
        )
    if "required_clauses" in exp:
        checks["rag_clauses_match"] = set(exp["required_clauses"]).issubset(clauses)
    for num_field in ("parts_depreciation", "excluded_consumables", "recommended_payout"):
        if num_field in exp:
            checks[f"{num_field}_match"] = settle.get(num_field) == exp[num_field]

    return {
        "case_id": case["case_id"],
        "title": case["title"],
        "passed": all(checks.values()),
        "checks": checks,
        "observed": {
            "route": initial_route,
            "score": score,
            "approval_blocked": blocked,
            "cited_clauses": sorted(clauses),
            "recommended_payout": settle.get("recommended_payout"),
        },
    }


async def run_golden_evals(cases_path: Path = GOLDEN_CASES_PATH) -> dict[str, Any]:
    cases = json.loads(cases_path.read_text(encoding="utf-8"))
    catalog = _build_eval_catalog()
    results = [await _evaluate_case(case, catalog) for case in cases]
    total_checks = sum(len(r["checks"]) for r in results)
    passed_checks = sum(sum(1 for ok in r["checks"].values() if ok) for r in results)
    passed_cases = sum(1 for r in results if r["passed"])
    return {
        "total_cases": len(results),
        "passed_cases": passed_cases,
        "case_pass_rate_pct": round(passed_cases / max(1, len(results)) * 100, 1),
        "total_assertions": total_checks,
        "passed_assertions": passed_checks,
        "assertion_pass_rate_pct": round(passed_checks / max(1, total_checks) * 100, 1),
        "results": results,
    }


if __name__ == "__main__":
    report = asyncio.run(run_golden_evals())
    print(json.dumps(report, indent=2))

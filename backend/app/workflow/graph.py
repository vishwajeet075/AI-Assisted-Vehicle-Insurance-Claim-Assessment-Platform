from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime
from decimal import Decimal
from time import perf_counter

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from pydantic import ValidationError

from app.workflow.agents import AgentExecutionError, ClaimAgentAdapter
from app.workflow.parts import canonical_part_key, mentioned_part_keys
from app.workflow.repair_costs import RepairCostCatalog
from app.workflow.repair_knowledge_base import (
    estimate_from_repair_knowledge_base,
    expected_vehicle_class,
)
from app.workflow.schemas import ReviewDecision
from app.workflow.state import (
    AgentResult,
    ClaimState,
    WorkflowError,
)
from app.workflow.tracing import trace_agent_event

_REPAIR_COSTS = {"BUMPER": 15_000.0, "HEADLIGHT": 20_000.0, "DOOR": 25_000.0}

AgentOperation = Callable[[ClaimState], Awaitable[AgentResult]]
RepairCostLoader = Callable[[], Awaitable[RepairCostCatalog]]
ExecutionRecorder = Callable[[dict[str, object]], Awaitable[None]]


def build_claim_graph(
    agents: ClaimAgentAdapter,
    checkpointer: BaseCheckpointSaver,
    *,
    trace_enabled: bool = False,
    repair_cost_loader: RepairCostLoader | None = None,
    market_research_enabled: bool = False,
    execution_recorder: ExecutionRecorder | None = None,
):
    async def validate_submission(state: ClaimState) -> dict[str, object]:
        errors: list[WorkflowError] = []
        if not state["description"].strip():
            errors.append(_workflow_error("validate_submission", "description_required"))
        if not any(item["kind"] == "image" for item in state["evidence_refs"]):
            errors.append(_workflow_error("validate_submission", "vehicle_image_required"))
        if not any(item["kind"] == "garage_estimate" for item in state["evidence_refs"]):
            errors.append(_workflow_error("validate_submission", "garage_estimate_required"))
        if errors:
            reasons = [
                f"Submission validation needs correction: {error['message']}."
                for error in errors
            ]
            return {
                "workflow_status": "review_required",
                "route": "manual_review",
                "route_reasons": reasons,
                "review_request": {
                    "claim_id": state["claim_id"],
                    "recommended_route": "manual_review",
                    "reasons": reasons,
                    "fraud_score": None,
                },
                "errors": errors,
            }
        return {
            "workflow_status": "running",
        }

    async def claim_intake(state: ClaimState) -> dict[str, object]:
        adapter = getattr(agents, "claim_intake_adapter", None)
        update = await _run_agent(
            "claim_intake",
            "intake_result",
            agents.claim_intake,
            state,
            trace_enabled=trace_enabled,
            model=getattr(adapter, "model", "mock"),
            prompt_version=getattr(adapter, "prompt_version", None),
            execution_recorder=execution_recorder,
        )
        intake = update["intake_result"]
        if intake["status"] == "failed" and state["description"].strip():
            failure_details = update.pop("errors", [])
            update["warnings"] = failure_details
            update["intake_result"] = {
                "status": "degraded",
                "accident_type": "unknown",
                "normalized_description": state["description"],
                "error": intake.get("error", "Intake normalization failed."),
            }
            trace_agent_event(
                enabled=trace_enabled,
                agent="claim_intake",
                model=getattr(adapter, "model", "mock"),
                event="fallback",
                payload={
                    "fallback": "original_description",
                    "reason": "intake_normalization_unavailable",
                },
            )
        return update

    async def policy_verification(state: ClaimState) -> dict[str, object]:
        adapter = getattr(agents, "policy_interpretation_adapter", None)
        update = await _run_agent(
            "policy_verification",
            "policy_result",
            agents.policy_verification,
            state,
            trace_enabled=trace_enabled,
            model=getattr(adapter, "model", "mock"),
            prompt_version=getattr(adapter, "prompt_version", None),
            execution_recorder=execution_recorder,
        )
        policy_result = update["policy_result"]
        if (
            isinstance(policy_result, dict)
            and policy_result.get("summary_status") == "fallback"
        ):
            update["warnings"] = [
                _workflow_error(
                    "policy_verification",
                    "policy_summary_fallback",
                    message=str(
                        policy_result.get(
                            "summary_warning",
                            "AI policy explanation unavailable; stored policy facts were used.",
                        )
                    ),
                )
            ]
        return update

    async def damage_assessment(state: ClaimState) -> dict[str, object]:
        adapter = getattr(agents, "damage_assessment_adapter", None)
        return await _run_agent(
            "damage_assessment",
            "damage_result",
            agents.damage_assessment,
            state,
            trace_enabled=trace_enabled,
            model=getattr(adapter, "model", "mock"),
            prompt_version=getattr(adapter, "prompt_version", None),
            execution_recorder=execution_recorder,
        )

    async def estimate_extraction(state: ClaimState) -> dict[str, object]:
        adapter = getattr(agents, "estimate_extraction_adapter", None)
        update = await _run_agent(
            "estimate_extraction",
            "estimate_extraction",
            agents.estimate_extraction,
            state,
            trace_enabled=trace_enabled,
            model=getattr(adapter, "model", "mock"),
            prompt_version=getattr(adapter, "prompt_version", None),
            execution_recorder=execution_recorder,
        )
        extraction = update["estimate_extraction"]
        estimate_refs = [
            item["evidence_id"]
            for item in state["evidence_refs"]
            if item["kind"] == "garage_estimate"
        ]
        if estimate_refs:
            extraction.setdefault("source_evidence_id", estimate_refs[-1])
        if extraction["status"] != "succeeded":
            return update

        validation_errors: list[WorkflowError] = []
        confidence = extraction.get("confidence", 1.0)
        if confidence < 0.7:
            validation_errors.append(
                _workflow_error(
                    "estimate_extraction",
                    "estimate_extraction_low_confidence",
                )
            )
        line_items = extraction.get("line_items", [])
        if line_items:
            line_items_total = sum(
                (Decimal(str(item["line_total"])) for item in line_items),
                Decimal("0.00"),
            )
            extracted_total = Decimal(str(extraction["reported_amount"]))
            if abs(line_items_total - extracted_total) > Decimal("1.00"):
                validation_errors.append(
                    _workflow_error(
                        "estimate_extraction",
                        "estimate_line_items_do_not_reconcile",
                    )
                )
        manual_amount = extraction.get("manual_reported_amount")
        if manual_amount is not None and abs(
            Decimal(str(manual_amount)) - Decimal(str(extraction["reported_amount"]))
        ) > Decimal("1.00"):
            validation_errors.append(
                _workflow_error(
                    "estimate_extraction",
                    "manual_estimate_amount_mismatch",
                )
            )
        if validation_errors:
            update["errors"] = validation_errors
        return update

    async def claim_history(state: ClaimState) -> dict[str, object]:
        return await _run_agent(
            "claim_history",
            "claim_history",
            agents.claim_history,
            state,
            trace_enabled=trace_enabled,
            model="database",
            execution_recorder=execution_recorder,
        )

    async def market_repair_estimation(state: ClaimState) -> dict[str, object]:
        if repair_cost_loader is not None:
            async def estimate_from_catalog(claim_state: ClaimState) -> AgentResult:
                catalog = await repair_cost_loader()
                return estimate_from_repair_knowledge_base(claim_state, catalog)

            return await _run_agent(
                "market_repair_estimator",
                "market_estimate",
                estimate_from_catalog,
                state,
                trace_enabled=trace_enabled,
                model="deterministic-repair-knowledge-base",
                prompt_version=None,
                execution_recorder=execution_recorder,
            )

        adapter = getattr(agents, "market_repair_estimator_adapter", None)
        return await _run_agent(
            "market_repair_estimator",
            "market_estimate",
            agents.estimate_market_repair_cost,
            state,
            trace_enabled=trace_enabled,
            model=getattr(adapter, "model", "mock"),
            prompt_version=getattr(adapter, "prompt_version", None),
            execution_recorder=execution_recorder,
        )

    async def summarize_estimate(
        state: ClaimState,
        validation_result: dict[str, object],
        validation_errors: list[WorkflowError] | None = None,
    ) -> dict[str, object]:
        reported = validation_result.get("reported_amount")
        comparison_status = validation_result.get("comparison_status")
        if comparison_status == "incomplete":
            summary = validation_result.get("comparison_note") or (
                "The estimate comparison is incomplete and requires human review."
            )
        elif comparison_status == "market_range":
            minimum = validation_result.get("expected_min")
            maximum = validation_result.get("expected_max")
            position = validation_result.get("market_range_position")
            summary = (
                f"Garage estimate: INR {reported:,.0f}. "
                f"Repair-reference range: INR {minimum:,.0f}-{maximum:,.0f}. "
                f"Range position: {position}. "
                "This is advisory and requires claims-officer confirmation."
            )
        else:
            summary = (
                f"Garage estimate: INR {reported:,.0f}. "
                "The deterministic estimate comparison is complete."
            )
        validation_result["summary_status"] = "succeeded"
        validation_result["summary"] = summary
        update: dict[str, object] = {"estimate_validation": validation_result}
        if validation_errors:
            update["errors"] = validation_errors
        return update

    async def estimate_validation(state: ClaimState) -> dict[str, object]:
        if "market_estimate" in state:
            market = state["market_estimate"]
            extraction = state.get("estimate_extraction")
            document_vehicle_conflict = _document_vehicle_conflict(state, extraction)
            reported = (
                float(extraction["reported_amount"])
                if extraction is not None
                and extraction.get("status") == "succeeded"
                and extraction.get("reported_amount") is not None
                else None
            )
            minimum = market.get("expected_min")
            maximum = market.get("expected_max")
            sources = market.get("sources", [])
            coverage = market.get("evidence_coverage", 0.0)
            damage = state.get("damage_result")
            damage_parts = {
                canonical_part_key(part) for part in (damage or {}).get("damaged_parts", [])
            }
            non_adjustment_lines = [
                item
                for item in (extraction or {}).get("line_items", [])
                if item.get("category") not in {"tax", "discount"}
            ]
            estimate_parts = {
                canonical_part_key(item["normalized_part_key"])
                for item in non_adjustment_lines
                if item.get("normalized_part_key")
            }
            mentioned_estimate_parts = {
                part
                for item in non_adjustment_lines
                for part in mentioned_part_keys(item.get("description", ""))
            }
            image_comparison_available = (
                damage is not None
                and damage.get("status") == "succeeded"
                and bool(non_adjustment_lines)
            )
            estimate_parts_not_image_confirmed = (
                sorted(estimate_parts - damage_parts) if image_comparison_available else []
            )
            image_parts_not_on_estimate = (
                sorted(damage_parts - (estimate_parts | mentioned_estimate_parts))
                if image_comparison_available
                else []
            )
            uncovered_market_scopes = market.get("uncovered_scopes", [])
            unbenchmarked_categories: set[str] = set()
            unmatched_estimate_lines: list[str] = []
            line_items = (
                extraction.get("line_items", [])
                if extraction is not None and extraction.get("status") == "succeeded"
                else []
            )
            scope_estimates = {
                item["line_number"]: item
                for item in market.get("scope_estimates", [])
                if isinstance(item, dict) and isinstance(item.get("line_number"), int)
            }
            line_comparisons: list[dict[str, object]] = []
            for line_number, item in enumerate(line_items, start=1):
                scope_estimate = scope_estimates.get(line_number)
                expected_min = (
                    scope_estimate.get("expected_min") if scope_estimate is not None else None
                )
                expected_max = (
                    scope_estimate.get("expected_max") if scope_estimate is not None else None
                )
                category = item.get("category", "other")
                if category in {"tax", "discount"}:
                    comparison_status = "not_benchmarked"
                elif expected_min is None or expected_max is None:
                    comparison_status = "unpriced"
                elif item["line_total"] < expected_min:
                    comparison_status = "below"
                elif item["line_total"] > expected_max:
                    comparison_status = "above"
                else:
                    comparison_status = "within"
                line_comparisons.append(
                    {
                        "line_number": line_number,
                        "description": item["description"],
                        "category": category,
                        "line_total": item["line_total"],
                        "status": comparison_status,
                        "expected_min": expected_min,
                        "expected_max": expected_max,
                        "source_ids": (
                            scope_estimate.get("source_ids", [])
                            if scope_estimate is not None
                            else []
                        ),
                    }
                )
            itemized_comparison = (
                extraction is not None
                and extraction.get("extraction_method") == "manual_demo_input"
            )
            if not itemized_comparison:
                if not line_items:
                    if market.get("status") == "succeeded":
                        unmatched_estimate_lines.append(
                            "Garage estimate line items were unavailable"
                        )
                else:
                    for item in line_items:
                        category = item.get("category")
                        if category not in {
                            "part",
                            "labor",
                            "paint",
                            "tax",
                            "discount",
                            "fee",
                            "other",
                        }:
                            unbenchmarked_categories.add(category or "unknown")
                        part_key = item.get("normalized_part_key")
                        if category == "part" and not part_key:
                            unmatched_estimate_lines.append(item["description"])
            line_item_coverage_complete = not unmatched_estimate_lines and not (
                unbenchmarked_categories
            )
            complete = (
                market.get("status") == "succeeded"
                and minimum is not None
                and maximum is not None
                and minimum <= maximum
                and coverage == 1.0
                and reported is not None
                and bool(sources)
                and not uncovered_market_scopes
                and line_item_coverage_complete
            )
            expected_amount = round((float(minimum) + float(maximum)) / 2, 2) if complete else None
            position = None
            variance = None
            if complete:
                if reported < float(minimum):
                    position = "below"
                elif reported > float(maximum):
                    position = "above"
                    variance = min(
                        100.0,
                        round((reported - float(maximum)) / max(float(maximum), 1.0) * 100, 2),
                    )
                else:
                    position = "within"
                    variance = 0.0
            if complete:
                comparison_note = (
                    "This is an advisory, source-backed repair-reference range; a human reviewer "
                    "must confirm the estimate before approval."
                )
            elif market.get("status") == "succeeded":
                comparison_note = (
                    "Repair-reference coverage is incomplete for one or more garage-estimate "
                    "scopes, or a garage line could not be mapped; manual review is required. "
                    "Image-to-estimate part differences are reported separately and do not "
                    "change the market-pricing scope."
                )
            else:
                comparison_note = market.get("error") or (
                    "The catalog did not provide a complete, sourced range for all repair costs."
                )
            validation_result: dict[str, object] = {
                "status": "succeeded",
                "expected_amount": expected_amount,
                "reported_amount": reported,
                "variance_score": variance,
                "comparison_status": "market_range" if complete else "incomplete",
                "comparison_note": comparison_note,
                "expected_min": minimum if complete else None,
                "expected_max": maximum if complete else None,
                "market_range_position": position,
                "evidence_coverage": coverage,
                "cost_breakdown": market.get("cost_breakdown", {}),
                "sources": sources,
                "market_research_status": market.get("status"),
                "market_notes": market.get("notes"),
                "repair_cost_version": market.get(
                    "knowledge_base_version", "repair-knowledge-base"
                ),
                "unbenchmarked_categories": sorted(unbenchmarked_categories),
                "unmatched_parts": [],
                "unmatched_estimate_lines": unmatched_estimate_lines,
                "estimate_parts_not_image_confirmed": estimate_parts_not_image_confirmed,
                "image_parts_not_on_estimate": image_parts_not_on_estimate,
                "image_comparison_status": (
                    "available" if image_comparison_available else "unavailable"
                ),
                "uncovered_market_scopes": uncovered_market_scopes,
                "line_comparisons": line_comparisons,
                "unpriced_parts": [],
                "document_vehicle_conflict": document_vehicle_conflict,
                "vehicle_class_conflict": _vehicle_class_conflict(state),
                "timeline_conflicts": _timeline_conflicts(state, extraction),
                "partial_reference_overrun": None,
            }
            validation_result["partial_reference_overrun"] = _partial_reference_overrun(
                validation_result,
                extraction,
            )
            return await summarize_estimate(state, validation_result)

        damage = state.get("damage_result")
        extraction = state.get("estimate_extraction")
        if (
            damage is None
            or damage["status"] != "succeeded"
            or extraction is None
            or extraction["status"] != "succeeded"
        ):
            error = _workflow_error(
                "estimate_validation",
                "required_analysis_unavailable",
                retryable=True,
            )
            return {
                "estimate_validation": {
                    "status": "failed",
                    "error": "Damage or estimate analysis is unavailable.",
                },
                "errors": [error],
            }

        if repair_cost_loader is None:
            prices: dict[str, Decimal | float] = _REPAIR_COSTS
            cost_version = "demo-v1"
        else:
            try:
                catalog = await repair_cost_loader()
            except AgentExecutionError as error:
                return {
                    "estimate_validation": {
                        "status": "failed",
                        "error": str(error),
                        "unpriced_parts": [],
                    },
                    "errors": [
                        _workflow_error(
                            "estimate_validation",
                            error.code,
                            message=str(error),
                            retryable=error.retryable,
                        )
                    ],
                }
            prices = catalog.prices
            cost_version = catalog.version
            prices = {canonical_part_key(part): value for part, value in prices.items()}

        damaged_parts = list(
            dict.fromkeys(canonical_part_key(part) for part in damage.get("damaged_parts", []))
        )
        unpriced_parts = [part for part in damaged_parts if part not in prices]
        if not damaged_parts or unpriced_parts:
            error = _workflow_error(
                "estimate_validation",
                "repair_cost_not_found" if damaged_parts else "damage_parts_missing",
            )
            return {
                "estimate_validation": {
                    "status": "failed",
                    "error": (
                        "No assessed repair parts were available."
                        if not damaged_parts
                        else "A repair-cost reference is missing for assessed damage."
                    ),
                    "unpriced_parts": unpriced_parts,
                },
                "errors": [error],
            }

        expected_amount_decimal = sum(
            (Decimal(str(prices[part])) for part in damaged_parts),
            Decimal("0.00"),
        )
        reported_amount_decimal = Decimal(str(extraction["reported_amount"]))
        validation_errors: list[WorkflowError] = []
        expected_amount = float(expected_amount_decimal)
        reported_amount = float(reported_amount_decimal)
        extraction_method = extraction.get("extraction_method")
        line_items = extraction.get("line_items", [])
        comparison_status = "incomplete"
        unbenchmarked_categories: list[str] = []
        unmatched_parts: list[str] = []
        unmatched_estimate_lines: list[str] = []
        comparison_note = (
            "The repair-cost catalog covers damaged parts only; the full estimate "
            "cannot be compared until its line items have matching reference prices."
        )
        if extraction_method == "manual_demo_input":
            comparison_status = "demo_total"
            comparable_reported_amount = reported_amount_decimal
            comparable_expected_amount = expected_amount_decimal
        else:
            part_lines = [
                item
                for item in line_items
                if item["category"] == "part" and item.get("normalized_part_key") is not None
            ]
            matched_parts = {
                canonical_part_key(item["normalized_part_key"])
                for item in part_lines
                if canonical_part_key(item["normalized_part_key"]) in damaged_parts
            }
            unmatched_parts = sorted(set(damaged_parts) - matched_parts)
            unbenchmarked_categories = sorted(
                {item["category"] for item in line_items if item["category"] != "part"}
            )
            unmatched_estimate_lines = [
                item["description"]
                for item in line_items
                if item["category"] == "part"
                and (
                    item.get("normalized_part_key") is None
                    or canonical_part_key(item["normalized_part_key"]) not in damaged_parts
                )
            ]
            has_unmatched_part_line = bool(unmatched_estimate_lines)
            if (
                line_items
                and not unmatched_parts
                and not unbenchmarked_categories
                and not has_unmatched_part_line
            ):
                comparison_status = "complete"
                comparable_reported_amount = sum(
                    (Decimal(str(item["line_total"])) for item in part_lines),
                    Decimal("0.00"),
                )
                comparable_expected_amount = expected_amount_decimal
                comparison_note = (
                    "All estimate line items and assessed parts have matching "
                    "part-cost reference data."
                )
            else:
                comparable_reported_amount = None
                comparable_expected_amount = None
                validation_errors.append(
                    _workflow_error(
                        "estimate_validation",
                        "estimate_comparison_incomplete",
                    )
                )

        variance_score = (
            min(
                Decimal("100"),
                abs(comparable_reported_amount - comparable_expected_amount)
                / comparable_expected_amount
                * Decimal("100"),
            )
            if comparable_reported_amount is not None
            and comparable_expected_amount is not None
            and comparable_expected_amount > 0
            else None
        )
        validation_result: dict[str, object] = {
            "status": "succeeded",
            "expected_amount": expected_amount,
            "reported_amount": reported_amount,
            "variance_score": (
                round(float(variance_score), 2) if variance_score is not None else None
            ),
            "comparison_status": comparison_status,
            "comparison_note": comparison_note,
            "unbenchmarked_categories": unbenchmarked_categories,
            "unmatched_parts": unmatched_parts,
            "unmatched_estimate_lines": unmatched_estimate_lines,
            "repair_cost_version": cost_version,
            "unpriced_parts": [],
            "document_vehicle_conflict": _document_vehicle_conflict(state, extraction),
            "vehicle_class_conflict": _vehicle_class_conflict(state),
            "timeline_conflicts": _timeline_conflicts(state, extraction),
            "partial_reference_overrun": None,
        }
        return await summarize_estimate(state, validation_result, validation_errors)

    async def fraud_analysis(state: ClaimState) -> dict[str, object]:
        adapter = getattr(agents, "fraud_analysis_adapter", None)
        return await _run_agent(
            "fraud_analysis",
            "fraud_analysis",
            agents.fraud_analysis,
            state,
            trace_enabled=trace_enabled,
            model=getattr(adapter, "model", "mock"),
            prompt_version=getattr(adapter, "prompt_version", None),
            execution_recorder=execution_recorder,
        )

    async def fraud_scoring(state: ClaimState) -> dict[str, object]:
        policy = state.get("policy_result")
        damage = state.get("damage_result")
        history = state.get("claim_history")
        analysis = state.get("fraud_analysis")
        if any(
            result is None or result["status"] != "succeeded"
            for result in (policy, damage, history, analysis)
        ):
            return {
                "fraud_result": {
                    "status": "failed",
                    "error": "One or more required risk signals are unavailable.",
                },
                "errors": [
                    _workflow_error(
                        "fraud_scoring",
                        "required_risk_signal_unavailable",
                        retryable=True,
                    )
                ],
            }

        components = {
            "claim_frequency": min(100.0, history["prior_claim_count"] * 25.0),
            "image_confidence_uncertainty": (1.0 - damage["confidence"]) * 100.0,
            "policy_eligibility_issue": 100.0 if policy.get("behavior_flags") else 0.0,
            "anomaly_indicators": min(
                100.0,
                float(len(analysis.get("anomaly_indicators", [])) * 34),
            ),
        }
        estimate = state.get("estimate_validation") or {}
        partial_overrun = estimate.get("partial_reference_overrun")
        document_conflict = estimate.get("document_vehicle_conflict")
        timeline_conflicts = estimate.get("timeline_conflicts") or []
        reused_evidence = history.get("reused_evidence_matches") or []
        prior_fraud_count = int(history.get("prior_fraud_confirmed_count") or 0)
        reconciliation_mismatch = any(
            error["code"] == "estimate_line_items_do_not_reconcile"
            for error in state.get("errors", [])
        )
        unconfirmed_parts = estimate.get("estimate_parts_not_image_confirmed", [])
        signals: list[str] = []
        if document_conflict:
            signals.append("estimate_vehicle_mismatch")
        if timeline_conflicts:
            signals.append("estimate_timeline_conflict")
        if reconciliation_mismatch:
            signals.append("estimate_line_items_do_not_reconcile")
        if isinstance(partial_overrun, (int, float)) and partial_overrun >= 50:
            signals.append("estimate_far_above_partial_reference_range")
        if len(unconfirmed_parts) >= 2:
            signals.append("multiple_estimate_parts_not_image_confirmed")
        if reused_evidence:
            signals.append("duplicate_evidence_across_claims")
        if prior_fraud_count > 0:
            signals.append("prior_fraud_confirmed_history")

        components["estimate_vehicle_mismatch"] = 100.0 if document_conflict else 0.0
        components["estimate_timeline_conflict"] = 100.0 if timeline_conflicts else 0.0
        components["estimate_line_reconciliation_mismatch"] = (
            100.0 if reconciliation_mismatch else 0.0
        )
        components["partial_reference_overrun"] = float(partial_overrun or 0.0)
        components["unconfirmed_estimate_scopes"] = min(100.0, len(unconfirmed_parts) * 25.0)
        components["duplicate_evidence_across_claims"] = 100.0 if reused_evidence else 0.0
        components["prior_fraud_confirmed_history"] = min(100.0, prior_fraud_count * 50.0)

        weighted_score = round(
            components["claim_frequency"] * 0.40
            + components["anomaly_indicators"] * 0.60
        )
        risk_floor = (
            80.0
            if len(signals) >= 3
            else 71.0
            if (len(signals) == 2 or bool(reused_evidence))
            else 0.0
        )
        components["corroborated_evidence_risk_floor"] = risk_floor
        score = max(weighted_score, int(risk_floor))
        category = "low" if score < 30 else "medium" if score <= 70 else "high"
        return {
            "fraud_result": {
                "status": "succeeded",
                "score": score,
                "category": category,
                "components": components,
                "evidence_risk_signals": signals,
            }
        }

    async def route_claim(state: ClaimState) -> dict[str, object]:
        policy = state.get("policy_result")
        damage = state.get("damage_result")
        fraud = state.get("fraud_result")
        estimate = state.get("estimate_validation")
        reasons: list[str] = []
        variance = (
            float(estimate["variance_score"])
            if (
                estimate is not None
                and estimate.get("status") == "succeeded"
                and estimate.get("variance_score") is not None
            )
            else None
        )
        blocking_errors = [
            error
            for error in state.get("errors", [])
            if error["code"]
            not in {
                "estimate_comparison_incomplete",
                "estimate_comparison_unavailable",
            }
        ]
        if blocking_errors:
            reasons.append("One or more analysis steps need review.")
        if policy is None or policy["status"] != "succeeded" or not policy.get("eligible"):
            reasons.append("Policy eligibility needs human confirmation.")
        elif policy.get("behavior_flags"):
            reasons.append("Policy flags require human confirmation before a decision.")
        if damage is None or damage["status"] != "succeeded" or damage.get("confidence", 0) < 0.6:
            reasons.append("Damage analysis is incomplete or low confidence.")
        elif damage.get("image_quality") in {"low_light_or_blurry", "occluded"}:
            reasons.append(
                "Uploaded vehicle photo quality is low or obstructed; "
                "confirm visible damage manually."
            )
        if estimate is not None and estimate.get("vehicle_class_conflict"):
            vc = estimate["vehicle_class_conflict"]
            reasons.append(
                f"Photos appear to show a {vc['observed_vehicle_class'].replace('_', ' ')}, "
                "while the insured vehicle is classified as a "
                f"{vc['expected_vehicle_class'].replace('_', ' ')}. Confirm vehicle identity."
            )
        if fraud is None or fraud["status"] != "succeeded":
            reasons.append(_risk_score_unavailable_reason(state))
        if estimate is not None and estimate.get("comparison_status") == "incomplete":
            categories = estimate.get("unbenchmarked_categories", [])
            unmatched = estimate.get("unmatched_parts", [])
            unmatched_lines = estimate.get("unmatched_estimate_lines", [])
            detail = []
            if unmatched:
                detail.append(f"no matching estimate part lines for {', '.join(unmatched)}")
            if unmatched_lines:
                detail.append("unmapped estimate lines: " + ", ".join(unmatched_lines))
            if categories:
                detail.append(f"no reference prices for {', '.join(categories)} charges")
            if not detail:
                detail.append("not all estimate costs have like-for-like reference prices")
            reasons.append(
                "Estimate comparison is incomplete: "
                + "; ".join(detail)
                + ". Manual review is required."
            )
        if estimate is not None and estimate.get("document_vehicle_conflict"):
            conflict = estimate["document_vehicle_conflict"]
            reasons.append(
                "The estimate identifies "
                f"{conflict['document_vehicle']}, but the policy covers "
                f"{conflict['insured_vehicle']}. Confirm that the estimate belongs to this claim."
            )
        if estimate is not None and estimate.get("timeline_conflicts"):
            for timeline_issue in estimate["timeline_conflicts"]:
                reasons.append(str(timeline_issue["message"]))
        if estimate is not None and estimate.get("image_parts_not_on_estimate"):
            missing_estimate_parts = ", ".join(estimate["image_parts_not_on_estimate"])
            reasons.append(
                "Visible damage detected in photos is not listed on the garage estimate: "
                f"{missing_estimate_parts}. Confirm whether supplemental scope is required."
            )
        history = state.get("claim_history") or {}
        if history.get("reused_evidence_matches"):
            reasons.append(
                "Uploaded evidence matches another claim on file; "
                "verify originality before approval."
            )
        if (history.get("prior_fraud_confirmed_count") or 0) > 0:
            reasons.append(
                "Customer has prior confirmed fraud history; officer review is required."
            )
        if estimate is not None and estimate.get("partial_reference_overrun") is not None:
            if estimate["partial_reference_overrun"] >= 50:
                reasons.append(
                    "The estimate total is substantially above the partial known-scope "
                    "reference ceiling; uncovered scopes still require human validation."
                )
        market_range = estimate is not None and estimate.get("comparison_status") == "market_range"
        if market_range:
            if estimate.get("market_range_position") != "within":
                reasons.append(
                    "The garage estimate is outside the reference range and requires "
                    "manual review."
                )
        if variance is not None and variance >= 50 and not market_range:
            reasons.append(
                "Estimate variance is at least 50 percent and requires claims-officer review."
            )
        elif variance is not None and variance >= 20 and not market_range:
            reasons.append("Estimate variance is at least 20 percent and requires manual review.")

        anomaly_indicators = state.get("fraud_analysis", {}).get("anomaly_indicators", [])
        fraud_referral_recommended = bool(anomaly_indicators) or (
            fraud is not None and fraud.get("score", 0) > 70
        )
        if fraud_referral_recommended:
            reasons.append(
                "Combined risk signals warrant claims-officer triage. The claims "
                "officer must review the supporting evidence and decide whether to refer for "
                "fraud investigation."
            )

        if reasons:
            route = "manual_review"
        elif fraud["score"] >= 30:
            route = "manual_review"
            reasons.append("The risk score is in the manual-review range.")
        else:
            route = "auto_approve"
            reasons.append("All required automated checks passed with a low risk score.")

        if any(warning["node"] == "claim_intake" for warning in state.get("warnings", [])):
            reasons.append(
                "Claim-intake normalization was unavailable; the original description was used."
            )

        update: dict[str, object] = {
            "route": route,
            "route_reasons": reasons,
            "workflow_status": "running" if route == "auto_approve" else "review_required",
        }
        if route != "auto_approve":
            update["review_request"] = {
                "claim_id": state["claim_id"],
                "recommended_route": route,
                "reasons": reasons,
                "fraud_score": fraud.get("score") if fraud else None,
            }
        return update

    async def human_review(state: ClaimState) -> dict[str, object]:
        response = interrupt(state["review_request"])
        try:
            decision = ReviewDecision.model_validate(response)
        except ValidationError as error:
            raise ValueError("The human-review response is invalid.") from error
        decision = decision.model_copy(
            update={"recommended_route": state.get("route", "manual_review")}
        )
        return {
            "review_decision": decision.model_dump(),
            "review_decisions": [decision.model_dump()],
            "workflow_status": "running",
        }

    async def apply_review_decision(state: ClaimState) -> dict[str, object]:
        decision = state.get("review_decision")
        if decision is None:
            raise ValueError("A review decision is required to resume this workflow.")
        if state.get("route") == "fraud_investigation":
            if decision["decision"] == "fraud_confirmed":
                return {"workflow_status": "fraud_confirmed"}
            if decision["decision"] == "not_fraud":
                reasons = [
                    *state.get("route_reasons", []),
                    f"Fraud investigator ruled out fraud: {decision['reason']}",
                ]
                return {
                    "route": "fraud_cleared_review",
                    "route_reasons": reasons,
                    "review_request": {
                        "claim_id": state["claim_id"],
                        "recommended_route": "fraud_cleared_review",
                        "reasons": reasons,
                        "fraud_score": (state.get("fraud_result", {}).get("score")),
                    },
                    "workflow_status": "review_required",
                }
            raise ValueError("Fraud-investigation cases require an investigator decision.")
        if decision["decision"] == "refer_fraud":
            if decision.get("reviewer_role") not in {"claims_officer", "admin"}:
                raise ValueError("Only a claims officer can refer a claim for investigation.")
            reasons = [
                *state.get("route_reasons", []),
                f"Claims officer referred the claim for fraud investigation: {decision['reason']}",
            ]
            return {
                "route": "fraud_investigation",
                "route_reasons": reasons,
                "review_request": {
                    "claim_id": state["claim_id"],
                    "recommended_route": "fraud_investigation",
                    "reasons": reasons,
                    "fraud_score": state.get("fraud_result", {}).get("score"),
                },
                "workflow_status": "review_required",
            }
        if decision["decision"] in {"fraud_confirmed", "not_fraud"}:
            raise ValueError("Fraud decisions are only valid for fraud-investigation cases.")
        if decision["decision"] == "approve":
            policy = state.get("policy_result")
            if not policy or policy.get("status") != "succeeded" or not policy.get("eligible"):
                reasons = [
                    *state.get("route_reasons", []),
                    "Approval was blocked because policy eligibility is not confirmed.",
                ]
                error = _workflow_error(
                    "apply_review_decision",
                    "policy_eligibility_not_confirmed",
                )
                return {
                    "route": "manual_review",
                    "route_reasons": reasons,
                    "review_request": {
                        "claim_id": state["claim_id"],
                        "recommended_route": "manual_review",
                        "reasons": reasons,
                        "fraud_score": state.get("fraud_result", {}).get("score"),
                    },
                    "workflow_status": "review_required",
                    "errors": [error],
                }
            if not _settlement_inputs_available(state):
                reasons = [
                    *state.get("route_reasons", []),
                    (
                        "Approval was blocked because required policy or estimate "
                        "inputs are unavailable."
                    ),
                ]
                error = _workflow_error(
                    "apply_review_decision",
                    "settlement_inputs_unavailable",
                )
                return {
                    "route": "manual_review",
                    "route_reasons": reasons,
                    "review_request": {
                        "claim_id": state["claim_id"],
                        "recommended_route": "manual_review",
                        "reasons": reasons,
                        "fraud_score": state.get("fraud_result", {}).get("score"),
                    },
                    "workflow_status": "review_required",
                    "errors": [error],
                }
            return {"route": "reviewer_approved", "workflow_status": "running"}
        if decision["decision"] == "request_more_evidence":
            return {"workflow_status": "needs_input"}
        return {"workflow_status": "closed"}

    async def settlement_calculation(state: ClaimState) -> dict[str, object]:
        if not _settlement_inputs_available(state):
            return {
                "workflow_status": "failed",
                "settlement_result": {
                    "status": "failed",
                    "error": "Policy and estimate results are required for settlement.",
                },
                "errors": [
                    _workflow_error(
                        "settlement_calculation",
                        "settlement_inputs_unavailable",
                    )
                ],
            }
        policy = state["policy_result"]
        estimate = state["estimate_validation"]
        extraction = state.get("estimate_extraction") or {}
        review_decision = state.get("review_decision") or {}
        reported_basis = Decimal(str(estimate["reported_amount"]))
        override_raw = review_decision.get("approved_amount_override")
        zero_dep = bool(policy.get("zero_depreciation"))
        parts_depreciation = Decimal("0.00")
        settlement_notes: str | None = None
        if override_raw is not None:
            approved_basis = min(reported_basis, Decimal(str(override_raw)))
            settlement_notes = "Approved repair basis manually adjusted by claims officer."
        elif not zero_dep:
            parts_depreciation, depreciation_note = _calculate_parts_depreciation(
                state=state,
                extraction=extraction,
                reported_basis=reported_basis,
            )
            approved_basis = max(Decimal("0.00"), reported_basis - parts_depreciation)
            settlement_notes = depreciation_note
        else:
            approved_basis = reported_basis
            if any(
                isinstance(item, dict) and item.get("category") == "part"
                for item in extraction.get("line_items", [])
            ):
                settlement_notes = (
                    "Zero-depreciation cover applied; no parts depreciation deducted."
                )

        approved_amount = min(
            approved_basis,
            Decimal(str(policy["coverage_limit"])),
        )
        payout = max(Decimal("0.00"), approved_amount - Decimal(str(policy["deductible"])))
        rule_version = (
            "settlement-v2"
            if (override_raw is not None or parts_depreciation > 0 or zero_dep)
            else "demo-settlement-v1"
        )
        settlement_result: dict[str, object] = {
            "status": "succeeded",
            "expected_cost": estimate["expected_amount"],
            "reported_amount": float(reported_basis),
            "approved_amount": float(approved_amount),
            "coverage_limit": policy["coverage_limit"],
            "deductible": policy["deductible"],
            "recommended_payout": float(payout),
            "currency": "INR",
            "rule_version": rule_version,
            "parts_depreciation": float(parts_depreciation),
            "zero_depreciation_applied": zero_dep,
        }
        if override_raw is not None:
            settlement_result["approved_amount_override"] = float(approved_basis)
        if settlement_notes:
            settlement_result["settlement_notes"] = settlement_notes
        return {
            "settlement_result": settlement_result,
            "workflow_status": "completed",
        }

    builder = StateGraph(ClaimState)
    builder.add_node("validate_submission", validate_submission)
    builder.add_node("claim_intake", claim_intake)
    builder.add_node("policy_verification", policy_verification)
    builder.add_node("damage_assessment", damage_assessment)
    builder.add_node("estimate_extraction", estimate_extraction)
    if market_research_enabled:
        builder.add_node("market_repair_estimation", market_repair_estimation)
    builder.add_node("claim_history", claim_history)
    builder.add_node("estimate_validation", estimate_validation)
    builder.add_node("fraud_analysis", fraud_analysis)
    builder.add_node("fraud_scoring", fraud_scoring)
    builder.add_node("route_claim", route_claim)
    builder.add_node("human_review", human_review)
    builder.add_node("apply_review_decision", apply_review_decision)
    builder.add_node("settlement_calculation", settlement_calculation)

    builder.add_edge(START, "validate_submission")
    builder.add_conditional_edges(
        "validate_submission",
        lambda state: "review" if state["workflow_status"] == "review_required" else "continue",
        {"review": "human_review", "continue": "claim_intake"},
    )
    for node in (
        "policy_verification",
        "damage_assessment",
        "estimate_extraction",
        "claim_history",
    ):
        builder.add_edge("claim_intake", node)
    estimate_prerequisites = [
        "policy_verification",
        "damage_assessment",
        "estimate_extraction",
        "claim_history",
    ]
    if market_research_enabled:
        builder.add_edge(
            ["policy_verification", "damage_assessment", "estimate_extraction"],
            "market_repair_estimation",
        )
        estimate_prerequisites.append("market_repair_estimation")
    builder.add_edge(estimate_prerequisites, "estimate_validation")
    builder.add_edge("estimate_validation", "fraud_analysis")
    builder.add_edge("fraud_analysis", "fraud_scoring")
    builder.add_edge("fraud_scoring", "route_claim")
    builder.add_conditional_edges(
        "route_claim",
        lambda state: "settle" if state["route"] == "auto_approve" else "review",
        {"settle": "settlement_calculation", "review": "human_review"},
    )
    builder.add_edge("human_review", "apply_review_decision")
    builder.add_conditional_edges(
        "apply_review_decision",
        lambda state: (
            "settle"
            if state["workflow_status"] == "running"
            else "review"
            if (
                state["workflow_status"] == "review_required"
                and state.get("route")
                in {"fraud_investigation", "fraud_cleared_review", "manual_review"}
            )
            else "stop"
        ),
        {
            "settle": "settlement_calculation",
            "review": "human_review",
            "stop": END,
        },
    )
    builder.add_edge("settlement_calculation", END)
    return builder.compile(checkpointer=checkpointer)


async def _run_agent(
    node: str,
    result_key: str,
    operation: AgentOperation,
    state: ClaimState,
    *,
    trace_enabled: bool = False,
    model: str = "mock",
    prompt_version: str | None = None,
    execution_recorder: ExecutionRecorder | None = None,
) -> dict[str, object]:
    trace_agent_event(
        enabled=trace_enabled,
        agent=node,
        model=model,
        event="input",
        payload=state,
    )
    started_at = datetime.now(UTC)
    timer_started = perf_counter()
    try:
        result = await operation(state)
    except AgentExecutionError as error:
        await _record_agent_execution(
            execution_recorder,
            state,
            node=node,
            model=model,
            prompt_version=prompt_version,
            started_at=started_at,
            latency_ms=round((perf_counter() - timer_started) * 1000),
            status="failed",
            error_code=error.code,
            retryable=error.retryable,
        )
        update = {
            result_key: {"status": "failed", "error": str(error)},
            "errors": [
                _workflow_error(
                    node,
                    error.code,
                    message=str(error),
                    retryable=error.retryable,
                )
            ],
        }
        trace_agent_event(
            enabled=trace_enabled,
            agent=node,
            model=model,
            event="output",
            payload=update[result_key],
        )
        return update
    except Exception:
        await _record_agent_execution(
            execution_recorder,
            state,
            node=node,
            model=model,
            prompt_version=prompt_version,
            started_at=started_at,
            latency_ms=round((perf_counter() - timer_started) * 1000),
            status="failed",
            error_code="unhandled_agent_error",
            retryable=False,
        )
        raise
    if result["status"] == "failed":
        message = result.get("error", "Agent reported a failure.")
        error_code = "agent_reported_failure"
        update = {
            result_key: result,
            "errors": [
                _workflow_error(
                    node,
                    "agent_reported_failure",
                    message=message,
                )
            ],
        }
    else:
        error_code = None
        update = {result_key: result}
    await _record_agent_execution(
        execution_recorder,
        state,
        node=node,
        model=model,
        prompt_version=prompt_version,
        started_at=started_at,
        latency_ms=round((perf_counter() - timer_started) * 1000),
        status=result["status"],
        error_code=error_code,
        retryable=False if error_code else None,
    )
    trace_agent_event(
        enabled=trace_enabled,
        agent=node,
        model=model,
        event="output",
        payload=update[result_key],
    )
    return update


async def _record_agent_execution(
    recorder: ExecutionRecorder | None,
    state: ClaimState,
    *,
    node: str,
    model: str,
    prompt_version: str | None,
    started_at: datetime,
    latency_ms: int,
    status: str,
    error_code: str | None,
    retryable: bool | None,
) -> None:
    if recorder is None:
        return
    completed_at = datetime.now(UTC)
    await recorder(
        {
            "workflow_run_id": state["workflow_run_id"],
            "node_name": node,
            "agent_name": node,
            "model_name": model,
            "prompt_version": prompt_version,
            "status": status,
            "attempt_number": 1,
            "latency_ms": latency_ms,
            "error_code": error_code,
            "retryable": retryable,
            "started_at": started_at,
            "completed_at": completed_at,
        }
    )


def _workflow_error(
    node: str,
    code: str,
    *,
    message: str | None = None,
    retryable: bool = False,
) -> WorkflowError:
    return {
        "node": node,
        "code": code,
        "message": message or code.replace("_", " "),
        "retryable": retryable,
    }


def _risk_score_unavailable_reason(state: ClaimState) -> str:
    required_results = (
        (state.get("policy_result"), "policy verification"),
        (state.get("damage_result"), "damage assessment"),
        (state.get("claim_history"), "claim-history retrieval"),
        (state.get("fraud_analysis"), "anomaly analysis"),
    )
    missing = [
        label
        for result, label in required_results
        if not isinstance(result, dict) or result.get("status") != "succeeded"
    ]
    if missing:
        return (
            "Fraud risk score unavailable because required signals are incomplete: "
            + ", ".join(missing)
            + "."
        )
    return "Fraud risk score could not be calculated; see workflow errors for details."


def _document_vehicle_conflict(
    state: ClaimState,
    extraction: dict[str, object] | None,
) -> dict[str, str | list[str]] | None:
    document_vehicle = (extraction or {}).get("document_vehicle")
    if not isinstance(document_vehicle, dict):
        return None

    insured_vehicle: dict[str, object] = {
        "make": state.get("vehicle_make"),
        "model": state.get("vehicle_model"),
        "year": state.get("vehicle_year"),
        "registration": state.get("vehicle_registration"),
    }
    mismatched_fields: list[str] = []
    for field in ("make", "model", "year", "registration"):
        document_value = document_vehicle.get(field)
        insured_value = insured_vehicle.get(field)
        if document_value is None or insured_value is None:
            continue
        if field == "make":
            document_key = _normalize_vehicle_make(document_value)
            insured_key = _normalize_vehicle_make(insured_value)
            is_match = document_key == insured_key
        elif field == "model":
            is_match = _vehicle_model_matches(document_value, insured_value)
            document_key = _normalize_vehicle_value(document_value)
            insured_key = _normalize_vehicle_value(insured_value)
        else:
            document_key = _normalize_vehicle_value(document_value)
            insured_key = _normalize_vehicle_value(insured_value)
            is_match = document_key == insured_key
        if document_key and insured_key and not is_match:
            mismatched_fields.append(field)

    if not mismatched_fields:
        return None
    include_reg = "registration" in mismatched_fields
    document_label = _format_vehicle(document_vehicle, include_registration=include_reg)
    insured_label = _format_vehicle(insured_vehicle, include_registration=include_reg)
    return {
        "document_vehicle": document_label,
        "insured_vehicle": insured_label,
        "mismatched_fields": mismatched_fields,
    }


def _timeline_conflicts(
    state: ClaimState,
    extraction: dict[str, object] | None,
) -> list[dict[str, str]]:
    if not isinstance(extraction, dict):
        return []
    incident_raw = state.get("incident_at")
    if not isinstance(incident_raw, str) or len(incident_raw) < 10:
        return []
    try:
        claim_incident_date = date.fromisoformat(incident_raw[:10])
    except ValueError:
        return []

    conflicts: list[dict[str, str]] = []
    estimate_date_raw = extraction.get("estimate_date")
    if isinstance(estimate_date_raw, str) and len(estimate_date_raw) >= 10:
        try:
            estimate_date = date.fromisoformat(estimate_date_raw[:10])
        except ValueError:
            estimate_date = None
        if estimate_date is not None and estimate_date < claim_incident_date:
            conflicts.append(
                {
                    "code": "estimate_predates_incident",
                    "message": (
                        f"Garage estimate date ({estimate_date.isoformat()}) precedes the "
                        f"reported incident date ({claim_incident_date.isoformat()})."
                    ),
                }
            )
    doc_incident_raw = extraction.get("document_incident_date")
    if isinstance(doc_incident_raw, str) and len(doc_incident_raw) >= 10:
        try:
            doc_incident_date = date.fromisoformat(doc_incident_raw[:10])
        except ValueError:
            doc_incident_date = None
        if doc_incident_date is not None and doc_incident_date != claim_incident_date:
            conflicts.append(
                {
                    "code": "document_incident_date_mismatch",
                    "message": (
                        f"Estimate lists incident date {doc_incident_date.isoformat()}, "
                        f"while the claim reports {claim_incident_date.isoformat()}."
                    ),
                }
            )
    return conflicts


def _vehicle_class_conflict(state: ClaimState) -> dict[str, str] | None:
    damage = state.get("damage_result")
    if not isinstance(damage, dict) or damage.get("status") != "succeeded":
        return None
    observed = damage.get("observed_vehicle_class")
    if not isinstance(observed, str) or not observed or observed == "unknown":
        return None
    expected = expected_vehicle_class(state.get("vehicle_make"), state.get("vehicle_model"))
    if expected is None or observed == expected:
        return None
    suv_classes = {"compact_suv", "suv"}
    if observed in suv_classes and expected in suv_classes:
        return None
    return {
        "observed_vehicle_class": observed,
        "expected_vehicle_class": expected,
    }


def _calculate_parts_depreciation(
    *,
    state: ClaimState,
    extraction: dict[str, object],
    reported_basis: Decimal,
) -> tuple[Decimal, str | None]:
    line_items = extraction.get("line_items") or []
    part_total = sum(
        (
            max(Decimal("0.00"), Decimal(str(item.get("line_total", 0) or 0)))
            for item in line_items
            if isinstance(item, dict) and item.get("category") == "part"
        ),
        Decimal("0.00"),
    )
    if part_total <= 0:
        return Decimal("0.00"), None
    part_total = min(part_total, reported_basis)
    ref_year = datetime.now(UTC).year
    incident_raw = state.get("incident_at")
    if isinstance(incident_raw, str) and len(incident_raw) >= 10:
        try:
            ref_year = date.fromisoformat(incident_raw[:10]).year
        except ValueError:
            pass
    vehicle_year = state.get("vehicle_year")
    age_years = max(0, ref_year - int(vehicle_year)) if isinstance(vehicle_year, int) else 1
    if age_years == 0:
        return Decimal("0.00"), "Current-year vehicle: no parts depreciation deducted."
    rate = min(Decimal("0.50"), Decimal("0.10") * Decimal(age_years))
    deduction = (part_total * rate).quantize(Decimal("0.01"))
    percent = int(rate * Decimal("100"))
    return (
        deduction,
        f"Applied {percent}% age-based depreciation on parts (labor, paint, and tax exempt).",
    )


def _format_vehicle(
    vehicle: dict[str, object],
    *,
    include_registration: bool = False,
) -> str:
    values = [
        vehicle.get("year"),
        vehicle.get("make"),
        vehicle.get("model"),
    ]
    base = " ".join(
        str(value).strip()
        for value in values
        if value is not None and str(value).strip()
    )
    if include_registration and vehicle.get("registration"):
        reg = str(vehicle["registration"]).strip()
        if reg:
            return f"{base} ({reg})" if base else reg
    return base


_VEHICLE_TRIM_FUEL_TOKENS = frozenset(
    {
        "petrol",
        "diesel",
        "cng",
        "ev",
        "hybrid",
        "mt",
        "at",
        "amt",
        "cvt",
        "dct",
        "dca",
        "ivt",
        "xe",
        "xm",
        "xms",
        "xt",
        "xta",
        "xz",
        "xza",
        "xzo",
        "xzplus",
        "fearless",
        "creative",
        "pure",
        "smart",
        "era",
        "magna",
        "sportz",
        "asta",
        "sigma",
        "delta",
        "zeta",
        "alpha",
        "lxi",
        "vxi",
        "zxi",
        "vdi",
        "zdi",
        "o",
        "dt",
        "plus",
    }
)


def _vehicle_model_matches(document_value: object, insured_value: object) -> bool:
    document_key = _normalize_vehicle_value(document_value)
    insured_key = _normalize_vehicle_value(insured_value)
    if not document_key or not insured_key:
        return True
    if document_key == insured_key:
        return True
    doc_tokens = [
        token for token in str(document_value).casefold().replace("+", " ").split()
    ]
    doc_norm_tokens = [_normalize_vehicle_value(token) for token in doc_tokens]
    doc_norm_tokens = [token for token in doc_norm_tokens if token]
    ins_norm_tokens = [
        _normalize_vehicle_value(token)
        for token in str(insured_value).casefold().replace("+", " ").split()
    ]
    ins_norm_tokens = [token for token in ins_norm_tokens if token]
    if (
        ins_norm_tokens
        and len(doc_norm_tokens) > len(ins_norm_tokens)
        and doc_norm_tokens[: len(ins_norm_tokens)] == ins_norm_tokens
    ):
        extra = doc_norm_tokens[len(ins_norm_tokens) :]
        if all(token in _VEHICLE_TRIM_FUEL_TOKENS or token.isdigit() for token in extra):
            return True
    return False


def _normalize_vehicle_make(value: object) -> str:
    normalized = _normalize_vehicle_value(value)
    return {
        "maruti": "marutisuzuki",
        "tatamotors": "tata",
    }.get(normalized, normalized)


def _normalize_vehicle_value(value: object) -> str:
    if not isinstance(value, (str, int)):
        return ""
    return "".join(character.casefold() for character in str(value) if character.isalnum())


def _partial_reference_overrun(
    estimate: dict[str, object],
    extraction: dict[str, object] | None,
) -> float | None:
    if estimate.get("comparison_status") != "incomplete":
        return None
    reported_amount = estimate.get("reported_amount")
    breakdown = estimate.get("cost_breakdown")
    if not isinstance(reported_amount, (int, float)) or not isinstance(breakdown, dict):
        return None

    known_scope_ceiling = 0.0
    for category, amounts in breakdown.items():
        if category in {"tax", "discount"} or not isinstance(amounts, dict):
            continue
        maximum = amounts.get("maximum")
        if isinstance(maximum, (int, float)):
            known_scope_ceiling += max(0.0, float(maximum))
    if known_scope_ceiling <= 0:
        return None

    tax_total = sum(
        max(0.0, float(item.get("line_total", 0.0)))
        for item in (extraction or {}).get("line_items", [])
        if isinstance(item, dict) and item.get("category") == "tax"
    )
    pre_tax_reported_amount = max(0.0, float(reported_amount) - tax_total)
    overrun = (pre_tax_reported_amount - known_scope_ceiling) / known_scope_ceiling * 100
    return round(min(100.0, max(0.0, overrun)), 2)


def _settlement_inputs_available(state: ClaimState) -> bool:
    policy = state.get("policy_result")
    estimate = state.get("estimate_validation")
    return bool(
        policy
        and policy["status"] == "succeeded"
        and policy.get("eligible") is True
        and estimate
        and estimate["status"] == "succeeded"
        and estimate.get("reported_amount") is not None
    )

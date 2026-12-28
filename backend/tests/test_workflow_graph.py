import asyncio
from decimal import Decimal

from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from app.workflow.agents import AgentExecutionError, MockClaimAgents
from app.workflow.graph import _risk_score_unavailable_reason, build_claim_graph
from app.workflow.repair_costs import RepairCostCatalog, RepairPriceReference
from app.workflow.schemas import ClaimWorkflowInput
from app.workflow.service import _build_assessment_summary


def _workflow_input(
    *,
    evidence_refs: list[dict[str, int | str]] | None = None,
    reported_repair_amount: float = 15_000,
) -> dict:
    request = ClaimWorkflowInput.model_validate(
        {
            "claim_id": 41,
            "customer_id": 7,
            "policy_number": "pol001",
            "description": "A road collision damaged the front bumper.",
            "evidence_refs": evidence_refs
            if evidence_refs is not None
            else [
                {"evidence_id": 101, "kind": "image"},
                {"evidence_id": 102, "kind": "garage_estimate"},
            ],
            "reported_repair_amount": reported_repair_amount,
        }
    )
    return request.to_state("run-41", "thread-41")


def _config() -> dict:
    return {"configurable": {"thread_id": "thread-41"}}


def test_risk_score_reason_identifies_failed_signal_not_estimate_gap() -> None:
    reason = _risk_score_unavailable_reason(
        {
            "policy_result": {"status": "failed"},
            "damage_result": {"status": "succeeded"},
            "claim_history": {"status": "succeeded"},
            "fraud_analysis": {"status": "succeeded"},
            "estimate_validation": {"status": "succeeded", "comparison_status": "incomplete"},
        }
    )

    assert reason == (
        "Fraud risk score unavailable because required signals are incomplete: "
        "policy verification."
    )


def test_low_risk_workflow_runs_parallel_analysis_and_settlement() -> None:
    graph = build_claim_graph(MockClaimAgents(), MemorySaver())

    result = asyncio.run(graph.ainvoke(_workflow_input(), config=_config()))

    assert result["workflow_status"] == "completed"
    assert result["route"] == "auto_approve"
    assert result["estimate_validation"]["expected_amount"] == 15_000
    assert result["settlement_result"]["recommended_payout"] == 14_000
    assert result["policy_result"]["status"] == "succeeded"
    assert result["damage_result"]["status"] == "succeeded"
    assert result["estimate_extraction"]["status"] == "succeeded"
    assert result["claim_history"]["status"] == "succeeded"
    assert result["estimate_validation"]["summary_status"] == "succeeded"


def test_web_market_range_is_advisory_and_cannot_trigger_fraud_by_cost_alone() -> None:
    class MarketEstimator:
        model = "test-market-model"
        prompt_version = "test"

        async def estimate_market_repair_cost(self, state):
            return {
                "status": "succeeded",
                "expected_min": 20_000.0,
                "expected_max": 30_000.0,
                "evidence_coverage": 1.0,
                "part_keys": ["BUMPER"],
                "cost_breakdown": {
                    "parts": {"minimum": 15_000.0, "maximum": 22_000.0},
                    "labor": {"minimum": 2_000.0, "maximum": 3_000.0},
                    "paint": {"minimum": 2_000.0, "maximum": 3_000.0},
                    "tax": {"minimum": 1_000.0, "maximum": 2_000.0},
                },
                "source_ids": ["BUMPER-1", "labor-1", "paint-1", "tax-1"],
                "sources": [
                    {
                        "source_id": "BUMPER-1",
                        "scope": "BUMPER",
                        "title": "Bumper price",
                        "url": "https://example.test/bumper",
                        "query": "bumper",
                        "excerpt": "Example market listing.",
                        "retrieved_at": "2026-11-24T00:00:00+00:00",
                        "published_date": None,
                    }
                ],
                "notes": "Approximate market research.",
            }

        async def aclose(self):
            return None

    graph = build_claim_graph(
        MockClaimAgents(market_repair_estimator_adapter=MarketEstimator()),
        MemorySaver(),
        market_research_enabled=True,
    )
    result = asyncio.run(
        graph.ainvoke(
            _workflow_input(reported_repair_amount=100_000),
            config=_config(),
        )
    )

    assert result["estimate_validation"]["comparison_status"] == "market_range"
    assert result["estimate_validation"]["market_range_position"] == "above"
    assert result["fraud_result"]["score"] < 30
    assert result["route"] == "manual_review"
    assert result["workflow_status"] == "review_required"


def test_complete_in_range_market_comparison_can_auto_approve() -> None:
    class MarketEstimator:
        model = "test-market-model"
        prompt_version = "test"

        async def estimate_market_repair_cost(self, state):
            return {
                "status": "succeeded",
                "expected_min": 20_000.0,
                "expected_max": 30_000.0,
                "evidence_coverage": 1.0,
                "uncovered_scopes": [],
                "sources": [{"source_id": "BUMPER-1"}],
            }

        async def aclose(self):
            return None

    graph = build_claim_graph(
        MockClaimAgents(market_repair_estimator_adapter=MarketEstimator()),
        MemorySaver(),
        market_research_enabled=True,
    )
    result = asyncio.run(
        graph.ainvoke(
            _workflow_input(reported_repair_amount=25_000),
            config=_config(),
        )
    )

    assert result["estimate_validation"]["comparison_status"] == "market_range"
    assert result["estimate_validation"]["market_range_position"] == "within"
    assert result["route"] == "auto_approve"
    assert result["workflow_status"] == "completed"
    assert result["settlement_result"]["recommended_payout"] == 24_000


def test_staff_summary_contains_per_line_reference_comparisons() -> None:
    async def load_catalog() -> RepairCostCatalog:
        return RepairCostCatalog(
            prices={},
            version="baleno-kb-v1",
            references=(
                RepairPriceReference(
                    reference_key="baleno-bumper-oem",
                    scope_type="part",
                    scope_key="BUMPER",
                    make="Maruti Suzuki",
                    model="Baleno",
                    model_year=2021,
                    vehicle_class=None,
                    price_basis="oem",
                    minimum_amount=Decimal("15000"),
                    maximum_amount=Decimal("20000"),
                    currency="INR",
                    region="IN",
                    unit="each",
                    source_title="Bumper reference",
                    source_url="https://example.test/baleno-bumper",
                    source_observed_at=None,
                    fixture_version="baleno-kb-v1",
                ),
            ),
        )

    class EstimateExtractor:
        async def estimate_extraction(self, state):
            return {
                "status": "succeeded",
                "reported_amount": 18_000.0,
                "manual_reported_amount": 18_000.0,
                "currency": "INR",
                "extraction_method": "pdf_vision_llm",
                "confidence": 0.95,
                "line_items": [
                    {
                        "description": "Front bumper replacement",
                        "category": "part",
                        "normalized_part_key": "BUMPER",
                        "quantity": 1.0,
                        "unit_amount": 18_000.0,
                        "line_total": 18_000.0,
                        "confidence": 0.95,
                        "source_page": 1,
                    }
                ],
            }

    graph = build_claim_graph(
        MockClaimAgents(estimate_extraction_adapter=EstimateExtractor()),
        MemorySaver(),
        repair_cost_loader=load_catalog,
        market_research_enabled=True,
    )
    state = _workflow_input(reported_repair_amount=18_000)
    state.update(
        {
            "vehicle_make": "Maruti Suzuki",
            "vehicle_model": "Baleno",
            "vehicle_year": 2021,
        }
    )
    result = asyncio.run(graph.ainvoke(state, config=_config()))

    comparison = result["estimate_validation"]["line_comparisons"][0]
    assert comparison["description"] == "Front bumper replacement"
    assert comparison["status"] == "within"
    assert comparison["expected_min"] == 15_000
    assert comparison["expected_max"] == 20_000
    assert result["route"] == "auto_approve"


def test_policy_ineligibility_blocks_reviewer_approval_and_settlement() -> None:
    class IneligiblePolicyAgent(MockClaimAgents):
        async def policy_verification(self, state):
            return {
                "status": "succeeded",
                "eligible": False,
                "coverage_type": "third_party",
                "coverage_limit": 500_000.0,
                "deductible": 1_000.0,
                "behavior_flags": ["own_damage_coverage_unconfirmed"],
            }

    graph = build_claim_graph(IneligiblePolicyAgent(), MemorySaver())

    async def exercise() -> dict:
        await graph.ainvoke(_workflow_input(), config=_config())
        return await graph.ainvoke(
            Command(
                resume={
                    "decision": "approve",
                    "reason": "Attempt to approve an ineligible policy.",
                    "reviewer_id": "reviewer-1",
                    "reviewer_role": "claims_officer",
                }
            ),
            config=_config(),
        )

    result = asyncio.run(exercise())

    assert result["route"] == "manual_review"
    assert result["workflow_status"] == "review_required"
    assert result.get("settlement_result") is None
    assert any(error["code"] == "policy_eligibility_not_confirmed" for error in result["errors"])


def test_independent_estimate_conflicts_raise_risk_and_recommend_referral() -> None:
    class PartialMarketEstimator:
        model = "test-market-model"
        prompt_version = "test"

        async def estimate_market_repair_cost(self, state):
            return {
                "status": "succeeded",
                "expected_min": None,
                "expected_max": None,
                "evidence_coverage": 0.8,
                "cost_breakdown": {
                    "parts": {"minimum": 20_000.0, "maximum": 40_000.0},
                    "labor": {"minimum": 2_000.0, "maximum": 10_000.0},
                    "paint": {"minimum": 2_000.0, "maximum": 10_000.0},
                },
                "sources": [
                    {
                        "source_id": "bumper-1",
                        "scope": "BUMPER",
                        "title": "Bumper price",
                        "url": "https://example.test/bumper",
                        "query": "bumper",
                        "excerpt": "Example market listing.",
                        "retrieved_at": "2026-11-24T00:00:00+00:00",
                        "published_date": None,
                    }
                ],
                "uncovered_scopes": ["part:unmapped"],
            }

        async def aclose(self):
            return None

    class ConflictingEstimateExtractor:
        async def estimate_extraction(self, state):
            return {
                "status": "succeeded",
                "reported_amount": 100_000.0,
                "manual_reported_amount": 100_000.0,
                "currency": "INR",
                "extraction_method": "pdf_vision_llm",
                "confidence": 1.0,
                "document_vehicle": {"make": "Tata", "model": "Nexon", "year": 2022},
                "line_items": [
                    {
                        "description": "Front bumper replacement",
                        "category": "part",
                        "normalized_part_key": "BUMPER",
                        "line_total": 18_500.0,
                        "source_page": 1,
                    },
                    {
                        "description": "Fog lamp replacement",
                        "category": "part",
                        "normalized_part_key": "FOG_LAMP",
                        "line_total": 3_500.0,
                        "source_page": 1,
                    },
                    {
                        "description": "Rear tail lamp replacement",
                        "category": "part",
                        "normalized_part_key": "TAILLIGHT",
                        "line_total": 12_000.0,
                        "source_page": 1,
                    },
                    {
                        "description": "Engine overhaul components",
                        "category": "other",
                        "normalized_part_key": None,
                        "line_total": 55_000.0,
                        "source_page": 1,
                    },
                ],
            }

        async def aclose(self):
            return None

    agents = MockClaimAgents(
        market_repair_estimator_adapter=PartialMarketEstimator(),
        estimate_extraction_adapter=ConflictingEstimateExtractor(),
    )
    graph = build_claim_graph(agents, MemorySaver(), market_research_enabled=True)
    initial_state = _workflow_input(reported_repair_amount=100_000)
    initial_state.update(
        vehicle_make="Maruti Suzuki",
        vehicle_model="Baleno",
        vehicle_year=2021,
    )
    result = asyncio.run(graph.ainvoke(initial_state, config=_config()))

    assert result["estimate_validation"]["document_vehicle_conflict"] == {
        "document_vehicle": "2022 Tata Nexon",
        "insured_vehicle": "2021 Maruti Suzuki Baleno",
        "mismatched_fields": ["make", "model", "year"],
    }
    assert result["estimate_validation"]["partial_reference_overrun"] >= 50
    assert result["fraud_result"]["score"] >= 80
    assert result["fraud_result"]["category"] == "high"
    assert "estimate_vehicle_mismatch" in result["fraud_result"]["evidence_risk_signals"]
    assert "estimate_line_items_do_not_reconcile" in result["fraud_result"]["evidence_risk_signals"]
    assert result["route"] == "manual_review"
    assert any("fraud investigation" in reason for reason in result["route_reasons"])
    staff_summary = _build_assessment_summary(result)
    assert staff_summary["ai_recommendation"] == "consider_fraud_referral"
    assert (
        staff_summary["estimate"]["document_vehicle_conflict"]["document_vehicle"]
        == "2022 Tata Nexon"
    )
    assert "estimate_vehicle_mismatch" in staff_summary["fraud"]["evidence_risk_signals"]

    class HighAmountMatchingEstimateExtractor:
        async def estimate_extraction(self, state):
            return {
                "status": "succeeded",
                "reported_amount": 100_000.0,
                "manual_reported_amount": 100_000.0,
                "currency": "INR",
                "extraction_method": "pdf_vision_llm",
                "confidence": 1.0,
                "line_items": [
                    {
                        "description": "Front bumper replacement",
                        "category": "part",
                        "normalized_part_key": "BUMPER",
                        "line_total": 100_000.0,
                        "source_page": 1,
                    }
                ],
            }

        async def aclose(self):
            return None

    price_only_graph = build_claim_graph(
        MockClaimAgents(
            market_repair_estimator_adapter=PartialMarketEstimator(),
            estimate_extraction_adapter=HighAmountMatchingEstimateExtractor(),
        ),
        MemorySaver(),
        market_research_enabled=True,
    )
    price_only_result = asyncio.run(
        price_only_graph.ainvoke(
            _workflow_input(reported_repair_amount=100_000),
            config=_config(),
        )
    )
    assert price_only_result["fraud_result"]["score"] < 30
    assert price_only_result["fraud_result"]["evidence_risk_signals"] == [
        "estimate_far_above_partial_reference_range"
    ]


def test_market_failure_does_not_mark_matching_garage_parts_unmatched() -> None:
    class FailedMarketEstimator:
        model = "test-market-model"
        prompt_version = "test"

        async def estimate_market_repair_cost(self, state):
            return {
                "status": "failed",
                "error": "A complete sourced market estimate could not be produced.",
            }

        async def aclose(self):
            return None

    class MatchingEstimateExtractor:
        async def estimate_extraction(self, state):
            return {
                "status": "succeeded",
                "reported_amount": 64_310.0,
                "manual_reported_amount": 64_310.0,
                "currency": "INR",
                "extraction_method": "pdf_vision_llm",
                "confidence": 1.0,
                "line_items": [
                    {
                        "description": "Bumper replacement",
                        "category": "part",
                        "normalized_part_key": "BUMPER",
                        "quantity": 1,
                        "unit_amount": 8500,
                        "line_total": 8500,
                        "confidence": 1,
                        "source_page": 1,
                    },
                ],
            }

        async def aclose(self):
            return None

    agents = MockClaimAgents(
        market_repair_estimator_adapter=FailedMarketEstimator(),
        estimate_extraction_adapter=MatchingEstimateExtractor(),
    )
    graph = build_claim_graph(agents, MemorySaver(), market_research_enabled=True)
    result = asyncio.run(
        graph.ainvoke(
            _workflow_input(reported_repair_amount=64_310),
            config=_config(),
        )
    )

    estimate = result["estimate_validation"]
    assert estimate["comparison_status"] == "incomplete"
    assert estimate["unmatched_parts"] == []
    assert estimate["unmatched_estimate_lines"] == []
    assert "market estimate" in estimate["summary"].lower()
    assert result["route"] == "manual_review"


def test_market_range_keeps_image_mismatch_separate_from_cost_coverage() -> None:
    class MarketEstimator:
        model = "test-market-model"
        prompt_version = "test"

        async def estimate_market_repair_cost(self, state):
            assert (
                state["estimate_extraction"]["line_items"][1]["normalized_part_key"] == "FOG_LAMP"
            )
            return {
                "status": "succeeded",
                "expected_min": 20_000.0,
                "expected_max": 30_000.0,
                "evidence_coverage": 1.0,
                "part_keys": ["BUMPER", "FOG_LAMP"],
                "cost_breakdown": {},
                "sources": [
                    {
                        "source_id": f"{scope}-1",
                        "scope": scope,
                        "title": f"{scope} price",
                        "url": f"https://example.test/{scope}",
                        "query": scope,
                        "excerpt": "Example market listing.",
                        "retrieved_at": "2026-11-24T00:00:00+00:00",
                        "published_date": None,
                    }
                    for scope in ("BUMPER", "FOG_LAMP", "labor", "paint", "tax")
                ],
            }

        async def aclose(self):
            return None

    class EstimateExtractor:
        async def estimate_extraction(self, state):
            return {
                "status": "succeeded",
                "reported_amount": 17_500.0,
                "manual_reported_amount": 17_500.0,
                "currency": "INR",
                "extraction_method": "pdf_vision_llm",
                "confidence": 0.98,
                "line_items": [
                    {
                        "description": "Bumper replacement",
                        "category": "part",
                        "normalized_part_key": "BUMPER",
                        "quantity": 1.0,
                        "unit_amount": 15_000.0,
                        "line_total": 15_000.0,
                        "confidence": 0.98,
                        "source_page": 1,
                    },
                    {
                        "description": "Fog lamp replacement",
                        "category": "part",
                        "normalized_part_key": "FOG_LAMP",
                        "quantity": 1.0,
                        "unit_amount": 2_500.0,
                        "line_total": 2_500.0,
                        "confidence": 0.98,
                        "source_page": 1,
                    },
                ],
            }

        async def aclose(self):
            return None

    class UnusedSummaryAgent:
        model = "test-summary-model"

        async def summarize_estimate_validation(self, state):
            raise AssertionError("Incomplete comparisons use their deterministic explanation.")

        async def aclose(self):
            return None

    agents = MockClaimAgents(
        market_repair_estimator_adapter=MarketEstimator(),
        estimate_extraction_adapter=EstimateExtractor(),
        estimate_validation_adapter=UnusedSummaryAgent(),
    )
    graph = build_claim_graph(agents, MemorySaver(), market_research_enabled=True)

    result = asyncio.run(
        graph.ainvoke(
            _workflow_input(reported_repair_amount=17_500),
            config=_config(),
        )
    )

    estimate = result["estimate_validation"]
    assert estimate["status"] == "succeeded"
    assert estimate["comparison_status"] == "market_range"
    assert estimate["expected_min"] == 20_000
    assert estimate["unmatched_estimate_lines"] == []
    assert estimate["estimate_parts_not_image_confirmed"] == ["FOG_LAMP"]
    assert "FOG_LAMP" not in estimate["uncovered_market_scopes"]
    assert estimate["summary_status"] == "succeeded"
    assert result["route"] == "manual_review"


def test_workflow_execution_recorder_captures_agent_metadata_only() -> None:
    entries: list[dict[str, object]] = []

    async def record_execution(entry: dict[str, object]) -> None:
        entries.append(entry)

    graph = build_claim_graph(
        MockClaimAgents(),
        MemorySaver(),
        execution_recorder=record_execution,
    )

    result = asyncio.run(graph.ainvoke(_workflow_input(), config=_config()))

    assert result["workflow_status"] == "completed"
    intake_entry = next(item for item in entries if item["node_name"] == "claim_intake")
    assert intake_entry["workflow_run_id"] == "run-41"
    assert intake_entry["model_name"] == "mock"
    assert intake_entry["status"] == "succeeded"
    assert isinstance(intake_entry["latency_ms"], int)
    assert "normalized_description" not in intake_entry
    assert any(item["node_name"] == "claim_history" for item in entries)
    assert any(item["node_name"] == "fraud_analysis" for item in entries)


def test_missing_evidence_is_recoverable_by_staff_without_running_agents() -> None:
    graph = build_claim_graph(MockClaimAgents(), MemorySaver())
    state = _workflow_input(evidence_refs=[])

    async def exercise() -> tuple[dict, dict]:
        paused = await graph.ainvoke(state, config=_config())
        requested = await graph.ainvoke(
            Command(
                resume={
                    "decision": "request_more_evidence",
                    "reason": "A vehicle image and garage estimate are required.",
                    "reviewer_id": "officer-1",
                    "reviewer_role": "claims_officer",
                }
            ),
            config=_config(),
        )
        return paused, requested

    paused, result = asyncio.run(exercise())

    assert paused["workflow_status"] == "review_required"
    assert result["workflow_status"] == "needs_input"
    assert result.get("settlement_result") is None
    assert paused["route"] == "manual_review"
    assert "policy_result" not in paused
    assert paused.get("__interrupt__")
    assert {error["code"] for error in paused["errors"]} == {
        "vehicle_image_required",
        "garage_estimate_required",
    }


def test_agent_failure_is_recorded_and_routed_to_review() -> None:
    class FailingPolicyAgent(MockClaimAgents):
        async def policy_verification(self, state):
            raise AgentExecutionError(
                "mock_policy_unavailable",
                "The mock policy service is unavailable.",
                retryable=True,
            )

    graph = build_claim_graph(FailingPolicyAgent(), MemorySaver())

    result = asyncio.run(graph.ainvoke(_workflow_input(), config=_config()))

    assert result["policy_result"]["status"] == "failed"
    assert result["workflow_status"] == "review_required"
    assert result["route"] == "manual_review"
    assert any(error["code"] == "mock_policy_unavailable" for error in result["errors"])


def test_intake_failure_falls_back_to_original_description_without_blocking() -> None:
    class FailedIntakeAgent(MockClaimAgents):
        async def claim_intake(self, state):
            return {"status": "failed", "error": "Intake output could not be normalized."}

    graph = build_claim_graph(FailedIntakeAgent(), MemorySaver())

    result = asyncio.run(graph.ainvoke(_workflow_input(), config=_config()))

    assert result["intake_result"]["status"] == "degraded"
    assert (
        result["intake_result"]["normalized_description"]
        == "A road collision damaged the front bumper."
    )
    assert result["route"] == "auto_approve"
    assert result["errors"] == []
    assert any(warning["node"] == "claim_intake" for warning in result["warnings"])
    assert any("original description was used" in reason for reason in result["route_reasons"])


def test_missing_demo_estimate_amount_routes_to_review_without_a_payout() -> None:
    graph = build_claim_graph(MockClaimAgents(), MemorySaver())
    state = _workflow_input()
    state["reported_repair_amount"] = None

    result = asyncio.run(graph.ainvoke(state, config=_config()))

    assert result["route"] == "manual_review"
    assert result.get("settlement_result") is None
    assert any(error["code"] == "reported_estimate_amount_missing" for error in result["errors"])


def test_estimate_with_unbenchmarked_charges_routes_to_review_without_total_variance() -> None:
    class MixedEstimateAgent(MockClaimAgents):
        async def estimate_extraction(self, state):
            return {
                "status": "succeeded",
                "reported_amount": 14_500.0,
                "manual_reported_amount": 14_500.0,
                "currency": "INR",
                "source_evidence_id": 102,
                "extraction_method": "pdf_vision_llm",
                "confidence": 0.95,
                "line_items": [
                    {
                        "description": "Bumper replacement",
                        "category": "part",
                        "normalized_part_key": "BUMPER",
                        "quantity": 1.0,
                        "unit_amount": 10_000.0,
                        "line_total": 10_000.0,
                        "confidence": 0.95,
                        "source_page": 1,
                    },
                    {
                        "description": "Bumper labor",
                        "category": "labor",
                        "normalized_part_key": "BUMPER",
                        "quantity": 1.0,
                        "unit_amount": 2_000.0,
                        "line_total": 2_000.0,
                        "confidence": 0.95,
                        "source_page": 1,
                    },
                    {
                        "description": "Fog lamp replacement",
                        "category": "part",
                        "normalized_part_key": None,
                        "quantity": 1.0,
                        "unit_amount": 2_500.0,
                        "line_total": 2_500.0,
                        "confidence": 0.95,
                        "source_page": 1,
                    },
                ],
            }

    graph = build_claim_graph(MixedEstimateAgent(), MemorySaver())

    result = asyncio.run(graph.ainvoke(_workflow_input(), config=_config()))

    estimate = result["estimate_validation"]
    assert estimate["comparison_status"] == "incomplete"
    assert estimate["expected_amount"] == 15_000
    assert estimate["reported_amount"] == 14_500
    assert estimate["variance_score"] is None
    assert estimate["unbenchmarked_categories"] == ["labor"]
    assert estimate["unmatched_estimate_lines"] == ["Fog lamp replacement"]
    assert result["fraud_result"]["status"] == "succeeded"
    assert "estimate_variance" not in result["fraud_result"]["components"]
    assert result["route"] == "manual_review"
    assert any(
        "no reference prices for labor charges" in reason
        and "unmapped estimate lines: Fog lamp replacement" in reason
        for reason in result["route_reasons"]
    )


def test_estimate_summary_is_deterministic_when_comparison_succeeds() -> None:
    graph = build_claim_graph(MockClaimAgents(), MemorySaver())

    result = asyncio.run(graph.ainvoke(_workflow_input(), config=_config()))

    assert result["estimate_validation"]["status"] == "succeeded"
    assert result["route"] == "auto_approve"
    assert result["estimate_validation"]["summary_status"] == "succeeded"
    assert "Garage estimate" in result["estimate_validation"]["summary"]


def test_low_confidence_estimate_extraction_forces_manual_review() -> None:
    class LowConfidenceEstimateAgent(MockClaimAgents):
        async def estimate_extraction(self, state):
            return {
                "status": "succeeded",
                "reported_amount": 15_000.0,
                "manual_reported_amount": state["reported_repair_amount"],
                "currency": "INR",
                "source_evidence_id": 102,
                "extraction_method": "pdf_vision_llm",
                "confidence": 0.5,
                "line_items": [
                    {
                        "description": "Bumper replacement",
                        "category": "part",
                        "normalized_part_key": "BUMPER",
                        "quantity": 1.0,
                        "unit_amount": 15_000.0,
                        "line_total": 15_000.0,
                        "confidence": 0.5,
                        "source_page": 1,
                    }
                ],
            }

    graph = build_claim_graph(LowConfidenceEstimateAgent(), MemorySaver())

    result = asyncio.run(graph.ainvoke(_workflow_input(), config=_config()))

    assert result["route"] == "manual_review"
    assert any(error["code"] == "estimate_extraction_low_confidence" for error in result["errors"])


def test_unreconciled_estimate_line_items_force_manual_review() -> None:
    class UnreconciledEstimateAgent(MockClaimAgents):
        async def estimate_extraction(self, state):
            return {
                "status": "succeeded",
                "reported_amount": 15_000.0,
                "currency": "INR",
                "source_evidence_id": 102,
                "extraction_method": "pdf_vision_llm",
                "confidence": 0.95,
                "line_items": [
                    {
                        "description": "Bumper replacement",
                        "category": "part",
                        "normalized_part_key": "BUMPER",
                        "quantity": 1.0,
                        "unit_amount": 10_000.0,
                        "line_total": 10_000.0,
                        "confidence": 0.95,
                        "source_page": 1,
                    }
                ],
            }

    graph = build_claim_graph(UnreconciledEstimateAgent(), MemorySaver())

    result = asyncio.run(graph.ainvoke(_workflow_input(), config=_config()))

    assert result["route"] == "manual_review"
    assert any(
        error["code"] == "estimate_line_items_do_not_reconcile" for error in result["errors"]
    )


def test_manual_amount_mismatch_with_document_total_forces_review() -> None:
    class DocumentTotalAgent(MockClaimAgents):
        async def estimate_extraction(self, state):
            return {
                "status": "succeeded",
                "reported_amount": 18_000.0,
                "manual_reported_amount": 15_000.0,
                "currency": "INR",
                "source_evidence_id": 102,
                "extraction_method": "pdf_vision_llm",
                "confidence": 0.95,
                "line_items": [
                    {
                        "description": "Bumper replacement",
                        "category": "part",
                        "normalized_part_key": "BUMPER",
                        "quantity": 1.0,
                        "unit_amount": 18_000.0,
                        "line_total": 18_000.0,
                        "confidence": 0.95,
                        "source_page": 1,
                    }
                ],
            }

    graph = build_claim_graph(DocumentTotalAgent(), MemorySaver())

    result = asyncio.run(graph.ainvoke(_workflow_input(), config=_config()))

    assert result["route"] == "manual_review"
    assert any(error["code"] == "manual_estimate_amount_mismatch" for error in result["errors"])


def test_medium_risk_interrupts_and_resume_uses_reviewer_decision() -> None:
    graph = build_claim_graph(
        MockClaimAgents(prior_claim_count=2, policy_behavior_flags=("recent_change",)),
        MemorySaver(),
    )

    async def exercise() -> tuple[dict, dict, dict]:
        paused = await graph.ainvoke(_workflow_input(), config=_config())
        completed = await graph.ainvoke(
            Command(
                resume={
                    "decision": "approve",
                    "reason": "Approved for the educational demo flow.",
                    "reviewer_id": "reviewer-1",
                }
            ),
            config=_config(),
        )
        return paused, completed

    paused, completed = asyncio.run(exercise())

    assert paused["workflow_status"] == "review_required"
    assert paused["route"] == "manual_review"
    assert paused["__interrupt__"][0].value["recommended_route"] == "manual_review"

    assert completed["workflow_status"] == "completed"
    assert completed["route"] == "reviewer_approved"
    assert completed["review_decision"]["reviewer_id"] == "reviewer-1"
    assert completed["settlement_result"]["status"] == "succeeded"


def test_high_risk_routes_to_claims_officer_for_triage() -> None:
    graph = build_claim_graph(
        MockClaimAgents(
            prior_claim_count=4,
            policy_behavior_flags=("recent_change",),
            anomaly_indicators=("duplicate_image", "metadata_mismatch"),
        ),
        MemorySaver(),
    )

    result = asyncio.run(
        graph.ainvoke(
            _workflow_input(reported_repair_amount=60_000),
            config=_config(),
        )
    )

    assert result["fraud_result"]["score"] > 70
    assert result["route"] == "manual_review"
    assert result["workflow_status"] == "review_required"
    assert result["review_request"]["recommended_route"] == "manual_review"
    assert any("claims officer must" in reason for reason in result["route_reasons"])


def test_fraud_confirmation_is_final_and_never_runs_settlement() -> None:
    graph = build_claim_graph(
        MockClaimAgents(
            prior_claim_count=4,
            policy_behavior_flags=("recent_change",),
            anomaly_indicators=("duplicate_image", "metadata_mismatch"),
        ),
        MemorySaver(),
    )

    async def exercise() -> tuple[dict, dict]:
        paused = await graph.ainvoke(
            _workflow_input(reported_repair_amount=60_000),
            config=_config(),
        )
        fraud_pause = await graph.ainvoke(
            Command(
                resume={
                    "decision": "refer_fraud",
                    "reason": "The evidence indicators require specialist review.",
                    "reviewer_id": "officer-1",
                    "reviewer_role": "claims_officer",
                }
            ),
            config=_config(),
        )
        confirmed = await graph.ainvoke(
            Command(
                resume={
                    "decision": "fraud_confirmed",
                    "reason": "The evidence mismatch was confirmed.",
                    "reviewer_id": "investigator-1",
                    "reviewer_role": "fraud_investigator",
                }
            ),
            config=_config(),
        )
        return paused, fraud_pause, confirmed

    paused, fraud_pause, confirmed = asyncio.run(exercise())

    assert paused["route"] == "manual_review"
    assert fraud_pause["route"] == "fraud_investigation"
    assert fraud_pause["workflow_status"] == "review_required"
    assert confirmed["workflow_status"] == "fraud_confirmed"
    assert confirmed.get("settlement_result") is None
    assert [item["decision"] for item in confirmed["review_decisions"]] == [
        "refer_fraud",
        "fraud_confirmed",
    ]


def test_not_fraud_hands_off_for_a_separate_claims_officer_decision() -> None:
    graph = build_claim_graph(
        MockClaimAgents(
            prior_claim_count=4,
            policy_behavior_flags=("recent_change",),
            anomaly_indicators=("duplicate_image", "metadata_mismatch"),
        ),
        MemorySaver(),
    )

    async def exercise() -> tuple[dict, dict, dict, dict]:
        paused = await graph.ainvoke(
            _workflow_input(reported_repair_amount=60_000),
            config=_config(),
        )
        fraud_pause = await graph.ainvoke(
            Command(
                resume={
                    "decision": "refer_fraud",
                    "reason": "The cross-evidence indicators need specialist review.",
                    "reviewer_id": "officer-1",
                    "reviewer_role": "claims_officer",
                }
            ),
            config=_config(),
        )
        officer_pause = await graph.ainvoke(
            Command(
                resume={
                    "decision": "not_fraud",
                    "reason": "The discrepancy has a documented explanation.",
                    "reviewer_id": "investigator-1",
                    "reviewer_role": "fraud_investigator",
                }
            ),
            config=_config(),
        )
        approved = await graph.ainvoke(
            Command(
                resume={
                    "decision": "approve",
                    "reason": "Approved after fraud was ruled out.",
                    "reviewer_id": "officer-1",
                    "reviewer_role": "claims_officer",
                }
            ),
            config=_config(),
        )
        return paused, fraud_pause, officer_pause, approved

    paused, fraud_pause, officer_pause, approved = asyncio.run(exercise())

    assert paused["route"] == "manual_review"
    assert fraud_pause["route"] == "fraud_investigation"
    assert officer_pause["workflow_status"] == "review_required"
    assert officer_pause["route"] == "fraud_cleared_review"
    assert officer_pause["review_request"]["recommended_route"] == "fraud_cleared_review"
    assert len(officer_pause["review_decisions"]) == 2
    assert approved["workflow_status"] == "completed"
    assert approved["route"] == "reviewer_approved"
    assert [item["decision"] for item in approved["review_decisions"]] == [
        "refer_fraud",
        "not_fraud",
        "approve",
    ]


def test_estimate_validation_uses_database_catalog_and_records_version() -> None:
    async def load_catalog() -> RepairCostCatalog:
        return RepairCostCatalog(
            prices={"bumper": Decimal("18000.00")},
            version="garage-costs-v2",
        )

    graph = build_claim_graph(
        MockClaimAgents(),
        MemorySaver(),
        repair_cost_loader=load_catalog,
    )

    result = asyncio.run(graph.ainvoke(_workflow_input(), config=_config()))

    estimate = result["estimate_validation"]
    assert estimate["expected_amount"] == 18_000
    assert estimate["repair_cost_version"] == "garage-costs-v2"
    assert estimate["status"] == "succeeded"


def test_large_estimate_variance_requires_officer_review_without_fraud_referral() -> None:
    async def load_catalog() -> RepairCostCatalog:
        return RepairCostCatalog(
            prices={
                "bumper": Decimal("15000.00"),
                "quarter_panel": Decimal("18000.00"),
            },
            version="catalog-v2",
        )

    class RearDamageAgent(MockClaimAgents):
        async def damage_assessment(self, state):
            return {
                "status": "succeeded",
                "damaged_parts": ["bumper", "quarter_panel"],
                "severity": "moderate",
                "confidence": 0.85,
            }

    graph = build_claim_graph(
        RearDamageAgent(),
        MemorySaver(),
        repair_cost_loader=load_catalog,
    )
    state = _workflow_input(reported_repair_amount=5_000)

    paused = asyncio.run(
        graph.ainvoke(state, config={"configurable": {"thread_id": "variance-84"}})
    )

    assert paused["estimate_validation"]["expected_amount"] == 33_000
    assert paused["estimate_validation"]["reported_amount"] == 5_000
    assert paused["estimate_validation"]["variance_score"] == 84.85
    assert paused["route"] == "manual_review"
    assert paused["workflow_status"] == "review_required"
    assert paused["fraud_result"]["score"] < 30
    assert not paused["fraud_analysis"]["anomaly_indicators"]

    completed = asyncio.run(
        graph.ainvoke(
            Command(
                resume={
                    "decision": "approve",
                    "reason": "Estimate variance is explained and claim is covered.",
                    "reviewer_id": "officer-1",
                    "reviewer_role": "claims_officer",
                }
            ),
            config={"configurable": {"thread_id": "variance-84"}},
        )
    )
    assert completed["route"] == "reviewer_approved"
    assert completed["settlement_result"]["reported_amount"] == 5_000
    assert completed["settlement_result"]["recommended_payout"] == 4_000


def test_unpriced_assessed_part_routes_to_review_instead_of_partial_total() -> None:
    class FenderDamageAgent(MockClaimAgents):
        async def damage_assessment(self, state):
            return {
                "status": "succeeded",
                "damaged_parts": ["bumper", "fender"],
                "severity": "severe",
                "confidence": 0.95,
            }

    async def load_catalog() -> RepairCostCatalog:
        return RepairCostCatalog(
            prices={"bumper": Decimal("15000.00")},
            version="seed-v1",
        )

    graph = build_claim_graph(
        FenderDamageAgent(),
        MemorySaver(),
        repair_cost_loader=load_catalog,
    )

    result = asyncio.run(graph.ainvoke(_workflow_input(), config=_config()))

    estimate = result["estimate_validation"]
    assert estimate["status"] == "failed"
    assert estimate["unpriced_parts"] == ["FENDER"]
    assert "expected_amount" not in estimate
    assert result["route"] == "manual_review"
    assert any(error["code"] == "repair_cost_not_found" for error in result["errors"])


def test_image_comparison_recognizes_non_part_fender_repair_line() -> None:
    class FrontCollisionDamageAgent(MockClaimAgents):
        async def damage_assessment(self, state):
            return {
                "status": "succeeded",
                "damaged_parts": ["BUMPER", "FENDER", "HEADLIGHT", "HOOD", "WINDSHIELD"],
                "severity": "severe",
                "confidence": 0.95,
            }

    class FrontCollisionEstimateExtractor:
        async def estimate_extraction(self, state):
            return {
                "status": "succeeded",
                "reported_amount": 65_200.0,
                "manual_reported_amount": 65_200.0,
                "currency": "INR",
                "extraction_method": "pdf_vision_llm",
                "confidence": 0.95,
                "line_items": [
                    {
                        "description": "Front bumper cover and lower grille set replacement",
                        "category": "part",
                        "normalized_part_key": "BUMPER",
                        "quantity": 1.0,
                        "unit_amount": 18_400.0,
                        "line_total": 18_400.0,
                        "confidence": 0.95,
                        "source_page": 1,
                    },
                    {
                        "description": "Bonnet panel assembly replacement",
                        "category": "part",
                        "normalized_part_key": "HOOD",
                        "quantity": 1.0,
                        "unit_amount": 22_800.0,
                        "line_total": 22_800.0,
                        "confidence": 0.95,
                        "source_page": 1,
                    },
                    {
                        "description": "Headlamp assembly replacement - side to confirm",
                        "category": "part",
                        "normalized_part_key": "HEADLIGHT",
                        "quantity": 1.0,
                        "unit_amount": 14_500.0,
                        "line_total": 14_500.0,
                        "confidence": 0.95,
                        "source_page": 1,
                    },
                    {
                        "description": "Front fender repair and repaint - side to confirm",
                        "category": "other",
                        "normalized_part_key": None,
                        "quantity": 1.0,
                        "unit_amount": 9_500.0,
                        "line_total": 9_500.0,
                        "confidence": 0.95,
                        "source_page": 1,
                    },
                ],
            }

        async def aclose(self):
            return None

    class PartialMarketEstimator:
        model = "test-market-model"
        prompt_version = "test"

        async def estimate_market_repair_cost(self, state):
            return {
                "status": "succeeded",
                "expected_min": 12_502.0,
                "expected_max": 15_889.0,
                "evidence_coverage": 1.0,
                "cost_breakdown": {
                    "parts": {"minimum": 10_302.0, "maximum": 11_089.0},
                    "other": {"minimum": 2_200.0, "maximum": 4_800.0},
                },
                "sources": [{"source_id": "bumper-1", "scope": "part:BUMPER:1"}],
                "uncovered_scopes": [],
            }

        async def aclose(self):
            return None

    agents = FrontCollisionDamageAgent(
        estimate_extraction_adapter=FrontCollisionEstimateExtractor(),
        market_repair_estimator_adapter=PartialMarketEstimator(),
    )
    graph = build_claim_graph(agents, MemorySaver(), market_research_enabled=True)

    result = asyncio.run(
        graph.ainvoke(
            _workflow_input(reported_repair_amount=65_200.0),
            config=_config(),
        )
    )

    estimate = result["estimate_validation"]
    assert estimate["image_parts_not_on_estimate"] == ["WINDSHIELD"]
    assert estimate["estimate_parts_not_image_confirmed"] == []
    assert any("WINDSHIELD" in reason for reason in result["route_reasons"])


def test_reused_evidence_and_timeline_and_registration_conflicts_flag_review() -> None:
    class ConflictingExtractor:
        async def estimate_extraction(self, state):
            return {
                "status": "succeeded",
                "reported_amount": 15_000.0,
                "manual_reported_amount": 15_000.0,
                "currency": "INR",
                "extraction_method": "pdf_vision_llm",
                "confidence": 0.95,
                "document_vehicle": {
                    "make": "Hyundai",
                    "model": "i20",
                    "year": 2020,
                    "registration": "MH99ZZ0000",
                },
                "estimate_date": "2026-11-10",
                "document_incident_date": "2026-11-15",
                "line_items": [
                    {
                        "description": "Front bumper replacement",
                        "category": "part",
                        "normalized_part_key": "BUMPER",
                        "quantity": 1.0,
                        "unit_amount": 15_000.0,
                        "line_total": 15_000.0,
                        "confidence": 0.95,
                        "source_page": 1,
                    }
                ],
            }

        async def aclose(self):
            return None

    class ReusedEvidenceHistoryAgent(MockClaimAgents):
        async def claim_history(self, state):
            return {
                "status": "succeeded",
                "prior_claim_count": 1,
                "prior_fraud_confirmed_count": 1,
                "reused_evidence_matches": [
                    {"claim_id": 9, "claim_number": "CLM-000009", "kind": "image"}
                ],
            }

    agents = ReusedEvidenceHistoryAgent(estimate_extraction_adapter=ConflictingExtractor())
    graph = build_claim_graph(agents, MemorySaver())
    state = _workflow_input()
    state.update(
        {
            "vehicle_make": "Hyundai",
            "vehicle_model": "i20",
            "vehicle_year": 2020,
            "vehicle_registration": "MH15EF9012",
            "incident_at": "2026-11-20T10:00:00",
        }
    )

    result = asyncio.run(graph.ainvoke(state, config=_config()))

    validation = result["estimate_validation"]
    assert validation["document_vehicle_conflict"]["mismatched_fields"] == ["registration"]
    assert len(validation["timeline_conflicts"]) == 2
    assert result["fraud_result"]["score"] >= 80
    assert "duplicate_evidence_across_claims" in result["fraud_result"]["evidence_risk_signals"]
    assert "estimate_timeline_conflict" in result["fraud_result"]["evidence_risk_signals"]
    assert "prior_fraud_confirmed_history" in result["fraud_result"]["evidence_risk_signals"]
    assert result["route"] == "manual_review"
    assert any("another claim on file" in r for r in result["route_reasons"])
    assert any("precedes the reported incident date" in r for r in result["route_reasons"])


def test_vehicle_model_matches_ignores_trim_and_fuel_suffixes():
    from app.workflow.graph import _vehicle_model_matches

    assert _vehicle_model_matches("Nexon XZ+ Petrol", "Nexon") is True
    assert _vehicle_model_matches("i20 Asta Petrol", "i20") is True
    assert _vehicle_model_matches("Baleno Alpha AMT", "Baleno") is True
    assert _vehicle_model_matches("Harrier XZ+", "Nexon") is False


def test_vehicle_class_conflict_and_low_image_quality_route_for_manual_review():
    class MetadataDamageAgent(MockClaimAgents):
        async def damage_assessment(self, state):
            return {
                "status": "succeeded",
                "damaged_parts": ["BUMPER"],
                "severity": "moderate",
                "confidence": 0.9,
                "impact_zones": ["front"],
                "observed_vehicle_class": "hatchback",
                "image_quality": "low_light_or_blurry",
            }

    graph = build_claim_graph(MetadataDamageAgent(), MemorySaver())
    state = _workflow_input()
    state.update(
        {
            "vehicle_make": "Tata",
            "vehicle_model": "Nexon",
            "vehicle_year": 2022,
        }
    )

    result = asyncio.run(graph.ainvoke(state, config=_config()))

    assert result["route"] == "manual_review"
    assert result["estimate_validation"]["vehicle_class_conflict"] == {
        "observed_vehicle_class": "hatchback",
        "expected_vehicle_class": "compact_suv",
    }
    assert any("Uploaded vehicle photo quality is low" in r for r in result["route_reasons"])
    assert any("classified as a compact suv" in r for r in result["route_reasons"])


def test_settlement_applies_parts_depreciation_and_respects_override():
    class ItemizedExtractor:
        async def estimate_extraction(self, state):
            return {
                "status": "succeeded",
                "extraction_method": "pdf_vision_llm",
                "currency": "INR",
                "reported_amount": 30_000.0,
                "confidence": 0.95,
                "line_items": [
                    {
                        "description": "Front bumper replacement",
                        "category": "part",
                        "normalized_part_key": "BUMPER",
                        "quantity": 1.0,
                        "unit_amount": 20_000.0,
                        "line_total": 20_000.0,
                        "confidence": 0.95,
                        "source_page": 1,
                    },
                    {
                        "description": "Painting charge",
                        "category": "paint",
                        "normalized_part_key": None,
                        "quantity": 1.0,
                        "unit_amount": 10_000.0,
                        "line_total": 10_000.0,
                        "confidence": 0.95,
                        "source_page": 1,
                    },
                ],
            }

        async def aclose(self):
            return None

    agents = MockClaimAgents(estimate_extraction_adapter=ItemizedExtractor())
    graph = build_claim_graph(agents, MemorySaver())
    state = _workflow_input()
    state.update(
        {
            "vehicle_year": 2024,
            "incident_at": "2026-11-20T10:00:00",
        }
    )
    config = _config()
    paused = asyncio.run(graph.ainvoke(state, config=config))
    assert paused["workflow_status"] == "review_required"

    # Standard approval: 2-year vehicle -> 20% depreciation on 20,000 parts = 4,000 deduction
    approved = asyncio.run(
        graph.ainvoke(
            Command(
                resume={
                    "decision": "approve",
                    "reason": "Verified itemized scope.",
                    "reviewer_id": "2",
                    "reviewer_role": "claims_officer",
                }
            ),
            config=config,
        )
    )
    settlement = approved["settlement_result"]
    assert settlement["parts_depreciation"] == 4_000.0
    assert settlement["zero_depreciation_applied"] is False
    assert settlement["approved_amount"] == 26_000.0
    assert settlement["recommended_payout"] == 25_000.0

    # Officer override beats depreciation calculation
    config_override = {"configurable": {"thread_id": "thread-override-check"}}
    asyncio.run(graph.ainvoke(state, config=config_override))
    overridden = asyncio.run(
        graph.ainvoke(
            Command(
                resume={
                    "decision": "approve",
                    "reason": "Agreed partial settlement.",
                    "reviewer_id": "2",
                    "reviewer_role": "claims_officer",
                    "approved_amount_override": 18_500.0,
                }
            ),
            config=config_override,
        )
    )
    override_settlement = overridden["settlement_result"]
    assert override_settlement["approved_amount"] == 18_500.0
    assert override_settlement["recommended_payout"] == 17_500.0


def test_photo_plate_mismatch_and_same_date_policy_claim_route_to_manual_review():
    class PlateAndHistoryAgents(MockClaimAgents):
        async def damage_assessment(self, state):
            return {
                "status": "succeeded",
                "damaged_parts": ["BUMPER"],
                "severity": "moderate",
                "confidence": 0.92,
                "observed_registration": "MH14CD5678",
            }

        async def claim_history(self, state):
            return {
                "status": "succeeded",
                "prior_claim_count": 1,
                "same_policy_prior_claim_count": 1,
                "other_vehicles_prior_claim_count": 0,
                "same_policy_open_claims": [
                    {"claim_id": 12, "claim_number": "CLM-000012", "status": "under_review"}
                ],
                "same_incident_date_claims": [
                    {"claim_id": 12, "claim_number": "CLM-000012", "status": "under_review"}
                ],
            }

    graph = build_claim_graph(PlateAndHistoryAgents(), MemorySaver())
    state = _workflow_input()
    state.update({"vehicle_registration": "MH12AB1234"})
    result = asyncio.run(graph.ainvoke(state, config=_config()))

    assert result["route"] == "manual_review"
    assert result["estimate_validation"]["vehicle_registration_conflict"] == {
        "observed_registration": "MH14CD5678",
        "insured_registration": "MH12AB1234",
    }
    assert any("MH14CD5678" in reason for reason in result["route_reasons"])
    assert any("same incident date" in reason for reason in result["route_reasons"])




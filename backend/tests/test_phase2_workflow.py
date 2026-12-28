import asyncio

from langgraph.checkpoint.memory import MemorySaver

from app.workflow.agents import MockClaimAgents
from app.workflow.graph import build_claim_graph
from app.workflow.repair_costs import RepairCostCatalog, RepairPriceReference
from app.workflow.schemas import ClaimWorkflowInput


def _workflow_input(**overrides) -> dict:
    payload = {
        "claim_id": 55,
        "customer_id": 9,
        "policy_number": "POL001",
        "vehicle_make": "Tata",
        "vehicle_model": "Nexon",
        "vehicle_year": 2022,
        "incident_at": "2026-12-08T10:00:00",
        "description": "Front collision damaged the bumper and custom radar sensor.",
        "evidence_refs": [
            {"evidence_id": 201, "kind": "image"},
            {"evidence_id": 202, "kind": "garage_estimate"},
        ],
        "reported_repair_amount": 15_000.0,
        **overrides,
    }
    return ClaimWorkflowInput.model_validate(payload).to_state("run-55", "thread-55")


def test_validate_submission_rejects_malformed_incident_date_early() -> None:
    graph = build_claim_graph(MockClaimAgents(), MemorySaver())
    state = _workflow_input()
    state["incident_at"] = "not-a-date"

    result = asyncio.run(graph.ainvoke(state, config={"configurable": {"thread_id": "t-bad-date"}}))

    assert result["workflow_status"] == "review_required"
    assert any(err["code"] == "incident_date_invalid" for err in result["errors"])
    assert "policy_result" not in result


def test_estimate_extraction_reflection_fixes_unreconciled_first_pass() -> None:
    calls: list[str | None] = []

    class ReflectiveExtractor:
        model = "test-extractor"
        prompt_version = "v1"

        async def estimate_extraction(self, state):
            feedback = state.get("extraction_reflection_feedback")
            calls.append(feedback)
            if feedback is None:
                # First pass accidentally includes a duplicated subtotal line (15k + 15k != 15k)
                return {
                    "status": "succeeded",
                    "reported_amount": 15_000.0,
                    "manual_reported_amount": 15_000.0,
                    "currency": "INR",
                    "source_evidence_id": 202,
                    "extraction_method": "pdf_vision_llm",
                    "confidence": 0.95,
                    "line_items": [
                        {
                            "description": "Front Bumper",
                            "category": "part",
                            "normalized_part_key": "BUMPER",
                            "quantity": 1.0,
                            "unit_amount": 15_000.0,
                            "line_total": 15_000.0,
                            "confidence": 0.95,
                            "source_page": 1,
                        },
                        {
                            "description": "Subtotal",
                            "category": "other",
                            "normalized_part_key": None,
                            "quantity": None,
                            "unit_amount": None,
                            "line_total": 15_000.0,
                            "confidence": 0.95,
                            "source_page": 1,
                        },
                    ],
                }
            # Reflected second pass drops the subtotal row and reconciles!
            return {
                "status": "succeeded",
                "reported_amount": 15_000.0,
                "manual_reported_amount": 15_000.0,
                "currency": "INR",
                "source_evidence_id": 202,
                "extraction_method": "pdf_vision_llm",
                "confidence": 0.95,
                "line_items": [
                    {
                        "description": "Front Bumper",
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

        async def aclose(self) -> None:
            return None

    class PassingCatalogAgents(MockClaimAgents):
        async def damage_assessment(self, state):
            return {
                "status": "succeeded",
                "damaged_parts": ["BUMPER"],
                "severity": "moderate",
                "confidence": 0.95,
            }

    async def load_catalog() -> RepairCostCatalog:
        return RepairCostCatalog(
            prices={},
            version="test-v3",
            references=(
                RepairPriceReference(
                    reference_key="bumper-nexon",
                    scope_type="part",
                    scope_key="BUMPER",
                    make="Tata",
                    model="Nexon",
                    model_year=2022,
                    vehicle_class=None,
                    price_basis="illustrative",
                    minimum_amount=10_000,
                    maximum_amount=18_000,
                    currency="INR",
                    region="IN",
                    unit="each",
                    source_title="Benchmark",
                    source_url=None,
                    source_observed_at=None,
                    fixture_version="test-v3",
                    reference_origin="educational_fixture",
                ),
            ),
        )

    agents = PassingCatalogAgents(estimate_extraction_adapter=ReflectiveExtractor())
    graph = build_claim_graph(
        agents,
        MemorySaver(),
        repair_cost_loader=load_catalog,
        market_research_enabled=True,
    )

    result = asyncio.run(
        graph.ainvoke(_workflow_input(), config={"configurable": {"thread_id": "t-reflect"}})
    )

    assert len(calls) == 2
    assert calls[0] is None
    assert calls[1] is not None and "Subtotal" in calls[1]
    assert result["estimate_extraction"]["extraction_reflected"] is True
    assert result["estimate_extraction"]["reconciled_after_reflection"] is True
    assert result["route"] == "auto_approve"
    assert result["workflow_status"] == "completed"


def test_uncovered_catalog_scope_falls_back_to_market_estimator() -> None:
    fallback_calls: list[list[dict]] = []

    class CustomExtractor:
        model = "test-extractor"
        prompt_version = "v1"

        async def estimate_extraction(self, state):
            return {
                "status": "succeeded",
                "reported_amount": 15_000.0,
                "manual_reported_amount": 15_000.0,
                "currency": "INR",
                "source_evidence_id": 202,
                "extraction_method": "pdf_vision_llm",
                "confidence": 0.95,
                "line_items": [
                    {
                        "description": "Front Bumper",
                        "category": "part",
                        "normalized_part_key": "BUMPER",
                        "quantity": 1.0,
                        "unit_amount": 12_000.0,
                        "line_total": 12_000.0,
                        "confidence": 0.95,
                        "source_page": 1,
                    },
                    {
                        "description": "Custom ADAS Sensor Bracket",
                        "category": "other",
                        "normalized_part_key": None,
                        "quantity": 1.0,
                        "unit_amount": 3_000.0,
                        "line_total": 3_000.0,
                        "confidence": 0.95,
                        "source_page": 1,
                    },
                ],
            }

        async def aclose(self) -> None:
            return None

    class StubMarketFallback:
        model = "tavily-fallback"
        prompt_version = "v3"

        async def estimate_market_repair_cost(self, state):
            lines = state["estimate_extraction"]["line_items"]
            fallback_calls.append(lines)
            return {
                "status": "succeeded",
                "expected_min": 2_500.0,
                "expected_max": 4_000.0,
                "evidence_coverage": 1.0,
                "scope_keys": ["operation:custom_adas:2"],
                "uncovered_scopes": [],
                "cost_breakdown": {"other": {"minimum": 2_500.0, "maximum": 4_000.0}},
                "source_ids": ["tavily:custom_adas"],
                "sources": [
                    {
                        "source_id": "tavily:custom_adas",
                        "scope": "operation:custom_adas:2",
                        "title": "Market Bracket Quote",
                        "url": "https://example.test/adas",
                        "query": "nexon adas bracket",
                        "excerpt": "INR 2,500-4,000",
                        "retrieved_at": "2026-12-18T00:00:00+00:00",
                        "reference_origin": "public_source",
                    }
                ],
                "notes": "Resolved via live market lookup.",
            }

        async def aclose(self) -> None:
            return None

    class PassingDamageAgents(MockClaimAgents):
        async def damage_assessment(self, state):
            return {
                "status": "succeeded",
                "damaged_parts": ["BUMPER"],
                "severity": "moderate",
                "confidence": 0.95,
            }

    async def load_catalog() -> RepairCostCatalog:
        return RepairCostCatalog(
            prices={},
            version="test-v3",
            references=(
                RepairPriceReference(
                    reference_key="bumper-nexon",
                    scope_type="part",
                    scope_key="BUMPER",
                    make="Tata",
                    model="Nexon",
                    model_year=2022,
                    vehicle_class=None,
                    price_basis="illustrative",
                    minimum_amount=10_000,
                    maximum_amount=16_000,
                    currency="INR",
                    region="IN",
                    unit="each",
                    source_title="Benchmark",
                    source_url=None,
                    source_observed_at=None,
                    fixture_version="test-v3",
                    reference_origin="educational_fixture",
                ),
            ),
        )

    agents = PassingDamageAgents(
        estimate_extraction_adapter=CustomExtractor(),
        market_repair_estimator_adapter=StubMarketFallback(),
    )
    graph = build_claim_graph(
        agents,
        MemorySaver(),
        repair_cost_loader=load_catalog,
        market_research_enabled=True,
    )

    result = asyncio.run(
        graph.ainvoke(_workflow_input(), config={"configurable": {"thread_id": "t-mkt"}})
    )

    assert len(fallback_calls) == 1
    assert len(fallback_calls[0]) == 1
    assert fallback_calls[0][0]["description"] == "Custom ADAS Sensor Bracket"
    assert result["market_estimate"]["evidence_coverage"] == 1.0
    assert result["market_estimate"]["expected_min"] == 12_500.0
    assert result["market_estimate"]["expected_max"] == 20_000.0
    assert "tavily:custom_adas" in result["market_estimate"]["source_ids"]

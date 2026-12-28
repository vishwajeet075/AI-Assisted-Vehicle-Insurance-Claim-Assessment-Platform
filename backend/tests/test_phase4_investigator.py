import asyncio
import json
from decimal import Decimal
from types import SimpleNamespace

from langgraph.checkpoint.memory import MemorySaver
from pydantic import SecretStr

from app.workflow.agents import MockClaimAgents
from app.workflow.graph import build_claim_graph
from app.workflow.openai_investigator import (
    OpenAICompatibleInvestigatorAgent,
    investigation_triggers,
)
from app.workflow.repair_costs import (
    RepairCostCatalog,
    RepairPriceReference,
    RepairTaxonomyEntry,
)
from app.workflow.schemas import ClaimWorkflowInput
from app.workflow.service import _build_assessment_summary


def _make_state(**overrides) -> dict[str, object]:
    payload: dict[str, object] = {
        "claim_id": 101,
        "customer_id": 12,
        "policy_number": "POL-P4",
        "vehicle_make": "Tata",
        "vehicle_model": "Nexon",
        "vehicle_year": 2022,
        "vehicle_registration": "MH12PQ5544",
        "incident_at": "2026-12-10T10:00:00",
        "description": "Front collision damaged bumper and headlight",
        "evidence_refs": [
            {"evidence_id": 1, "kind": "image"},
            {"evidence_id": 2, "kind": "garage_estimate"},
        ],
        "reported_repair_amount": 22000.0,
    }
    payload.update(overrides)
    return ClaimWorkflowInput(**payload).to_state(
        workflow_run_id="run-phase4",
        thread_id="thread-phase4",
    )


def test_clean_claim_skips_investigator_node() -> None:
    class TrackingAgents(MockClaimAgents):
        def __init__(self) -> None:
            super().__init__(image_confidence=0.95)
            self.investigator_calls = 0

        async def damage_assessment(self, state):
            return {
                "status": "succeeded",
                "damaged_parts": ["BUMPER", "HEADLIGHT"],
                "severity": "moderate",
                "confidence": 0.95,
            }

        async def investigate_anomalies(self, state):
            self.investigator_calls += 1
            return await super().investigate_anomalies(state)

    agents = TrackingAgents()
    graph = build_claim_graph(agents, MemorySaver())
    result = asyncio.run(
        graph.ainvoke(
            _make_state(reported_repair_amount=35000.0),
            config={"configurable": {"thread_id": "t-clean-skip"}},
        )
    )

    assert agents.investigator_calls == 0
    assert "investigation_result" not in result
    assert result["route"] == "auto_approve"
    summary = _build_assessment_summary(result)
    assert summary["investigation"]["status"] == "not_run"


def test_flagged_claim_runs_bounded_react_investigator_with_tools() -> None:
    recorded_tool_calls: list[dict[str, object]] = []

    async def load_catalog() -> RepairCostCatalog:
        return RepairCostCatalog(
            prices={"BUMPER": Decimal("12500")},
            version="test-v1",
            references=(
                RepairPriceReference(
                    reference_key="tata-nexon-bumper",
                    scope_type="part",
                    scope_key="BUMPER",
                    make="Tata",
                    model="Nexon",
                    model_year=2022,
                    vehicle_class=None,
                    price_basis="oem",
                    minimum_amount=Decimal("9000"),
                    maximum_amount=Decimal("16000"),
                    currency="INR",
                    region="IN",
                    unit="each",
                    source_title="Test Catalog",
                    source_url=None,
                    source_observed_at=None,
                    fixture_version="test-v1",
                    reference_origin="educational_fixture",
                    year_from=2020,
                    year_to=2024,
                ),
            ),
            taxonomy={
                "BUMPER": RepairTaxonomyEntry(
                    scope_type="part",
                    scope_key="BUMPER",
                    display_name="Front Bumper",
                    material_type="plastic",
                    default_depreciation_pct=Decimal("50.00"),
                )
            },
        )

    class FakeCompletions:
        def __init__(self) -> None:
            self.turn = 0

        async def create(self, **kwargs):
            self.turn += 1
            recorded_tool_calls.append(kwargs)
            if self.turn == 1:
                tc1 = SimpleNamespace(
                    id="call_1",
                    function=SimpleNamespace(
                        name="inspect_evidence_integrity",
                        arguments="{}",
                    ),
                )
                tc2 = SimpleNamespace(
                    id="call_2",
                    function=SimpleNamespace(
                        name="lookup_catalog_part_benchmark",
                        arguments=json.dumps(
                            {
                                "vehicle_make": "Tata",
                                "vehicle_model": "Nexon",
                                "part_key": "bumper",
                            }
                        ),
                    ),
                )
                msg = SimpleNamespace(content="", tool_calls=[tc1, tc2])
                return SimpleNamespace(choices=[SimpleNamespace(message=msg)])

            payload = {
                "executive_brief": (
                    "Estimate carries an elevated prior-claim risk and plate mismatch signal. "
                    "Bumper catalog pricing is INR 9,000-16,000."
                ),
                "key_findings": [
                    "Photo registration plate GJ01XX0000 differs from MH12PQ5544.",
                    "Catalog benchmark for BUMPER is INR 9,000-16,000 (plastic).",
                ],
                "recommended_actions": [
                    "Confirm visible registration plate before approving payout."
                ],
            }
            msg = SimpleNamespace(content=json.dumps(payload), tool_calls=[])
            return SimpleNamespace(choices=[SimpleNamespace(message=msg)])

    fake_client = SimpleNamespace(
        chat=SimpleNamespace(completions=FakeCompletions()),
        close=lambda: asyncio.sleep(0),
    )
    investigator = OpenAICompatibleInvestigatorAgent(
        api_key=SecretStr("test-key"),
        base_url="https://example.invalid/v1",
        model="claude-sonnet-5",
        repair_cost_loader=load_catalog,
        client=fake_client,
    )

    class FlaggedAgents(MockClaimAgents):
        async def damage_assessment(self, state):
            return {
                "status": "succeeded",
                "damaged_parts": ["BUMPER"],
                "severity": "moderate",
                "confidence": 0.94,
                "observed_registration": "GJ01XX0000",
            }

    agents = FlaggedAgents(investigator_adapter=investigator)
    graph = build_claim_graph(agents, MemorySaver())
    result = asyncio.run(
        graph.ainvoke(
            _make_state(reported_repair_amount=15000.0),
            config={"configurable": {"thread_id": "t-react-tools"}},
        )
    )

    inv = result["investigation_result"]
    assert inv["status"] == "succeeded"
    assert "vehicle_identity_conflict" in inv["triggered_by"]
    assert len(inv["tool_trace"]) == 2
    assert inv["tool_trace"][0]["tool"] == "inspect_evidence_integrity"
    assert inv["tool_trace"][1]["tool"] == "lookup_catalog_part_benchmark"
    assert "9000.0-16000.0" in inv["tool_trace"][1]["observation"]
    assert len(inv["key_findings"]) == 2
    assert result["fraud_result"]["score"] == 71

    summary = _build_assessment_summary(result)
    assert summary["investigation"]["status"] == "succeeded"
    assert len(summary["investigation"]["tool_trace"]) == 2


def test_investigator_gracefully_degrades_on_malformed_model_output() -> None:
    class BrokenCompletions:
        async def create(self, **kwargs):
            msg = SimpleNamespace(content="not-valid-json", tool_calls=[])
            return SimpleNamespace(choices=[SimpleNamespace(message=msg)])

    fake_client = SimpleNamespace(
        chat=SimpleNamespace(completions=BrokenCompletions()),
        close=lambda: asyncio.sleep(0),
    )
    investigator = OpenAICompatibleInvestigatorAgent(
        api_key=SecretStr("test-key"),
        base_url="https://example.invalid/v1",
        model="claude-sonnet-5",
        client=fake_client,
    )

    class HighRiskAgents(MockClaimAgents):
        async def damage_assessment(self, state):
            return {
                "status": "succeeded",
                "damaged_parts": ["BUMPER"],
                "severity": "moderate",
                "confidence": 0.92,
                "observed_registration": "ZZ99AA9999",
            }

    agents = HighRiskAgents(investigator_adapter=investigator)
    graph = build_claim_graph(agents, MemorySaver())
    result = asyncio.run(
        graph.ainvoke(
            _make_state(reported_repair_amount=15000.0),
            config={"configurable": {"thread_id": "t-react-fallback"}},
        )
    )

    assert result["workflow_status"] == "review_required"
    assert result["errors"] == []
    assert result["investigation_result"]["status"] == "degraded"
    assert any(w["node"] == "claim_investigator" for w in result["warnings"])


def test_investigation_triggers_detect_ctl_and_exclusions() -> None:
    triggers = investigation_triggers(
        {
            "fraud_result": {"score": 10},
            "estimate_validation": {
                "constructive_total_loss_risk": True,
                "policy_exclusion_warnings": ["Consumables excluded."],
            },
        }
    )
    assert "constructive_total_loss_risk" in triggers
    assert "policy_exclusion_warning" in triggers


def test_assessment_progress_endpoint_reports_node_executions() -> None:
    from datetime import UTC, datetime

    import httpx
    from fastapi import FastAPI
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from app.api.claims import router as claims_router
    from app.auth.dependencies import get_current_user
    from app.auth.roles import Role
    from app.db.base import Base
    from app.db.models import AgentExecutionLog, Claim, Policy, User, WorkflowRun
    from app.db.session import get_db_session

    async def exercise() -> None:
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            sf = async_sessionmaker(engine, expire_on_commit=False)
            async with sf() as session:
                user = User(email="cust@example.com", role=Role.CUSTOMER.value, is_active=True)
                session.add(user)
                await session.flush()
                from datetime import date

                policy = Policy(
                    customer_id=user.id,
                    policy_number="P-PROG-1",
                    vehicle_registration="MH12AA1111",
                    vehicle_make="Tata",
                    vehicle_model="Nexon",
                    vehicle_year=2022,
                    status="active",
                    coverage_type="comprehensive",
                    start_date=date(2026, 1, 1),
                    end_date=date(2026, 12, 31),
                    coverage_limit=Decimal("500000"),
                    deductible=Decimal("1000"),
                    zero_dep=False,
                )
                session.add(policy)
                await session.flush()
                claim = Claim(
                    customer_id=user.id,
                    policy_id=policy.id,
                    claim_number="CLM-PROG-1",
                    status="processing",
                    description="Front bumper impact",
                )
                session.add(claim)
                await session.flush()
                run = WorkflowRun(
                    run_id="run-prog-1",
                    claim_id=claim.id,
                    thread_id="t-prog-1",
                    graph_version="demo-v2",
                    state_schema_version=5,
                    status="running",
                )
                session.add(run)
                await session.flush()
                now = datetime.now(UTC)
                session.add(
                    AgentExecutionLog(
                        workflow_run_id="run-prog-1",
                        node_name="claim_intake",
                        agent_name="claim_intake",
                        model_name="gemini-2.5-flash",
                        status="succeeded",
                        attempt_number=1,
                        latency_ms=420,
                        started_at=now,
                        completed_at=now,
                    )
                )
                await session.commit()
                claim_id = claim.id
                user_obj = user

            app = FastAPI()
            app.include_router(claims_router)

            async def _db():
                async with sf() as s:
                    yield s

            app.dependency_overrides[get_db_session] = _db
            app.dependency_overrides[get_current_user] = lambda: user_obj

            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                resp = await client.get(f"/claims/{claim_id}/assessment/progress")
                assert resp.status_code == 200
                body = resp.json()
                assert body["run_id"] == "run-prog-1"
                assert body["workflow_status"] == "running"
                assert len(body["nodes"]) == 1
                assert body["nodes"][0]["node_name"] == "claim_intake"
                assert body["nodes"][0]["latency_ms"] == 420
        finally:
            await engine.dispose()

    asyncio.run(exercise())

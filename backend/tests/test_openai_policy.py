import asyncio
import json
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from langgraph.checkpoint.memory import MemorySaver
from pydantic import SecretStr

from app.policies.verification import INDEPENDENTLY_VERIFIED_POLICY_STATUS
from app.workflow.agents import AgentExecutionError, MockClaimAgents
from app.workflow.graph import build_claim_graph
from app.workflow.openai_policy import OpenAICompatiblePolicyInterpretationAgent
from app.workflow.policy_facts import ClaimPolicyFactsLoader, PolicyFacts
from app.workflow.schemas import ClaimWorkflowInput

_BASE_URL = "https://openai.generative.engine.capgemini.com/v1"
_MODEL = "claude-sonnet-5"


def _claim_state() -> dict:
    return ClaimWorkflowInput.model_validate(
        {
            "claim_id": 41,
            "customer_id": 7,
            "policy_number": "pol001",
            "incident_at": "2026-11-20T10:00:00",
            "description": "A road collision damaged the front bumper.",
            "evidence_refs": [
                {"evidence_id": 101, "kind": "image"},
                {"evidence_id": 102, "kind": "garage_estimate"},
            ],
            "reported_repair_amount": 15_000,
        }
    ).to_state("run-41", "thread-41")


def _policy_facts(
    *,
    status: str = "active",
    incident_date: date | None = date(2026, 11, 20),
    coverage_type: str = "comprehensive",
    verification_status: str | None = INDEPENDENTLY_VERIFIED_POLICY_STATUS,
) -> PolicyFacts:
    return PolicyFacts(
        policy_status=status,
        coverage_type=coverage_type,
        start_date=date(2025, 1, 1),
        end_date=date(2027, 1, 1),
        incident_date=incident_date,
        coverage_limit=Decimal("500000.00"),
        deductible=Decimal("1000.00"),
        verification_status=verification_status,
        zero_depreciation=True,
        vehicle_make="Tata",
        vehicle_model="Nexon",
        vehicle_year=2022,
        vehicle_registration="MH12AB1234",
    )


def test_eligibility_rejects_third_party_only_and_unknown_coverage() -> None:
    third_party = _policy_facts(coverage_type="Third-Party")
    unknown = _policy_facts(coverage_type="special add-on")

    assert third_party.eligibility == (False, ["own_damage_coverage_unconfirmed"])
    assert unknown.eligibility == (False, ["own_damage_coverage_unconfirmed"])
    assert _policy_facts(coverage_type="Standalone Own Damage").eligibility == (True, [])


def test_eligibility_rejects_customer_confirmed_policy_without_independent_verification() -> None:
    unverified = _policy_facts(verification_status="customer_confirmed")

    assert unverified.eligibility == (False, ["policy_ownership_unverified"])


def test_policy_model_summarizes_facts_but_deterministic_rules_control_eligibility(
    monkeypatch,
) -> None:
    captured: dict[str, object] = {}

    class FakeCompletions:
        async def create(self, **kwargs):
            captured["request"] = kwargs
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content=json.dumps(
                                {
                                    "coverage_summary": (
                                        "The comprehensive policy record is expired."
                                    )
                                }
                            )
                        ),
                        finish_reason="stop",
                    )
                ]
            )

    class FakeClient:
        chat = SimpleNamespace(completions=FakeCompletions())

        async def close(self) -> None:
            return None

    async def load_expired_policy(state):
        assert state["policy_number"] == "POL001"
        return _policy_facts(status="expired")

    monkeypatch.setattr("app.workflow.openai_policy.AsyncOpenAI", lambda **kwargs: FakeClient())
    agent = OpenAICompatiblePolicyInterpretationAgent(
        api_key=SecretStr("local-test-key"),
        base_url=_BASE_URL,
        model=_MODEL,
        policy_loader=load_expired_policy,
    )

    try:
        result = asyncio.run(agent.policy_verification(_claim_state()))
    finally:
        asyncio.run(agent.aclose())

    assert result == {
        "status": "succeeded",
        "eligible": False,
        "coverage_type": "comprehensive",
        "coverage_limit": 500_000.0,
        "deductible": 1_000.0,
        "behavior_flags": ["policy_not_active"],
        "zero_depreciation": True,
        "coverage_summary": "The comprehensive policy record is expired.",
    }
    request = captured["request"]
    assert request["model"] == _MODEL
    assert request["response_format"] == {"type": "json_object"}
    assert "policy_status" in request["messages"][1]["content"]
    assert "Nexon" in request["messages"][1]["content"]
    assert "MH12AB1234" not in request["messages"][1]["content"]
    assert "POL001" not in request["messages"][1]["content"]


def test_policy_interpretation_runs_as_a_graph_branch(monkeypatch) -> None:
    class FakeCompletions:
        async def create(self, **kwargs):
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content=json.dumps(
                                {"coverage_summary": "Active comprehensive coverage."}
                            )
                        ),
                        finish_reason="stop",
                    )
                ]
            )

    class FakeClient:
        chat = SimpleNamespace(completions=FakeCompletions())

        async def close(self) -> None:
            return None

    async def load_policy(state):
        return _policy_facts()

    monkeypatch.setattr("app.workflow.openai_policy.AsyncOpenAI", lambda **kwargs: FakeClient())
    policy_agent = OpenAICompatiblePolicyInterpretationAgent(
        api_key=SecretStr("local-test-key"),
        base_url=_BASE_URL,
        model=_MODEL,
        policy_loader=load_policy,
    )
    agents = MockClaimAgents(policy_interpretation_adapter=policy_agent)
    graph = build_claim_graph(agents, MemorySaver())

    async def exercise() -> dict:
        try:
            return await graph.ainvoke(
                _claim_state(),
                config={"configurable": {"thread_id": "policy-agent-graph"}},
            )
        finally:
            await agents.aclose()

    result = asyncio.run(exercise())

    assert result["policy_result"]["eligible"] is True
    assert result["policy_result"]["coverage_summary"] == "Active comprehensive coverage."
    assert result["settlement_result"]["status"] == "succeeded"


def test_policy_eligibility_rejects_missing_or_out_of_period_incident_dates() -> None:
    missing_eligible, missing_flags = _policy_facts(incident_date=None).eligibility
    outside_eligible, outside_flags = _policy_facts(
        incident_date=date(2024, 12, 31)
    ).eligibility

    assert missing_eligible is False
    assert missing_flags == ["incident_date_missing"]
    assert outside_eligible is False
    assert outside_flags == ["incident_outside_policy_period"]


def test_policy_facts_loader_scopes_lookup_to_customer(monkeypatch) -> None:
    policy_record = SimpleNamespace(
        status="active",
        coverage_type="comprehensive",
        start_date=date(2025, 1, 1),
        end_date=date(2027, 1, 1),
        coverage_limit=Decimal("500000.00"),
        deductible=Decimal("1000.00"),
        verification_status=INDEPENDENTLY_VERIFIED_POLICY_STATUS,
        zero_dep=True,
        vehicle_make="Tata",
        vehicle_model="Nexon",
        vehicle_year=2022,
        vehicle_registration="MH12AB1234",
    )

    class FakeSessionContext:
        async def __aenter__(self):
            return object()

        async def __aexit__(self, exc_type, exc, traceback):
            return None

    class FakeSessionFactory:
        def __call__(self):
            return FakeSessionContext()

    async def get_policy(policy_number, customer_id):
        assert policy_number == "POL001"
        assert customer_id == 7
        return policy_record

    monkeypatch.setattr(
        "app.workflow.policy_facts.PolicyRepository",
        lambda session: SimpleNamespace(get_by_number_for_customer=get_policy),
    )
    loader = ClaimPolicyFactsLoader(FakeSessionFactory())

    facts = asyncio.run(loader.load(_claim_state()))

    assert facts.policy_status == "active"
    assert facts.incident_date == date(2026, 11, 20)
    assert facts.zero_depreciation is True


def test_missing_policy_is_an_explicit_failure(monkeypatch) -> None:
    class FakeSessionContext:
        async def __aenter__(self):
            return object()

        async def __aexit__(self, exc_type, exc, traceback):
            return None

    class FakeSessionFactory:
        def __call__(self):
            return FakeSessionContext()

    async def get_missing_policy(policy_number, customer_id):
        return None

    monkeypatch.setattr(
        "app.workflow.policy_facts.PolicyRepository",
        lambda session: SimpleNamespace(get_by_number_for_customer=get_missing_policy),
    )
    loader = ClaimPolicyFactsLoader(FakeSessionFactory())

    try:
        asyncio.run(loader.load(_claim_state()))
    except AgentExecutionError as error:
        assert error.code == "policy_not_found"
    else:
        raise AssertionError("A missing policy must fail explicitly.")

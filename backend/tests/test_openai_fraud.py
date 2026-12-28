import asyncio
import json
from types import SimpleNamespace

from pydantic import SecretStr

from app.workflow.agents import AgentExecutionError
from app.workflow.openai_fraud import OpenAICompatibleFraudAnalysisAgent


def _state() -> dict:
    return {
        "claim_id": 41,
        "customer_id": 7,
        "workflow_run_id": "run-41",
        "thread_id": "thread-41",
        "graph_version": "demo-v1",
        "state_schema_version": 1,
        "policy_number": "POL001",
        "incident_at": "2026-11-20T10:00:00",
        "description": "A road collision damaged the front bumper.",
        "evidence_refs": [],
        "reported_repair_amount": 15_000.0,
        "intake_result": {
            "status": "succeeded",
            "normalized_description": "A road collision damaged the front bumper.",
        },
        "policy_result": {
            "status": "succeeded",
            "eligible": True,
            "behavior_flags": [],
        },
        "damage_result": {
            "status": "succeeded",
            "damaged_parts": ["bumper"],
            "severity": "moderate",
            "confidence": 0.9,
        },
        "claim_history": {"status": "succeeded", "prior_claim_count": 0},
        "estimate_validation": {
            "status": "succeeded",
            "expected_amount": 15_000.0,
            "reported_amount": 15_000.0,
            "variance_score": 0.0,
            "unpriced_parts": [],
        },
        "errors": [],
    }


def test_fraud_model_output_aliases_normalize_before_schema_validation(monkeypatch) -> None:
    class FakeCompletions:
        async def create(self, **kwargs):
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content=json.dumps(
                                {
                                    "anomaly_indicators": [
                                        "damage does not match description",
                                        "none",
                                    ],
                                    "summary": (
                                        "The visible damage differs from the reported "
                                        "incident description."
                                    ),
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

    monkeypatch.setattr(
        "app.workflow.openai_fraud.AsyncOpenAI",
        lambda **kwargs: FakeClient(),
    )
    agent = OpenAICompatibleFraudAnalysisAgent(
        api_key=SecretStr("local-test-key"),
        base_url="https://example.test/v1",
        model="claude-sonnet-5",
    )

    state = _state()
    state["description"] = "The customer says the front bumper was not damaged."
    state["intake_result"]["normalized_description"] = state["description"]
    try:
        result = asyncio.run(agent.fraud_analysis(state))
    finally:
        asyncio.run(agent.aclose())

    assert result["status"] == "succeeded"
    assert result["anomaly_indicators"] == ["description_damage_mismatch"]


def test_fraud_prompt_receives_repair_parts_but_not_estimate_prices(monkeypatch) -> None:
    captured: dict = {}

    class FakeCompletions:
        async def create(self, **kwargs):
            captured.update(kwargs)
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content=json.dumps(
                                {
                                    "anomaly_indicators": [],
                                    "summary": "No supported evidence mismatch was found.",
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

    monkeypatch.setattr(
        "app.workflow.openai_fraud.AsyncOpenAI",
        lambda **kwargs: FakeClient(),
    )
    agent = OpenAICompatibleFraudAnalysisAgent(
        api_key=SecretStr("local-test-key"),
        base_url="https://example.test/v1",
        model="claude-sonnet-5",
    )
    state = _state()
    state["estimate_validation"]["variance_score"] = 99.0
    state["estimate_extraction"] = {
        "status": "succeeded",
        "line_items": [
            {
                "category": "part",
                "normalized_part_key": "BUMPER",
                "line_total": 99_999,
            }
        ],
    }

    try:
        asyncio.run(agent.fraud_analysis(state))
    finally:
        asyncio.run(agent.aclose())

    request_content = captured["messages"][1]["content"]
    assert "BUMPER" in request_content
    assert "variance_percentage" not in request_content
    assert "99.0" not in request_content
    assert "99999" not in request_content


def test_fraud_model_cannot_flag_severity_vs_low_speed_as_description_mismatch(
    monkeypatch,
) -> None:
    class FakeCompletions:
        async def create(self, **kwargs):
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content=json.dumps(
                                {
                                    "anomaly_indicators": ["description_damage_mismatch"],
                                    "summary": (
                                        "Low-speed contact and a drivable vehicle "
                                        "conflict with severe bumper damage."
                                    ),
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

    monkeypatch.setattr(
        "app.workflow.openai_fraud.AsyncOpenAI",
        lambda **kwargs: FakeClient(),
    )
    agent = OpenAICompatibleFraudAnalysisAgent(
        api_key=SecretStr("local-test-key"),
        base_url="https://example.test/v1",
        model="claude-sonnet-5",
    )
    state = _state()
    state["description"] = (
        "Low-speed collision damaged the front bumper. The vehicle remained "
        "drivable and there were no injuries."
    )
    state["damage_result"]["severity"] = "severe"

    try:
        result = asyncio.run(agent.fraud_analysis(state))
    finally:
        asyncio.run(agent.aclose())

    assert result["anomaly_indicators"] == []
    assert "was suppressed" in result["summary"]


def test_fraud_agent_does_not_silently_discard_document_mismatch_findings(monkeypatch) -> None:
    class FakeCompletions:
        async def create(self, **kwargs):
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content=json.dumps(
                                {
                                    "anomaly_indicators": ["document_damage_mismatch"],
                                    "summary": (
                                        "The description denies fog-lamp damage, but the "
                                        "garage estimate includes fog-lamp replacement."
                                    ),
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

    monkeypatch.setattr(
        "app.workflow.openai_fraud.AsyncOpenAI",
        lambda **kwargs: FakeClient(),
    )
    agent = OpenAICompatibleFraudAnalysisAgent(
        api_key=SecretStr("local-test-key"),
        base_url="https://example.test/v1",
        model="claude-sonnet-5",
    )
    state = _state()
    state["description"] = "The fog lamp was not damaged in the collision."
    state["intake_result"]["normalized_description"] = state["description"]
    state["estimate_extraction"] = {
        "status": "succeeded",
        "line_items": [
            {
                "category": "part",
                "normalized_part_key": "FOG_LAMP",
                "line_total": 2500,
            }
        ],
    }

    try:
        result = asyncio.run(agent.fraud_analysis(state))
    finally:
        asyncio.run(agent.aclose())

    assert result["anomaly_indicators"] == ["document_damage_mismatch"]
    assert "description denies fog-lamp damage" in result["summary"]


def test_fraud_model_rejects_unknown_indicators(monkeypatch) -> None:
    class FakeCompletions:
        async def create(self, **kwargs):
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content=json.dumps(
                                {
                                    "anomaly_indicators": ["critical"],
                                    "summary": (
                                        "No supported cross-evidence inconsistency was found."
                                    ),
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

    monkeypatch.setattr(
        "app.workflow.openai_fraud.AsyncOpenAI",
        lambda **kwargs: FakeClient(),
    )
    agent = OpenAICompatibleFraudAnalysisAgent(
        api_key=SecretStr("local-test-key"),
        base_url="https://example.test/v1",
        model="claude-sonnet-5",
    )

    try:
        asyncio.run(agent.fraud_analysis(_state()))
    except AgentExecutionError as error:
        assert error.code == "llm_invalid_output"
    else:
        raise AssertionError("Unknown indicators must fail schema validation.")
    finally:
        asyncio.run(agent.aclose())


def test_fraud_analysis_without_api_key_fails_explicitly() -> None:
    agent = OpenAICompatibleFraudAnalysisAgent(
        api_key=None,
        base_url="https://example.test/v1",
        model="claude-sonnet-5",
    )

    try:
        asyncio.run(agent.fraud_analysis(_state()))
    except AgentExecutionError as error:
        assert error.code == "llm_api_key_missing"
    else:
        raise AssertionError("Missing credentials must not produce a mock analysis.")


def test_fraud_analysis_retries_truncated_json_once(monkeypatch) -> None:
    requests: list[dict] = []
    responses = [
        ('{"anomaly_indicators": [], "summary": "truncated', "length"),
        (
            json.dumps(
                {
                    "anomaly_indicators": [],
                    "summary": "No supported cross-evidence inconsistencies were identified.",
                }
            ),
            "stop",
        ),
    ]

    class FakeCompletions:
        async def create(self, **kwargs):
            requests.append(kwargs)
            content, finish_reason = responses.pop(0)
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(content=content),
                        finish_reason=finish_reason,
                    )
                ]
            )

    class FakeClient:
        chat = SimpleNamespace(completions=FakeCompletions())

        async def close(self) -> None:
            return None

    monkeypatch.setattr("app.workflow.openai_fraud.AsyncOpenAI", lambda **kwargs: FakeClient())
    agent = OpenAICompatibleFraudAnalysisAgent(
        api_key=SecretStr("local-test-key"),
        base_url="https://example.test/v1",
        model="claude-sonnet-5",
    )

    try:
        result = asyncio.run(agent.fraud_analysis(_state()))
    finally:
        asyncio.run(agent.aclose())

    assert result["status"] == "succeeded"
    assert result["anomaly_indicators"] == []
    assert [request["max_tokens"] for request in requests] == [1200, 2200]

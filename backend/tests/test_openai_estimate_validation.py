import asyncio
import json
from types import SimpleNamespace

from pydantic import SecretStr

from app.workflow.agents import AgentExecutionError
from app.workflow.openai_estimate_validation import (
    OpenAICompatibleEstimateValidationAgent,
)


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
        "damage_result": {
            "status": "succeeded",
            "damaged_parts": ["bumper"],
            "severity": "moderate",
            "confidence": 0.9,
        },
        "estimate_validation": {
            "status": "succeeded",
            "expected_amount": 15_000.0,
            "reported_amount": 15_000.0,
            "variance_score": 0.0,
            "repair_cost_version": "seed-v1",
            "unpriced_parts": [],
        },
        "errors": [],
    }


def test_estimate_model_only_summarizes_deterministic_comparison(monkeypatch) -> None:
    captured: dict[str, object] = {}

    class FakeCompletions:
        async def create(self, **kwargs):
            captured["request"] = kwargs
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content=json.dumps(
                                {"summary": "The reported amount matches the reference cost."}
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
        "app.workflow.openai_estimate_validation.AsyncOpenAI",
        lambda **kwargs: FakeClient(),
    )
    agent = OpenAICompatibleEstimateValidationAgent(
        api_key=SecretStr("local-test-key"),
        base_url="https://example.test/v1",
        model="claude-sonnet-5",
    )

    try:
        result = asyncio.run(agent.summarize_estimate_validation(_state()))
    finally:
        asyncio.run(agent.aclose())

    assert result == {
        "status": "succeeded",
        "summary": "The reported amount matches the reference cost.",
    }
    request = captured["request"]
    assert request["model"] == "claude-sonnet-5"
    assert request["response_format"] == {"type": "json_object"}
    assert "expected_amount_inr" in request["messages"][1]["content"]
    assert "Do not" in request["messages"][0]["content"]


def test_estimate_summary_without_api_key_fails_explicitly() -> None:
    agent = OpenAICompatibleEstimateValidationAgent(
        api_key=None,
        base_url="https://example.test/v1",
        model="claude-sonnet-5",
    )

    try:
        asyncio.run(agent.summarize_estimate_validation(_state()))
    except AgentExecutionError as error:
        assert error.code == "llm_api_key_missing"
    else:
        raise AssertionError("Missing credentials must not produce a mock summary.")


def test_estimate_summary_retries_truncated_json_once(monkeypatch) -> None:
    requests: list[dict] = []
    responses = [
        ('```json\n{"summary":"partial', "length"),
        (
            json.dumps({"summary": "The comparison is incomplete and requires human review."}),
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

    monkeypatch.setattr(
        "app.workflow.openai_estimate_validation.AsyncOpenAI",
        lambda **kwargs: FakeClient(),
    )
    agent = OpenAICompatibleEstimateValidationAgent(
        api_key=SecretStr("local-test-key"),
        base_url="https://example.test/v1",
        model="claude-sonnet-5",
    )

    try:
        result = asyncio.run(agent.summarize_estimate_validation(_state()))
    finally:
        asyncio.run(agent.aclose())

    assert result["status"] == "succeeded"
    assert len(requests) == 2
    assert [request["max_tokens"] for request in requests] == [512, 1024]

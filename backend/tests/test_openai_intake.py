import asyncio
import json
import logging
from types import SimpleNamespace

import httpx
import pytest
from langgraph.checkpoint.memory import MemorySaver
from openai import APIConnectionError, RateLimitError
from pydantic import SecretStr

from app.core.config import Settings
from app.workflow.agents import AgentExecutionError, MockClaimAgents
from app.workflow.graph import build_claim_graph
from app.workflow.openai_intake import OpenAICompatibleClaimIntakeAgent
from app.workflow.schemas import ClaimWorkflowInput

_BASE_URL = "https://openai.generative.engine.capgemini.com/v1"
_MODEL = "gemini-2.5-flash"


def _claim_state() -> dict:
    return ClaimWorkflowInput.model_validate(
        {
            "claim_id": 41,
            "customer_id": 7,
            "policy_number": "pol001",
            "description": "A road collision damaged the front bumper.",
            "evidence_refs": [
                {"evidence_id": 101, "kind": "image"},
                {"evidence_id": 102, "kind": "garage_estimate"},
            ],
            "reported_repair_amount": 15_000,
        }
    ).to_state("run-41", "thread-41")


def test_llm_settings_load_from_env_without_exposing_api_key(monkeypatch) -> None:
    monkeypatch.setenv("APP_LLM_API_KEY", "local-test-key")
    monkeypatch.setenv("APP_LLM_BASE_URL", _BASE_URL)
    monkeypatch.setenv("APP_CLAIM_INTAKE_MODEL", _MODEL)
    monkeypatch.setenv("APP_DAMAGE_ASSESSMENT_MODEL", "qwen.qwen3-vl-235b-a22b")
    monkeypatch.setenv("APP_POLICY_INTERPRETATION_MODEL", "policy-model-test")
    monkeypatch.setenv("APP_ESTIMATE_VALIDATION_MODEL", "estimate-model-test")
    monkeypatch.setenv("APP_FRAUD_ANALYSIS_MODEL", "fraud-model-test")
    monkeypatch.setenv("APP_AGENT_TRACE_ENABLED", "true")

    settings = Settings(_env_file=None)

    assert settings.llm_api_key is not None
    assert settings.llm_api_key.get_secret_value() == "local-test-key"
    assert "local-test-key" not in repr(settings.llm_api_key)
    assert settings.llm_base_url == _BASE_URL
    assert settings.claim_intake_model == _MODEL
    assert settings.damage_assessment_model == "qwen.qwen3-vl-235b-a22b"
    assert settings.policy_interpretation_model == "policy-model-test"
    assert settings.estimate_validation_model == "estimate-model-test"
    assert settings.fraud_analysis_model == "fraud-model-test"
    assert settings.agent_trace_enabled is True


def test_intake_uses_compatible_chat_completions_and_validates_json(monkeypatch) -> None:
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
                                    "accident_type": "frontal collision",
                                    "normalized_description": (
                                        "A road collision damaged the front bumper."
                                    ),
                                }
                            )
                        )
                    )
                ]
            )

    class FakeClient:
        chat = SimpleNamespace(completions=FakeCompletions())

        async def close(self) -> None:
            return None

    fake_client = FakeClient()
    monkeypatch.setattr(
        "app.workflow.openai_intake.AsyncOpenAI",
        lambda **kwargs: captured.update(client_config=kwargs) or fake_client,
    )
    agent = OpenAICompatibleClaimIntakeAgent(
        api_key=SecretStr("local-test-key"),
        base_url=_BASE_URL,
        model=_MODEL,
    )

    result = asyncio.run(agent.claim_intake(_claim_state()))

    request = captured["request"]
    assert result == {
        "status": "succeeded",
        "accident_type": "collision",
        "normalized_description": "A road collision damaged the front bumper.",
    }
    assert captured["client_config"]["api_key"] == "local-test-key"
    assert captured["client_config"]["base_url"] == _BASE_URL
    assert captured["client_config"]["max_retries"] == 0
    assert request["model"] == _MODEL
    assert request["temperature"] == 0
    assert request["response_format"] == {"type": "json_object"}
    assert "document_text" not in request["messages"][1]["content"]
    asyncio.run(agent.aclose())


def test_truncated_intake_response_retries_once_with_a_larger_token_budget(monkeypatch) -> None:
    token_limits: list[int] = []

    class FakeCompletions:
        async def create(self, **kwargs):
            token_limits.append(kwargs["max_tokens"])
            content = (
                "{"
                if len(token_limits) == 1
                else json.dumps(
                    {
                        "accident_type": "collision",
                        "normalized_description": (
                            "A road collision damaged the front bumper."
                        ),
                    }
                )
            )
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(content=content),
                        finish_reason="length" if len(token_limits) == 1 else "stop",
                    )
                ]
            )

    class FakeClient:
        chat = SimpleNamespace(completions=FakeCompletions())

        async def close(self) -> None:
            return None

    monkeypatch.setattr("app.workflow.openai_intake.AsyncOpenAI", lambda **kwargs: FakeClient())
    agent = OpenAICompatibleClaimIntakeAgent(
        api_key=SecretStr("local-test-key"),
        base_url=_BASE_URL,
        model=_MODEL,
    )

    try:
        result = asyncio.run(agent.claim_intake(_claim_state()))
    finally:
        asyncio.run(agent.aclose())

    assert token_limits == [512, 1024]
    assert result["status"] == "succeeded"
    assert result["accident_type"] == "collision"


def test_intake_normalizes_vehicle_theft_category(monkeypatch) -> None:
    class FakeCompletions:
        async def create(self, **kwargs):
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content=json.dumps(
                                {
                                    "accident_type": "vehicle theft",
                                    "normalized_description": (
                                        "The customer reported that the vehicle was stolen."
                                    ),
                                }
                            )
                        )
                    )
                ]
            )

    class FakeClient:
        chat = SimpleNamespace(completions=FakeCompletions())

        async def close(self) -> None:
            return None

    monkeypatch.setattr("app.workflow.openai_intake.AsyncOpenAI", lambda **kwargs: FakeClient())
    agent = OpenAICompatibleClaimIntakeAgent(
        api_key=SecretStr("local-test-key"),
        base_url=_BASE_URL,
        model=_MODEL,
    )

    try:
        result = asyncio.run(agent.claim_intake(_claim_state()))
    finally:
        asyncio.run(agent.aclose())

    assert result["accident_type"] == "theft"


def test_missing_api_key_uses_original_description_as_audited_fallback() -> None:
    agents = MockClaimAgents(
        claim_intake_adapter=OpenAICompatibleClaimIntakeAgent(
            api_key=None,
            base_url=_BASE_URL,
            model=_MODEL,
        )
    )
    with pytest.raises(AgentExecutionError) as error:
        asyncio.run(agents.claim_intake(_claim_state()))
    assert error.value.code == "llm_api_key_missing"

    graph = build_claim_graph(agents, MemorySaver())
    result = asyncio.run(
        graph.ainvoke(_claim_state(), config={"configurable": {"thread_id": "missing-key"}})
    )
    assert result["workflow_status"] == "completed"
    assert result["route"] == "auto_approve"
    assert result["intake_result"]["status"] == "degraded"
    assert any(item["code"] == "llm_api_key_missing" for item in result["warnings"])


def test_invalid_model_json_fails_explicitly_and_traces_reason(monkeypatch, caplog) -> None:
    class FakeCompletions:
        async def create(self, **kwargs):
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(content='{"accident_type":"unknown"}'),
                        finish_reason="stop",
                    )
                ]
            )

    class FakeClient:
        chat = SimpleNamespace(completions=FakeCompletions())

        async def close(self) -> None:
            return None

    monkeypatch.setattr("app.workflow.openai_intake.AsyncOpenAI", lambda **kwargs: FakeClient())
    agent = OpenAICompatibleClaimIntakeAgent(
        api_key=SecretStr("local-test-key"),
        base_url=_BASE_URL,
        model=_MODEL,
        trace_enabled=True,
    )
    caplog.set_level(logging.INFO, logger="app.workflow.trace")

    with pytest.raises(AgentExecutionError) as error:
        asyncio.run(agent.claim_intake(_claim_state()))

    assert error.value.code == "llm_invalid_output"
    assert any(
        "provider_invalid_output" in record.message
        and "normalized_description" in record.message
        for record in caplog.records
    )
    asyncio.run(agent.aclose())


def test_rate_limit_is_retryable_and_provider_details_are_not_exposed(monkeypatch) -> None:
    request = httpx.Request("POST", f"{_BASE_URL}/chat/completions")
    response = httpx.Response(429, request=request)
    rate_limit_error = RateLimitError(
        "private platform response",
        response=response,
        body={"error": "private platform response"},
    )

    class FakeCompletions:
        async def create(self, **kwargs):
            raise rate_limit_error

    class FakeClient:
        chat = SimpleNamespace(completions=FakeCompletions())

        async def close(self) -> None:
            return None

    monkeypatch.setattr("app.workflow.openai_intake.AsyncOpenAI", lambda **kwargs: FakeClient())
    agent = OpenAICompatibleClaimIntakeAgent(
        api_key=SecretStr("local-test-key"),
        base_url=_BASE_URL,
        model=_MODEL,
    )

    with pytest.raises(AgentExecutionError) as error:
        asyncio.run(agent.claim_intake(_claim_state()))

    assert error.value.code == "llm_provider_error"
    assert error.value.retryable is True
    assert "private platform response" not in str(error.value)
    asyncio.run(agent.aclose())


def test_connection_error_is_retryable(monkeypatch) -> None:
    request = httpx.Request("POST", f"{_BASE_URL}/chat/completions")

    class FakeCompletions:
        async def create(self, **kwargs):
            raise APIConnectionError(request=request)

    class FakeClient:
        chat = SimpleNamespace(completions=FakeCompletions())

        async def close(self) -> None:
            return None

    monkeypatch.setattr("app.workflow.openai_intake.AsyncOpenAI", lambda **kwargs: FakeClient())
    agent = OpenAICompatibleClaimIntakeAgent(
        api_key=SecretStr("local-test-key"),
        base_url=_BASE_URL,
        model=_MODEL,
    )

    with pytest.raises(AgentExecutionError) as error:
        asyncio.run(agent.claim_intake(_claim_state()))

    assert error.value.code == "llm_connection_error"
    assert error.value.retryable is True
    asyncio.run(agent.aclose())

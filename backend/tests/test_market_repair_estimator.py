import asyncio
import json
import logging
from types import SimpleNamespace

import pytest
from pydantic import SecretStr

from app.workflow.agents import AgentExecutionError
from app.workflow.market_repair_estimator import OpenAICompatibleMarketRepairEstimator


class _FakeTavilyResponse:
    def __init__(self, content: str) -> None:
        self.content = content

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return {
            "results": [
                {
                    "title": "Public repair price reference",
                    "url": "https://example.test/repair-price",
                    "content": self.content,
                }
            ]
        }


class _FakeTavilyClient:
    def __init__(
        self,
        response_text: str = "BUMPER and labor prices: ₹15,000 to ₹18,000.",
    ) -> None:
        self.requests: list[dict] = []
        self.response_text = response_text

    async def post(self, url: str, *, json: dict) -> _FakeTavilyResponse:
        self.requests.append(json)
        return _FakeTavilyResponse(self.response_text)

    async def aclose(self) -> None:
        return None


class _FakeModel:
    def __init__(self, response: object | list[tuple[object, str]]) -> None:
        self.responses = [(response, "stop")] if isinstance(response, str) else response
        self.request: dict | None = None
        self.requests: list[dict] = []
        self.response_index = 0

    async def create(self, **kwargs):
        self.request = kwargs
        self.requests.append(kwargs)
        content, finish_reason = self.responses[min(self.response_index, len(self.responses) - 1)]
        self.response_index += 1
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content=content),
                    finish_reason=finish_reason,
                )
            ]
        )


def _range_json(*, scopes: tuple[str, ...] = ("part:BUMPER", "labor:2")) -> str:
    return json.dumps(
        {
            "ranges": [
                {
                    "scope": scope,
                    "minimum": 15_000,
                    "maximum": 18_000,
                    "source_ids": [
                        "garage_parts-1" if scope.startswith("part:") else "garage_charges-1"
                    ],
                }
                for scope in scopes
            ]
        }
    )


def _agent(
    model: _FakeModel,
    *,
    response_text: str = "BUMPER and labor prices: ₹15,000 to ₹18,000.",
) -> tuple[OpenAICompatibleMarketRepairEstimator, _FakeTavilyClient]:
    tavily = _FakeTavilyClient(response_text)
    agent = OpenAICompatibleMarketRepairEstimator(
        api_key=SecretStr("test-llm-key"),
        tavily_api_key=SecretStr("test-tavily-key"),
        base_url="https://llm.example.test/v1",
        model="test-market-model",
    )
    unused_http_client = agent._http
    agent._http = tavily

    async def close_model() -> None:
        return None

    agent._client = SimpleNamespace(
        chat=SimpleNamespace(completions=model),
        close=close_model,
    )
    agent._unused_http_client = unused_http_client
    return agent, tavily


def _state() -> dict:
    return {
        "vehicle_make": "Tata",
        "vehicle_model": "Nexon",
        "vehicle_year": 2022,
        "damage_result": {
            "status": "succeeded",
            "damaged_parts": ["HEADLIGHT", "HOOD"],
        },
        "estimate_extraction": {
            "status": "succeeded",
            "line_items": [
                {
                    "description": "Front bumper replacement",
                    "category": "part",
                    "normalized_part_key": "BUMPER",
                    "quantity": 2,
                    "line_total": 30_000,
                },
                {
                    "description": "Denting labor",
                    "category": "labor",
                    "normalized_part_key": None,
                    "quantity": None,
                    "line_total": 2_000,
                },
                {
                    "description": "GST",
                    "category": "tax",
                    "normalized_part_key": None,
                    "quantity": None,
                    "line_total": 2_700,
                },
                {
                    "description": "Garage discount",
                    "category": "discount",
                    "normalized_part_key": None,
                    "quantity": None,
                    "line_total": 500,
                },
            ],
        },
    }


def test_market_estimator_prices_only_garage_lines_and_aggregates_deterministically() -> None:
    model = _FakeModel(_range_json())
    agent, tavily = _agent(model)

    async def exercise():
        try:
            return await agent.estimate_market_repair_cost(_state())
        finally:
            await agent.aclose()
            await agent._unused_http_client.aclose()

    result = asyncio.run(exercise())

    assert len(tavily.requests) == 2
    assert all("2022 Tata Nexon" in request["query"] for request in tavily.requests)
    assert all(request["max_results"] == 3 for request in tavily.requests)
    assert any("BUMPER" in request["query"] for request in tavily.requests)
    assert any("Denting labor" in request["query"] for request in tavily.requests)
    assert all(
        "HEADLIGHT" not in request["query"] and "HOOD" not in request["query"]
        for request in tavily.requests
    )
    assert result["part_keys"] == ["BUMPER"]
    assert result["expected_min"] == 47_200
    assert result["expected_max"] == 56_200
    assert result["evidence_coverage"] == 1
    assert result["cost_breakdown"] == {
        "parts": {"minimum": 30_000, "maximum": 36_000},
        "labor": {"minimum": 15_000, "maximum": 18_000},
        "tax": {"minimum": 2_700, "maximum": 2_700},
        "discount": {"minimum": -500, "maximum": -500},
    }
    request_content = model.request["messages"][1]["content"]
    assert "HEADLIGHT" not in request_content
    assert "policy_number" not in request_content
    assert "confidence" not in result


def test_market_estimator_does_not_depend_on_damage_analysis() -> None:
    model = _FakeModel(_range_json())
    agent, _ = _agent(model)
    state = _state()
    del state["damage_result"]

    async def exercise():
        try:
            return await agent.estimate_market_repair_cost(state)
        finally:
            await agent.aclose()
            await agent._unused_http_client.aclose()

    result = asyncio.run(exercise())

    assert result["status"] == "succeeded"
    assert result["part_keys"] == ["BUMPER"]


def test_market_estimator_reports_partial_coverage_and_no_partial_total() -> None:
    model = _FakeModel(_range_json(scopes=("part:BUMPER",)))
    agent, _ = _agent(model)

    async def exercise():
        try:
            return await agent.estimate_market_repair_cost(_state())
        finally:
            await agent.aclose()
            await agent._unused_http_client.aclose()

    result = asyncio.run(exercise())

    assert result["evidence_coverage"] == 0.5
    assert result["expected_min"] is None
    assert result["expected_max"] is None
    assert result["uncovered_scopes"] == ["labor:2"]
    assert result["cost_breakdown"] == {
        "parts": {"minimum": 30_000, "maximum": 36_000},
        "tax": {"minimum": 2_700, "maximum": 2_700},
        "discount": {"minimum": -500, "maximum": -500},
    }


def test_market_estimator_discards_prices_not_present_in_cited_evidence() -> None:
    model = _FakeModel(_range_json(scopes=("part:BUMPER",)))
    agent, _ = _agent(model, response_text="The repair is usually affordable.")

    async def exercise():
        try:
            return await agent.estimate_market_repair_cost(_state())
        finally:
            await agent.aclose()
            await agent._unused_http_client.aclose()

    result = asyncio.run(exercise())

    assert result["evidence_coverage"] == 0
    assert result["uncovered_scopes"] == ["part:BUMPER", "labor:2"]
    assert result["expected_min"] is None


def test_market_estimator_rejects_citations_outside_the_researched_scope() -> None:
    payload = json.loads(_range_json(scopes=("part:BUMPER",)))
    payload["ranges"][0]["source_ids"] = ["garage_charges-1"]
    model = _FakeModel(json.dumps(payload))
    agent, _ = _agent(model)

    async def exercise():
        try:
            await agent.estimate_market_repair_cost(_state())
        finally:
            await agent.aclose()
            await agent._unused_http_client.aclose()

    with pytest.raises(AgentExecutionError) as error:
        asyncio.run(exercise())

    assert error.value.code == "market_estimate_citations_invalid"


def test_market_estimator_retries_truncated_json_once_with_larger_budget() -> None:
    model = _FakeModel([("{", "length"), (_range_json(), "stop")])
    agent, _ = _agent(model)

    async def exercise():
        try:
            return await agent.estimate_market_repair_cost(_state())
        finally:
            await agent.aclose()
            await agent._unused_http_client.aclose()

    result = asyncio.run(exercise())

    assert result["status"] == "succeeded"
    assert len(model.requests) == 2
    assert [request["max_tokens"] for request in model.requests] == [1024, 2048]


def test_market_estimator_reports_final_truncation_as_retryable() -> None:
    model = _FakeModel([("{", "length"), ("{", "length")])
    agent, _ = _agent(model)

    async def exercise():
        try:
            await agent.estimate_market_repair_cost(_state())
        finally:
            await agent.aclose()
            await agent._unused_http_client.aclose()

    with pytest.raises(AgentExecutionError) as error:
        asyncio.run(exercise())

    assert error.value.code == "market_estimate_output_truncated"
    assert error.value.retryable is True
    assert len(model.requests) == 2


def test_market_estimator_traces_empty_truncated_responses(caplog) -> None:
    model = _FakeModel([("", "length"), ("", "length")])
    agent, _ = _agent(model)
    agent._trace_enabled = True
    caplog.set_level(logging.INFO, logger="app.workflow.trace")

    async def exercise():
        try:
            await agent.estimate_market_repair_cost(_state())
        finally:
            await agent.aclose()
            await agent._unused_http_client.aclose()

    with pytest.raises(AgentExecutionError) as error:
        asyncio.run(exercise())

    assert error.value.code == "market_estimate_output_truncated"
    events = [
        json.loads(record.message.split("AGENT_TRACE ", 1)[1])
        for record in caplog.records
        if "AGENT_TRACE " in record.message
    ]
    empty_response = next(
        event
        for event in events
        if event["event"] == "provider_empty_output" and event["payload"]["attempt_number"] == 2
    )
    assert empty_response["payload"]["finish_reason"] == "length"
    assert empty_response["payload"]["max_tokens"] == 2048


def test_market_estimator_reads_text_blocks_from_compatible_provider() -> None:
    model = _FakeModel(
        [
            (
                [{"type": "text", "text": _range_json()}],
                "stop",
            )
        ]
    )
    agent, _ = _agent(model)

    async def exercise():
        try:
            return await agent.estimate_market_repair_cost(_state())
        finally:
            await agent.aclose()
            await agent._unused_http_client.aclose()

    result = asyncio.run(exercise())
    assert result["status"] == "succeeded"

import asyncio
import json
import logging
from decimal import Decimal
from types import SimpleNamespace

import httpx
from langgraph.checkpoint.memory import MemorySaver
from openai import BadRequestError
from pydantic import SecretStr

from app.evidence.storage import LocalEvidenceStorage
from app.workflow.agents import AgentExecutionError, MockClaimAgents
from app.workflow.evidence_images import ClaimEvidenceImageLoader, EvidenceImage
from app.workflow.graph import build_claim_graph
from app.workflow.openai_damage import OpenAICompatibleDamageAssessmentAgent
from app.workflow.openai_intake import OpenAICompatibleClaimIntakeAgent
from app.workflow.repair_costs import RepairCostCatalog
from app.workflow.schemas import ClaimWorkflowInput

_BASE_URL = "https://example.invalid/v1"
_INTAKE_MODEL = "gemini-2.5-flash"
_DAMAGE_MODEL = "qwen.qwen3-vl-235b-a22b"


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


def test_intake_and_damage_models_run_together_and_trace_agent_io(monkeypatch, caplog) -> None:
    captured: dict[str, dict[str, object]] = {}

    def fake_openai_client(response_content: str):
        class FakeCompletions:
            async def create(self, **kwargs):
                captured[kwargs["model"]] = kwargs
                return SimpleNamespace(
                    choices=[
                        SimpleNamespace(
                            message=SimpleNamespace(content=response_content),
                            finish_reason="stop",
                        )
                    ]
                )

        class FakeClient:
            chat = SimpleNamespace(completions=FakeCompletions())

            async def close(self) -> None:
                return None

        return FakeClient()

    monkeypatch.setattr(
        "app.workflow.openai_intake.AsyncOpenAI",
        lambda **kwargs: fake_openai_client(
            "```json\n"
            + json.dumps(
                {
                    "accident_type": "collision",
                    "normalized_description": "Collision damage is visible on the front bumper.",
                }
            )
            + "\n```"
        ),
    )
    monkeypatch.setattr(
        "app.workflow.openai_damage.AsyncOpenAI",
        lambda **kwargs: fake_openai_client(
            "```json\n"
            + json.dumps(
                {
                    "damaged_parts": ["front bumper", "headlamp", "left fender"],
                    "severity": "high",
                    "confidence": 0.91,
                }
            )
            + "\n```"
        ),
    )

    class FakeImageLoader:
        async def load_images(self, state):
            assert state["claim_id"] == 41
            return [
                EvidenceImage(
                    evidence_id=101,
                    mime_type="image/jpeg",
                    content=b"\xff\xd8\xffsynthetic-image",
                )
            ]

    async def load_catalog():
        return RepairCostCatalog(
            prices={
                "BUMPER": Decimal("15000.00"),
                "HEADLIGHT": Decimal("20000.00"),
                "FENDER": Decimal("12000.00"),
            },
            version="catalog-v2",
        )

    agents = MockClaimAgents(
        claim_intake_adapter=OpenAICompatibleClaimIntakeAgent(
            api_key=SecretStr("local-test-key"),
            base_url=_BASE_URL,
            model=_INTAKE_MODEL,
            trace_enabled=True,
        ),
        damage_assessment_adapter=OpenAICompatibleDamageAssessmentAgent(
            api_key=SecretStr("local-test-key"),
            base_url=_BASE_URL,
            model=_DAMAGE_MODEL,
            image_loader=FakeImageLoader(),
            part_catalog_loader=load_catalog,
            trace_enabled=True,
        ),
    )
    caplog.set_level(logging.INFO, logger="app.workflow.trace")
    graph = build_claim_graph(agents, MemorySaver(), trace_enabled=True)

    async def exercise() -> dict:
        try:
            return await graph.ainvoke(
                _claim_state(),
                config={"configurable": {"thread_id": "both-models"}},
            )
        finally:
            await agents.aclose()

    result = asyncio.run(exercise())

    assert result["intake_result"]["normalized_description"] == (
        "Collision damage is visible on the front bumper."
    )
    assert result["damage_result"] == {
        "status": "succeeded",
        "damaged_parts": ["BUMPER", "HEADLIGHT", "FENDER"],
        "severity": "severe",
        "confidence": 0.91,
        "repair_cost_version": "catalog-v2",
    }

    damage_content = captured[_DAMAGE_MODEL]["messages"][1]["content"]
    assert captured[_INTAKE_MODEL]["response_format"] == {"type": "json_object"}
    assert captured[_DAMAGE_MODEL]["response_format"] == {"type": "json_object"}
    assert "Collision damage is visible on the front bumper." in damage_content[0]["text"]
    assert damage_content[1]["text"] == "Image evidence ID: 101"
    assert damage_content[2]["image_url"]["url"].startswith("data:image/jpeg;base64,")

    trace_messages = [record.message for record in caplog.records]
    assert any("AGENT_TRACE" in message and _INTAKE_MODEL in message for message in trace_messages)
    assert any("AGENT_TRACE" in message and _DAMAGE_MODEL in message for message in trace_messages)
    trace_events = [
        json.loads(message.split("AGENT_TRACE ", 1)[1])
        for message in trace_messages
        if "AGENT_TRACE " in message
    ]
    intake_input = next(
        event
        for event in trace_events
        if event["agent"] == "claim_intake" and event["event"] == "input"
    )
    intake_request = next(
        event
        for event in trace_events
        if event["agent"] == "claim_intake" and event["event"] == "provider_request"
    )
    damage_request = next(
        event
        for event in trace_events
        if event["agent"] == "damage_assessment" and event["event"] == "provider_request"
    )
    assert intake_input["payload"]["description"]["redacted"] is True
    assert intake_request["payload"]["messages"][1]["content"]["redacted"] is True
    assert damage_request["payload"]["prompt"]["redacted"] is True
    assert not any(
        "Collision damage is visible on the front bumper." in message for message in trace_messages
    )
    assert any(
        '"event": "output"' in message and '"confidence": 0.91' in message
        for message in trace_messages
    )
    assert any('"image_data_logged": false' in message for message in trace_messages)


def test_damage_prompt_uses_dynamic_catalog_and_rejects_new_part(monkeypatch) -> None:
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
                                    "damaged_parts": ["rear bumper", "unlisted_panel"],
                                    "severity": "moderate",
                                    "confidence": 0.88,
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

    class FakeImageLoader:
        async def load_images(self, state):
            return [
                EvidenceImage(
                    evidence_id=101,
                    mime_type="image/jpeg",
                    content=b"\xff\xd8\xffsynthetic-image",
                )
            ]

    async def load_catalog():
        return RepairCostCatalog(
            prices={
                "BUMPER": Decimal("15000.00"),
                "FENDER": Decimal("12000.00"),
                "TAILLIGHT": Decimal("18000.00"),
            },
            version="catalog-v2",
        )

    monkeypatch.setattr("app.workflow.openai_damage.AsyncOpenAI", lambda **kwargs: FakeClient())
    agent = OpenAICompatibleDamageAssessmentAgent(
        api_key=SecretStr("local-test-key"),
        base_url=_BASE_URL,
        model=_DAMAGE_MODEL,
        image_loader=FakeImageLoader(),
        part_catalog_loader=load_catalog,
    )

    try:
        asyncio.run(agent.damage_assessment(_claim_state()))
    except AgentExecutionError as error:
        assert error.code == "llm_invalid_output"
    else:
        raise AssertionError("A part outside the catalog must fail.")
    finally:
        asyncio.run(agent.aclose())

    prompt = captured["request"]["messages"][1]["content"][0]["text"]
    assert "BUMPER" in prompt
    assert "FENDER" in prompt
    assert "TAILLIGHT" in prompt
    assert "FOG_LAMP" in prompt


def test_damage_assessment_rejects_malformed_model_output(monkeypatch) -> None:
    class FakeCompletions:
        async def create(self, **kwargs):
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content='{"damaged_parts":["bumper"],"severity":"extreme","confidence":2}'
                        ),
                        finish_reason="stop",
                    )
                ]
            )

    class FakeClient:
        chat = SimpleNamespace(completions=FakeCompletions())

        async def close(self) -> None:
            return None

    class FakeImageLoader:
        async def load_images(self, state):
            return [
                EvidenceImage(
                    evidence_id=101,
                    mime_type="image/jpeg",
                    content=b"\xff\xd8\xffsynthetic-image",
                )
            ]

    monkeypatch.setattr("app.workflow.openai_damage.AsyncOpenAI", lambda **kwargs: FakeClient())
    agent = OpenAICompatibleDamageAssessmentAgent(
        api_key=SecretStr("local-test-key"),
        base_url=_BASE_URL,
        model=_DAMAGE_MODEL,
        image_loader=FakeImageLoader(),
    )

    try:
        asyncio.run(agent.damage_assessment(_claim_state()))
    except AgentExecutionError as error:
        assert error.code == "llm_invalid_output"
    else:
        raise AssertionError("Invalid damage output should fail validation.")
    finally:
        asyncio.run(agent.aclose())


def test_damage_provider_error_is_traced_without_exposing_request(monkeypatch, caplog) -> None:
    request = httpx.Request("POST", f"{_BASE_URL}/chat/completions")
    response = httpx.Response(
        400,
        request=request,
        json={
            "error": {
                "type": "invalid_request_error",
                "code": "image_size_exceeded",
                "param": "messages",
                "message": "Image payload exceeded the provider limit.",
            }
        },
    )
    provider_error = BadRequestError(
        "Bad request",
        response=response,
        body=response.json(),
    )

    class FakeCompletions:
        async def create(self, **kwargs):
            raise provider_error

    class FakeClient:
        chat = SimpleNamespace(completions=FakeCompletions())

        async def close(self) -> None:
            return None

    class FakeImageLoader:
        async def load_images(self, state):
            return [
                EvidenceImage(
                    evidence_id=101,
                    mime_type="image/jpeg",
                    content=b"\xff\xd8\xffsynthetic-image",
                )
            ]

    monkeypatch.setattr("app.workflow.openai_damage.AsyncOpenAI", lambda **kwargs: FakeClient())
    caplog.set_level(logging.INFO, logger="app.workflow.trace")
    agent = OpenAICompatibleDamageAssessmentAgent(
        api_key=SecretStr("local-test-key"),
        base_url=_BASE_URL,
        model=_DAMAGE_MODEL,
        image_loader=FakeImageLoader(),
        trace_enabled=True,
    )

    try:
        asyncio.run(agent.damage_assessment(_claim_state()))
    except AgentExecutionError as error:
        assert error.code == "llm_provider_error"
    else:
        raise AssertionError("Provider errors should fail damage assessment.")
    finally:
        asyncio.run(agent.aclose())

    assert any(
        "provider_error" in record.message
        and "image_size_exceeded" in record.message
        and "400" in record.message
        for record in caplog.records
    )


def test_image_loader_reads_only_image_refs_for_claim(tmp_path, monkeypatch) -> None:
    async def exercise() -> None:
        storage = LocalEvidenceStorage(tmp_path)
        object_key = await storage.store(41, b"\xff\xd8\xffsynthetic-image", ".jpg")
        records = [
            SimpleNamespace(
                id=101,
                claim_id=41,
                object_key=object_key,
                mime_type="image/jpeg",
            )
        ]

        class FakeSessionContext:
            async def __aenter__(self):
                return object()

            async def __aexit__(self, exc_type, exc, traceback):
                return None

        class FakeSessionFactory:
            def __call__(self):
                return FakeSessionContext()

        async def list_images(claim_id: int):
            assert claim_id == 41
            return records

        monkeypatch.setattr(
            "app.workflow.evidence_images.EvidenceRepository",
            lambda session: SimpleNamespace(list_images=list_images),
        )
        loader = ClaimEvidenceImageLoader(FakeSessionFactory(), storage)

        loaded = await loader.load_images(_claim_state())

        assert loaded == [
            EvidenceImage(
                evidence_id=101,
                mime_type="image/jpeg",
                content=b"\xff\xd8\xffsynthetic-image",
            )
        ]

    asyncio.run(exercise())


def test_damage_assessment_extracts_vision_metadata_and_normalizes_aliases(monkeypatch) -> None:
    def fake_client():
        class FakeCompletions:
            async def create(self, **kwargs):
                return SimpleNamespace(
                    choices=[
                        SimpleNamespace(
                            message=SimpleNamespace(
                                content=json.dumps(
                                    {
                                        "damaged_parts": ["front bumper", "hood"],
                                        "severity": "moderate",
                                        "confidence": 0.87,
                                        "impact_zones": ["front_left"],
                                        "observed_vehicle_class": "Compact SUV",
                                        "image_quality": "blurry",
                                        "observed_registration": "mh 12 ab-1234",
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

        return FakeClient()

    class FakeImageLoader:
        async def load_images(self, state):
            return [
                EvidenceImage(
                    evidence_id=102,
                    mime_type="image/jpeg",
                    content=b"\xff\xd8\xffsynthetic-image",
                )
            ]

    monkeypatch.setattr(
        "app.workflow.openai_damage.AsyncOpenAI",
        lambda **kwargs: fake_client(),
    )
    agent = OpenAICompatibleDamageAssessmentAgent(
        api_key=SecretStr("local-test-key"),
        base_url=_BASE_URL,
        model=_DAMAGE_MODEL,
        image_loader=FakeImageLoader(),
    )

    try:
        result = asyncio.run(agent.damage_assessment(_claim_state()))
    finally:
        asyncio.run(agent.aclose())

    assert result["status"] == "succeeded"
    assert result["damaged_parts"] == ["BUMPER", "HOOD"]
    assert result["impact_zones"] == ["front", "left"]
    assert result["observed_vehicle_class"] == "compact_suv"
    assert result["image_quality"] == "low_light_or_blurry"
    assert result["observed_registration"] == "MH12AB1234"


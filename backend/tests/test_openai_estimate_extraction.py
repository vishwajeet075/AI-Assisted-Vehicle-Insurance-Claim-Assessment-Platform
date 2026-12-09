import asyncio
import json
from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace

import pypdfium2 as pdfium
import pytest
from PIL import Image
from pydantic import SecretStr, ValidationError

from app.workflow.agents import AgentExecutionError
from app.workflow.evidence_documents import EstimateDocument
from app.workflow.openai_estimate_extraction import (
    OpenAICompatibleEstimateExtractionAgent,
    _EstimateDocumentOutput,
)
from app.workflow.repair_costs import RepairCostCatalog
from app.workflow.schemas import ClaimWorkflowInput

_BASE_URL = "https://openai.generative.engine.capgemini.com/v1"
_MODEL = "gemini-2.5-flash"


def _claim_state() -> dict:
    request = ClaimWorkflowInput.model_validate(
        {
            "claim_id": 41,
            "customer_id": 7,
            "policy_number": "pol001",
            "description": "A road collision damaged the front bumper.",
            "evidence_refs": [
                {"evidence_id": 101, "kind": "image"},
                {"evidence_id": 102, "kind": "garage_estimate"},
            ],
            "reported_repair_amount": 32_000,
        }
    )
    return request.to_state("run-41", "thread-41")


def _pdf_bytes(page_count: int = 1) -> bytes:
    document = pdfium.PdfDocument.new()
    for _ in range(page_count):
        document.new_page(width=320, height=240)
    output = BytesIO()
    document.save(output)
    content = output.getvalue()
    document.close()
    return content


def _estimate_response(*, currency: str = "INR") -> str:
    return json.dumps(
        {
            "garage": "Sample Garage",
            "document_vehicle": {"make": "Tata", "model": "Nexon", "year": 2022},
            "currency": currency,
            "total": 33_000,
            "confidence": 0.94,
            "items": [
                {
                    "item": "Front bumper replacement",
                    "category": "parts",
                    "part": "bumper_cover",
                    "qty": 1,
                    "rate": 15_000,
                    "amount": 15_000,
                    "confidence": 0.96,
                    "page_number": 1,
                },
                {
                    "item_description": "Labor and paint",
                    "category": "labour",
                    "line_total": 18_000,
                    "page_number": 1,
                },
            ],
        }
    )


def _agent(document: EstimateDocument, response: str, monkeypatch, captured: dict):
    class FakeCompletions:
        async def create(self, **kwargs):
            captured["request"] = kwargs
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(content=response),
                        finish_reason="stop",
                    )
                ]
            )

    class FakeClient:
        chat = SimpleNamespace(completions=FakeCompletions())

        async def close(self) -> None:
            return None

    class FixedDocumentLoader:
        async def load_document(self, state):
            assert state["claim_id"] == 41
            return document

    async def load_catalog() -> RepairCostCatalog:
        return RepairCostCatalog(
            prices={"BUMPER": Decimal("15000.00"), "FENDER": Decimal("12000.00")},
            version="catalog-v2",
        )

    monkeypatch.setattr(
        "app.workflow.openai_estimate_extraction.AsyncOpenAI",
        lambda **kwargs: FakeClient(),
    )
    return OpenAICompatibleEstimateExtractionAgent(
        api_key=SecretStr("local-test-key"),
        base_url=_BASE_URL,
        model=_MODEL,
        document_loader=FixedDocumentLoader(),
        part_catalog_loader=load_catalog,
    )


def test_extracts_pdf_total_and_line_items_with_catalog_normalization(monkeypatch) -> None:
    captured: dict[str, object] = {}
    document = EstimateDocument(102, "application/pdf", _pdf_bytes())
    agent = _agent(document, _estimate_response(currency="rupees"), monkeypatch, captured)

    async def exercise():
        try:
            return await agent.estimate_extraction(_claim_state())
        finally:
            await agent.aclose()

    result = asyncio.run(exercise())

    assert result["status"] == "succeeded"
    assert result["reported_amount"] == 33_000
    assert result["manual_reported_amount"] == 32_000
    assert result["source_evidence_id"] == 102
    assert result["extraction_method"] == "pdf_vision_llm"
    assert result["garage_name"] == "Sample Garage"
    assert result["document_vehicle"] == {"make": "Tata", "model": "Nexon", "year": 2022}
    assert result["page_count"] == 1
    assert result["line_items"][0]["normalized_part_key"] == "BUMPER"
    assert result["line_items"][1]["category"] == "labor"

    request = captured["request"]
    content = request["messages"][1]["content"]
    assert request["response_format"] == {"type": "json_object"}
    assert request["model"] == _MODEL
    assert "BUMPER" in content[0]["text"]
    assert content[1]["text"].endswith("page 1.")
    assert content[2]["image_url"]["url"].startswith("data:image/jpeg;base64,")


def test_extracts_market_researched_part_outside_cost_catalog(monkeypatch) -> None:
    captured: dict[str, object] = {}
    response = json.loads(_estimate_response())
    response["items"][0]["item"] = "Fog lamp replacement"
    response["items"][0]["part"] = "fog lamp"
    document = EstimateDocument(102, "application/pdf", _pdf_bytes())
    agent = _agent(document, json.dumps(response), monkeypatch, captured)

    async def exercise():
        try:
            return await agent.estimate_extraction(_claim_state())
        finally:
            await agent.aclose()

    result = asyncio.run(exercise())

    assert result["line_items"][0]["normalized_part_key"] == "FOG_LAMP"
    assert "FOG_LAMP" in captured["request"]["messages"][1]["content"][0]["text"]


def test_normalizes_image_evidence_before_multimodal_request(monkeypatch) -> None:
    image_bytes = BytesIO()
    Image.new("RGB", (64, 64), color=(30, 120, 60)).save(image_bytes, format="WEBP")
    captured: dict[str, object] = {}
    document = EstimateDocument(102, "image/webp", image_bytes.getvalue())
    agent = _agent(document, _estimate_response(), monkeypatch, captured)

    async def exercise():
        try:
            return await agent.estimate_extraction(_claim_state())
        finally:
            await agent.aclose()

    result = asyncio.run(exercise())

    assert result["status"] == "succeeded"
    assert result["extraction_method"] == "image_vision_llm"
    request_content = captured["request"]["messages"][1]["content"]
    assert request_content[2]["image_url"]["url"].startswith("data:image/jpeg;base64,")


def test_rejects_pdf_beyond_page_limit_before_provider_call(monkeypatch) -> None:
    called = False

    class FakeCompletions:
        async def create(self, **kwargs):
            nonlocal called
            called = True
            raise AssertionError("The provider should not be called for oversized PDFs.")

    class FakeClient:
        chat = SimpleNamespace(completions=FakeCompletions())

        async def close(self) -> None:
            return None

    class FixedDocumentLoader:
        async def load_document(self, state):
            return EstimateDocument(102, "application/pdf", _pdf_bytes(page_count=7))

    async def load_catalog() -> RepairCostCatalog:
        return RepairCostCatalog(prices={"BUMPER": Decimal("15000")}, version="v1")

    monkeypatch.setattr(
        "app.workflow.openai_estimate_extraction.AsyncOpenAI",
        lambda **kwargs: FakeClient(),
    )
    agent = OpenAICompatibleEstimateExtractionAgent(
        api_key=SecretStr("local-test-key"),
        base_url=_BASE_URL,
        model=_MODEL,
        document_loader=FixedDocumentLoader(),
        part_catalog_loader=load_catalog,
    )
    try:
        with_error = None
        try:
            asyncio.run(agent.estimate_extraction(_claim_state()))
        except AgentExecutionError as error:
            with_error = error
    finally:
        asyncio.run(agent.aclose())

    assert with_error is not None
    assert with_error.code == "estimate_document_too_many_pages"
    assert not called


def test_rejects_non_inr_output_without_using_manual_amount(monkeypatch) -> None:
    captured: dict[str, object] = {}
    agent = _agent(
        EstimateDocument(102, "application/pdf", _pdf_bytes()),
        _estimate_response(currency="USD"),
        monkeypatch,
        captured,
    )

    async def exercise():
        try:
            return await agent.estimate_extraction(_claim_state())
        finally:
            await agent.aclose()

    try:
        asyncio.run(exercise())
    except AgentExecutionError as error:
        assert error.code == "llm_invalid_output"
    else:
        raise AssertionError("A non-INR estimate must be routed for manual review.")


@pytest.mark.parametrize(
    ("confidence", "expected"),
    [
        ("high", 0.9),
        ("medium", 0.5),
        ("low", 0.2),
        ("95%", 0.95),
        ("95 percent", 0.95),
        (95, 0.95),
        ("0.85", 0.85),
    ],
)
def test_normalizes_qualitative_and_percentage_confidence(confidence, expected) -> None:
    output = _EstimateDocumentOutput.model_validate(
        {
            "currency": "INR",
            "grand_total": 33_000,
            "confidence": confidence,
            "line_items": [
                {
                    "description": "Bumper replacement",
                    "category": "part",
                    "line_total": 15_000,
                    "confidence": confidence,
                }
            ],
        }
    )

    assert output.confidence == pytest.approx(expected)
    assert output.line_items[0].confidence == pytest.approx(expected)


@pytest.mark.parametrize("confidence", ["uncertain", True, "NaN", 101, -0.1])
def test_rejects_confidence_values_that_cannot_be_normalized(confidence) -> None:
    with pytest.raises(ValidationError):
        _EstimateDocumentOutput.model_validate(
            {
                "currency": "INR",
                "grand_total": 33_000,
                "confidence": confidence,
                "line_items": [
                    {
                        "description": "Bumper replacement",
                        "category": "part",
                        "line_total": 15_000,
                    }
                ],
            }
        )


def test_infers_part_key_for_part_specific_repair_line_without_wheel_alignment_false_match(
    monkeypatch,
) -> None:
    captured: dict[str, object] = {}
    response = json.dumps(
        {
            "garage": "Demo Motor Repair Centre",
            "currency": "INR",
            "grand_total": 18_000,
            "confidence": 0.95,
            "line_items": [
                {
                    "description": "Front fender repair and repaint - side to confirm",
                    "category": "other",
                    "normalized_part_key": None,
                    "quantity": 1,
                    "unit_amount": 9_500,
                    "line_total": 9_500,
                    "source_page": 1,
                },
                {
                    "description": "Wheel alignment check",
                    "category": "fee",
                    "normalized_part_key": None,
                    "quantity": 1,
                    "unit_amount": 8_500,
                    "line_total": 8_500,
                    "source_page": 1,
                },
            ],
        }
    )
    document = EstimateDocument(102, "application/pdf", _pdf_bytes())
    agent = _agent(document, response, monkeypatch, captured)

    async def exercise():
        try:
            return await agent.estimate_extraction(_claim_state())
        finally:
            await agent.aclose()

    result = asyncio.run(exercise())

    assert result["line_items"][0]["normalized_part_key"] == "FENDER"
    assert result["line_items"][1]["normalized_part_key"] is None


def test_extracts_estimate_dates_and_document_registration(monkeypatch) -> None:
    captured: dict[str, object] = {}
    response = json.dumps(
        {
            "garage": "Demo Motor Repair Centre",
            "document_vehicle": {
                "make": "Hyundai",
                "model": "i20",
                "year": 2020,
                "registration": "MH15EF9012",
            },
            "estimate_date": "09 Dec 2026",
            "document_incident_date": "08 Dec 2026",
            "currency": "INR",
            "grand_total": 18_400,
            "confidence": 0.95,
            "line_items": [
                {
                    "description": "Front bumper replacement",
                    "category": "part",
                    "normalized_part_key": "BUMPER",
                    "quantity": 1,
                    "unit_amount": 18_400,
                    "line_total": 18_400,
                    "source_page": 1,
                }
            ],
        }
    )
    document = EstimateDocument(102, "application/pdf", _pdf_bytes())
    agent = _agent(document, response, monkeypatch, captured)

    async def exercise():
        try:
            return await agent.estimate_extraction(_claim_state())
        finally:
            await agent.aclose()

    result = asyncio.run(exercise())

    assert result["document_vehicle"]["registration"] == "MH15EF9012"
    assert result["estimate_date"] == "2026-12-09"
    assert result["document_incident_date"] == "2026-12-08"

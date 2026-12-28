import asyncio
import json
from io import BytesIO
from types import SimpleNamespace

import httpx
import pypdfium2 as pdfium
import pytest
from fastapi import FastAPI
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api.auth import router as auth_router
from app.auth.policy_extraction import (
    PolicyExtractionError,
    PolicyExtractionOutput,
    PolicyPDFExtractor,
    validate_policy_pdf,
)
from app.auth.schemas import PolicyExtractedFacts
from app.core.config import Settings
from app.db.base import Base
from app.db.models import PolicyDocument
from app.db.session import get_db_session
from app.evidence.dependencies import get_evidence_storage
from app.evidence.storage import LocalEvidenceStorage


def _blank_pdf(page_count: int = 1) -> bytes:
    document = pdfium.PdfDocument.new()
    for _ in range(page_count):
        document.new_page(width=320, height=240)
    output = BytesIO()
    document.save(output)
    content = output.getvalue()
    document.close()
    return content


def test_policy_extraction_uses_visual_fallback_for_scanned_pdf(monkeypatch) -> None:
    captured: dict[str, object] = {}
    output = {
        "policy_number": "TEST-001",
        "insurer_name": "Test Insurer",
        "insured_name": "Sample Customer",
        "vehicle_registration": "mh14cd5678",
        "vehicle_make": "Maruti Suzuki",
        "vehicle_model": "Baleno",
        "vehicle_variant": None,
        "vehicle_year": 2021,
        "fuel_type": "Petrol",
        "policy_issue_date": "2025-01-01",
        "start_date": "2025-01-01",
        "end_date": "2027-01-01",
        "status": "active",
        "coverage_type": "comprehensive",
        "coverage_limit": 500000,
        "deductible": 1000,
        "zero_depreciation": True,
        "insured_declared_value": 450000,
        "ncb_percentage": 20,
        "add_ons": ["zero depreciation"],
    }

    class FakeCompletions:
        async def create(self, **kwargs):
            captured.update(kwargs)
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(content=json.dumps(output)),
                    )
                ]
            )

    class FakeClient:
        chat = SimpleNamespace(completions=FakeCompletions())

        async def close(self) -> None:
            return None

    monkeypatch.setattr(
        "app.auth.policy_extraction.AsyncOpenAI",
        lambda **kwargs: FakeClient(),
    )
    extractor = PolicyPDFExtractor(
        api_key=SecretStr("local-test-key"),
        base_url="https://example.test/v1",
        model="gemini-2.5-flash-lite",
    )

    async def exercise():
        return await extractor.extract(_blank_pdf())

    facts = asyncio.run(exercise())

    assert facts.policy_number == "TEST-001"
    assert facts.vehicle_registration == "MH14CD5678"
    assert extractor.extraction_method == "vision_ocr"
    content = captured["messages"][1]["content"]
    image_messages = [item for item in content if item["type"] == "image_url"]
    assert len(image_messages) == 1
    assert image_messages[0]["image_url"]["url"].startswith("data:image/jpeg;base64,")


def test_policy_pdf_validation_rejects_non_pdf_and_too_many_pages() -> None:
    with pytest.raises(PolicyExtractionError, match="valid PDF"):
        validate_policy_pdf(b"not a pdf")

    with pytest.raises(PolicyExtractionError, match="between 1 and 12 pages"):
        validate_policy_pdf(_blank_pdf(page_count=13))


def test_policy_extract_api_persists_vision_ocr_method(tmp_path, monkeypatch) -> None:
    async def exercise() -> None:
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
            session_factory = async_sessionmaker(engine, expire_on_commit=False)

            async def override_session():
                async with session_factory() as session:
                    yield session

            storage = LocalEvidenceStorage(tmp_path)
            application = FastAPI()
            application.include_router(auth_router)
            application.state.policy_ownership_verifier = None
            application.state.allow_customer_confirmed_policy_demo = True
            application.dependency_overrides[get_db_session] = override_session
            application.dependency_overrides[get_evidence_storage] = lambda: storage

            class FakeExtractor:
                extraction_method = "vision_ocr"

                def __init__(self, **kwargs):
                    pass

                async def extract(self, content: bytes):
                    return PolicyExtractedFacts(
                        policy_number="TEST-001",
                        vehicle_registration="MH14CD5678",
                        vehicle_make="Maruti Suzuki",
                        vehicle_model="Baleno",
                        vehicle_year=2021,
                    )

                async def aclose(self):
                    pass

            monkeypatch.setattr("app.api.auth.PolicyPDFExtractor", FakeExtractor)
            monkeypatch.setattr(
                "app.api.auth.get_settings",
                lambda: Settings(
                    _env_file=None,
                    llm_api_key="test-api-key",
                    llm_base_url="https://example.test/v1",
                    policy_extraction_model="gemini-2.5-flash-lite",
                ),
            )

            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=application),
                base_url="http://test",
            ) as client:
                response = await client.post(
                    "/auth/policy-extract",
                    files={"file": ("policy.pdf", _blank_pdf(), "application/pdf")},
                )
            assert response.status_code == 200
            assert response.json()["extraction_method"] == "vision_ocr"
            async with session_factory() as session:
                saved = await session.scalar(select(PolicyDocument))
                assert saved is not None
                assert saved.extraction_method == "vision_ocr"
                assert saved.sha256 is not None
        finally:
            await engine.dispose()

    asyncio.run(exercise())


def test_policy_extract_api_fails_closed_without_ownership_verifier(tmp_path) -> None:
    async def exercise() -> None:
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
            session_factory = async_sessionmaker(engine, expire_on_commit=False)

            async def override_session():
                async with session_factory() as session:
                    yield session

            application = FastAPI()
            application.include_router(auth_router)
            application.dependency_overrides[get_db_session] = override_session
            application.dependency_overrides[get_evidence_storage] = lambda: LocalEvidenceStorage(
                tmp_path
            )

            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=application),
                base_url="http://test",
            ) as client:
                response = await client.post(
                    "/auth/policy-extract",
                    files={"file": ("policy.pdf", _blank_pdf(), "application/pdf")},
                )

            assert response.status_code == 503
            assert "independent policy ownership verification" in response.json()["detail"]
            assert list(tmp_path.iterdir()) == []
        finally:
            await engine.dispose()

    asyncio.run(exercise())


def test_policy_extraction_output_normalizes_string_addons_and_na_fields() -> None:
    parsed = PolicyExtractionOutput.model_validate(
        {
            "policy_number": "NEX-2026-TPO-04",
            "status": "Active",
            "coverage_type": "Third Party",
            "coverage_limit": "INR 200,000",
            "deductible": "Rs. 2,000",
            "zero_depreciation": "Not included",
            "insured_declared_value": "Not applicable",
            "ncb_percentage": "25%",
            "add_ons": "Zero depreciation, Roadside assistance",
        }
    )
    assert parsed.coverage_limit == 200000
    assert parsed.deductible == 2000
    assert parsed.zero_depreciation is False
    assert parsed.insured_declared_value is None
    assert parsed.ncb_percentage == 25
    assert parsed.add_ons == ["Zero depreciation", "Roadside assistance"]

    none_addons = PolicyExtractionOutput.model_validate(
        {
            "policy_number": "HYN-2026-64VB-03",
            "add_ons": "None",
        }
    )
    assert none_addons.add_ons == []

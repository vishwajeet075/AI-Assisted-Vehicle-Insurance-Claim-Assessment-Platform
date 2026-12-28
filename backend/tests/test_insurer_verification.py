import asyncio
import importlib.util
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.db.base import Base
from app.db.models import Policy, PolicyDocument
from app.db.session import get_db_session
from app.integrations.insurers import HttpInsurerPolicyVerifier
from app.main import create_app
from app.policies.verification import INDEPENDENTLY_VERIFIED_POLICY_STATUS
from app.workflow.policy_facts import ClaimPolicyFactsLoader

TEST_JWT_SECRET = "test-secret-for-insurer-verification-checks-12345"
TEST_PASSWORD = "Correct Horse Battery Staple!"
INSURER_DIR = Path(__file__).resolve().parents[2] / "insurer-service"


def _load_insurer_app(db_path: Path):
    if str(INSURER_DIR) not in sys.path:
        sys.path.insert(0, str(INSURER_DIR))
    app_spec = importlib.util.spec_from_file_location(
        "demo_insurer_app", INSURER_DIR / "app.py"
    )
    assert app_spec is not None and app_spec.loader is not None
    module = importlib.util.module_from_spec(app_spec)
    app_spec.loader.exec_module(module)
    db_mod = sys.modules["db"]
    db_mod.init_and_seed_db(db_path)
    return module.create_insurer_app(db_path=db_path)


def _policy_payload_from_seed(policy_number: str) -> dict[str, Any]:
    if str(INSURER_DIR) not in sys.path:
        sys.path.insert(0, str(INSURER_DIR))
    import db as insurer_db

    seed = next(
        item for item in insurer_db.SEED_POLICIES if item["policy_number"] == policy_number
    )
    return {
        "policy_number": seed["policy_number"],
        "insurer_name": seed["insurer_name"],
        "insured_name": seed["insured_name"],
        "vehicle_registration": seed["vehicle_registration"],
        "vehicle_make": seed["vehicle_make"],
        "vehicle_model": seed["vehicle_model"],
        "vehicle_variant": seed["vehicle_variant"],
        "vehicle_year": seed["vehicle_year"],
        "fuel_type": seed["fuel_type"],
        "status": seed["status"],
        "coverage_type": seed["coverage_type"],
        "start_date": seed["start_date"],
        "end_date": seed["end_date"],
        "coverage_limit": seed["coverage_limit"],
        "deductible": seed["deductible"],
        "zero_depreciation": seed["zero_depreciation"],
        "insured_declared_value": seed["insured_declared_value"],
        "ncb_percentage": seed["ncb_percentage"],
        "add_ons": seed["add_ons"],
    }


def _create_app_with_db(session_factory: async_sessionmaker, verifier=None):
    application = create_app(policy_ownership_verifier=verifier)

    async def override_db_session():
        async with session_factory() as session:
            yield session

    application.dependency_overrides[get_db_session] = override_db_session
    return application


async def _add_policy_doc(session, confirmed_payload: dict[str, Any], idx: int) -> int:
    doc = PolicyDocument(
        original_filename=f"policy-{idx}.pdf",
        mime_type="application/pdf",
        sha256=f"{idx:064x}",
        size_bytes=256,
        object_key=f"policies/test-{idx}.pdf",
        page_count=1,
        parse_status="succeeded",
        extraction_status="succeeded",
        extracted_json=confirmed_payload,
        model_name="gemini-2.5-flash-lite",
        prompt_version="policy-extraction-v1",
    )
    session.add(doc)
    await session.commit()
    await session.refresh(doc)
    return doc.id


def test_strict_mode_fails_closed_when_insurer_api_is_unavailable(monkeypatch) -> None:
    monkeypatch.setenv("APP_JWT_SECRET", TEST_JWT_SECRET)
    monkeypatch.setenv("APP_ENVIRONMENT", "local")
    monkeypatch.setenv("APP_STRICT_POLICY_VERIFICATION", "true")
    monkeypatch.setenv("APP_INSURER_API_BASE_URL", "")
    get_settings.cache_clear()

    async def exercise() -> None:
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            session_factory = async_sessionmaker(engine, expire_on_commit=False)
            app = _create_app_with_db(session_factory, verifier=None)
            payload = _policy_payload_from_seed("BAL-2026-1209-F1")
            async with session_factory() as session:
                doc_id = await _add_policy_doc(session, payload, 1)

            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://test",
            ) as client:
                res = await client.post(
                    "/auth/register",
                    json={
                        "email": "strict.missing@example.com",
                        "password": TEST_PASSWORD,
                        "policy_document_id": doc_id,
                        "confirmed_policy": payload,
                    },
                )
                assert res.status_code == 503
        finally:
            await engine.dispose()

    asyncio.run(exercise())


@pytest.mark.parametrize(
    ("policy_number", "email", "expected_status", "expected_fragment"),
    [
        ("NEX-2024-EXP-01", "exp@example.com", 422, "expired"),
        ("BAL-2026-CAN-02", "can@example.com", 422, "cancelled"),
        ("HYN-2026-64VB-03", "void@example.com", 422, "unrealized premium"),
        ("NEX-2026-TPO-04", "tpo@example.com", 422, "third_party"),
        ("BAL-2026-TLS-05", "tls@example.com", 422, "total-loss"),
        ("HYN-2026-OWN-06", "wrong.person@example.com", 403, "does not match"),
    ],
)
def test_strict_insurer_api_rejects_invalid_or_unowned_policies(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    policy_number: str,
    email: str,
    expected_status: int,
    expected_fragment: str,
) -> None:
    monkeypatch.setenv("APP_JWT_SECRET", TEST_JWT_SECRET)
    monkeypatch.setenv("APP_ENVIRONMENT", "local")
    monkeypatch.setenv("APP_STRICT_POLICY_VERIFICATION", "true")
    get_settings.cache_clear()

    insurer_app = _load_insurer_app(tmp_path / "insurer.db")

    async def exercise() -> None:
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        insurer_client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=insurer_app),
            base_url="http://insurer.local",
            headers={"X-Insurer-Key": "dev-insurer-gateway-key"},
        )
        verifier = HttpInsurerPolicyVerifier(
            base_url="http://insurer.local",
            client=insurer_client,
        )
        try:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            session_factory = async_sessionmaker(engine, expire_on_commit=False)
            app = _create_app_with_db(session_factory, verifier=verifier)
            payload = _policy_payload_from_seed(policy_number)
            async with session_factory() as session:
                doc_id = await _add_policy_doc(session, payload, 2)

            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://test",
            ) as client:
                res = await client.post(
                    "/auth/register",
                    json={
                        "email": email,
                        "password": TEST_PASSWORD,
                        "policy_document_id": doc_id,
                        "confirmed_policy": payload,
                    },
                )
                assert res.status_code == expected_status
                assert expected_fragment.lower() in res.json()["detail"].lower()
        finally:
            await insurer_client.aclose()
            await engine.dispose()

    asyncio.run(exercise())


def test_strict_insurer_end_to_end_verify_tamper_and_claim_clearance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("APP_JWT_SECRET", TEST_JWT_SECRET)
    monkeypatch.setenv("APP_ENVIRONMENT", "local")
    monkeypatch.setenv("APP_STRICT_POLICY_VERIFICATION", "true")
    get_settings.cache_clear()

    insurer_app = _load_insurer_app(tmp_path / "insurer.db")

    async def exercise() -> None:
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        insurer_client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=insurer_app),
            base_url="http://insurer.local",
            headers={"X-Insurer-Key": "dev-insurer-gateway-key"},
        )
        verifier = HttpInsurerPolicyVerifier(
            base_url="http://insurer.local",
            client=insurer_client,
        )
        try:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            session_factory = async_sessionmaker(engine, expire_on_commit=False)
            app = _create_app_with_db(session_factory, verifier=verifier)

            valid_baleno = _policy_payload_from_seed("BAL-2026-1209-F1")
            tampered_i20 = {
                **_policy_payload_from_seed("HYN-2026-1210-H1"),
                "coverage_limit": 999999.0,
                "zero_depreciation": True,
            }
            unknown_policy = {
                **valid_baleno,
                "policy_number": "FAKE-999-DOES-NOT-EXIST",
                "vehicle_registration": "MH14ZZ9999",
            }
            nexon_mtc = _policy_payload_from_seed("NEX-2026-MTC-07")

            async with session_factory() as session:
                doc_baleno = await _add_policy_doc(session, valid_baleno, 10)
                doc_tampered = await _add_policy_doc(session, tampered_i20, 11)
                doc_unknown = await _add_policy_doc(session, unknown_policy, 12)
                doc_mtc = await _add_policy_doc(session, nexon_mtc, 13)

            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://test",
            ) as client:
                # 1. Register cleanly with active seeded policy
                reg = await client.post(
                    "/auth/register",
                    json={
                        "email": "rohan.kulkarni@example.com",
                        "password": TEST_PASSWORD,
                        "policy_document_id": doc_baleno,
                        "confirmed_policy": valid_baleno,
                    },
                )
                assert reg.status_code == 201
                token = reg.json()["access_token"]
                headers = {"Authorization": f"Bearer {token}"}

                mine = await client.get("/policies/mine", headers=headers)
                assert mine.status_code == 200
                assert mine.json()[0]["verification_status"] == INDEPENDENTLY_VERIFIED_POLICY_STATUS
                assert mine.json()[0]["insurer_name"] == "Claimwise Motor Assurance Ltd."

                # 2. Tampered PDF fails against insurer DB
                tampered_res = await client.post(
                    "/policies",
                    headers=headers,
                    json={
                        "policy_document_id": doc_tampered,
                        "confirmed_policy": tampered_i20,
                    },
                )
                assert tampered_res.status_code == 422
                assert (
                    "do not match official insurer record"
                    in tampered_res.json()["detail"].lower()
                )

                # 3. Unknown policy fails against insurer DB
                unknown_res = await client.post(
                    "/policies",
                    headers=headers,
                    json={
                        "policy_document_id": doc_unknown,
                        "confirmed_policy": unknown_policy,
                    },
                )
                assert unknown_res.status_code == 422
                assert "does not exist" in unknown_res.json()["detail"].lower()

                # 4. Register NEX-2026-MTC-07 while active, then cancel before claim check
                mtc_res = await client.post(
                    "/policies",
                    headers=headers,
                    json={
                        "policy_document_id": doc_mtc,
                        "confirmed_policy": nexon_mtc,
                    },
                )
                assert mtc_res.status_code == 201

            # Cancel NEX-2026-MTC-07 mid-term on insurer gateway
            cancel_res = await insurer_client.post(
                "/api/v1/policies/NEX-2026-MTC-07/cancel",
                json={"cancelled_at": "2026-12-05", "reason": "Customer requested cancellation"},
            )
            assert cancel_res.status_code == 200

            async with session_factory() as session:
                stored_policy = await session.scalar(
                    select(Policy).where(Policy.policy_number == "NEX-2026-MTC-07")
                )
                assert stored_policy is not None
                customer_id = stored_policy.customer_id

            loader = ClaimPolicyFactsLoader(
                session_factory,
                allow_customer_confirmed_policy_demo=False,
                insurer_verifier=verifier,
            )
            facts = await loader.load(
                {
                    "policy_number": "NEX-2026-MTC-07",
                    "customer_id": customer_id,
                    "incident_at": "2026-12-08T10:00:00",
                }
            )
            eligible, flags = facts.eligibility
            assert eligible is False
            assert "policy_not_active" in flags
            assert "insurer_policy_cancelled" in flags
        finally:
            await insurer_client.aclose()
            await engine.dispose()

    asyncio.run(exercise())

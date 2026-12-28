import asyncio

import httpx
import pytest
from fastapi import Depends, FastAPI, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.auth.dependencies import require_roles
from app.auth.passwords import hash_password
from app.auth.roles import Role
from app.auth.tokens import create_access_token, ensure_jwt_configured
from app.core.config import Settings, get_settings
from app.db.base import Base
from app.db.models import Policy, PolicyDocument, User
from app.db.session import get_db_session
from app.main import create_app
from app.policies.verification import INDEPENDENTLY_VERIFIED_POLICY_STATUS

TEST_JWT_SECRET = "test-secret-for-isolated-auth-checks-only-123456"
TEST_PASSWORD = "Correct Horse Battery Staple!"


def test_missing_or_short_jwt_secret_disables_auth_without_echoing_secret(monkeypatch) -> None:
    short_secret = "short-test-key"
    monkeypatch.setattr(
        "app.auth.tokens.get_settings",
        lambda: Settings(_env_file=None, jwt_secret=short_secret),
    )

    with pytest.raises(HTTPException) as error:
        ensure_jwt_configured()

    assert error.value.status_code == 503
    assert short_secret not in error.value.detail


class AcceptingPolicyOwnershipVerifier:
    def __init__(self) -> None:
        self.approved = True

    async def verify_policy_ownership(
        self,
        *,
        registrant_email: str,
        confirmed_policy,
    ) -> bool:
        return self.approved


def _app_with_database(
    session_factory: async_sessionmaker,
    policy_ownership_verifier=None,
) -> FastAPI:
    application = create_app(policy_ownership_verifier=policy_ownership_verifier)

    async def override_db_session():
        async with session_factory() as session:
            yield session

    async def admin_resource(user: User = Depends(require_roles(Role.ADMIN))) -> dict[str, str]:
        return {"role": user.role}

    application.dependency_overrides[get_db_session] = override_db_session
    application.add_api_route("/test/admin", admin_resource, methods=["GET"])
    return application


@pytest.mark.parametrize("use_independent_verifier", [True, False])
def test_registration_login_and_me_endpoint(monkeypatch, use_independent_verifier) -> None:
    monkeypatch.setenv("APP_JWT_SECRET", TEST_JWT_SECRET)
    monkeypatch.setenv("APP_ENVIRONMENT", "local")
    get_settings.cache_clear()

    async def exercise() -> None:
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
            session_factory = async_sessionmaker(engine, expire_on_commit=False)
            verifier = AcceptingPolicyOwnershipVerifier() if use_independent_verifier else None
            application = _app_with_database(session_factory, verifier)

            async with session_factory() as session:
                confirmed = {
                    "policy_number": "TEST-POL-001",
                    "vehicle_registration": "MH14CD5678",
                    "vehicle_make": "Maruti Suzuki",
                    "vehicle_model": "Baleno",
                    "vehicle_year": 2021,
                    "status": "active",
                    "coverage_type": "comprehensive",
                    "start_date": "2025-01-01",
                    "end_date": "2027-01-01",
                    "coverage_limit": 500000.0,
                    "deductible": 1000.0,
                    "zero_depreciation": True,
                }
                document = PolicyDocument(
                    original_filename="policy.pdf",
                    mime_type="application/pdf",
                    sha256="a" * 64,
                    size_bytes=100,
                    object_key="policies/test.pdf",
                    page_count=1,
                    parse_status="succeeded",
                    extraction_status="succeeded",
                    extracted_json=confirmed,
                    model_name="gemini-2.5-flash-lite",
                    prompt_version="policy-extraction-v1",
                )
                session.add(document)
                await session.commit()
                await session.refresh(document)
                document_id = document.id
                second_document = PolicyDocument(
                    original_filename="second-policy.pdf",
                    mime_type="application/pdf",
                    sha256="b" * 64,
                    size_bytes=100,
                    object_key="policies/second-test.pdf",
                    page_count=1,
                    parse_status="succeeded",
                    extraction_status="succeeded",
                    extracted_json={**confirmed, "policy_number": "TEST-POL-002"},
                    model_name="gemini-2.5-flash-lite",
                    prompt_version="policy-extraction-v1",
                )
                session.add(second_document)
                await session.commit()
                await session.refresh(second_document)
                second_document_id = second_document.id

            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=application),
                base_url="http://test",
            ) as client:
                credentials = {
                    "email": "new.customer@example.com",
                    "password": TEST_PASSWORD,
                    "policy_document_id": document_id,
                    "confirmed_policy": {
                        **confirmed,
                        "insurer_name": "Test Insurer",
                        "insured_name": "Test Customer",
                        "vehicle_variant": "Zeta",
                        "fuel_type": "Petrol",
                        "insured_declared_value": 500000.0,
                        "ncb_percentage": 20.0,
                        "add_ons": ["zero_depreciation"],
                    },
                }

                registered = await client.post("/auth/register", json=credentials)
                assert registered.status_code == 201
                access_token = registered.json()["access_token"]

                profile = await client.get(
                    "/auth/me", headers={"Authorization": f"Bearer {access_token}"}
                )
                assert profile.status_code == 200
                assert profile.json()["email"] == credentials["email"]
                assert profile.json()["role"] == "customer"
                assert "password_hash" not in profile.json()

                policies = await client.get(
                    "/policies/mine",
                    headers={"Authorization": f"Bearer {access_token}"},
                )
                assert policies.status_code == 200
                assert len(policies.json()) == 1
                assert policies.json()[0]["policy_number"] == "TEST-POL-001"
                assert policies.json()[0]["status"] == "active"
                assert policies.json()[0]["vehicle_make"] == "Maruti Suzuki"
                assert policies.json()[0]["vehicle_model"] == "Baleno"
                assert policies.json()[0]["vehicle_year"] == 2021
                async with session_factory() as session:
                    registered_policy = await session.scalar(
                        select(Policy).where(Policy.policy_number == "TEST-POL-001")
                    )
                    assert registered_policy is not None
                    expected_verification_status = (
                        INDEPENDENTLY_VERIFIED_POLICY_STATUS
                        if use_independent_verifier
                        else "customer_confirmed"
                    )
                    assert registered_policy.verification_status == expected_verification_status

                demo_vehicles = await client.get("/policies/demo-vehicles")
                assert demo_vehicles.status_code == 200
                assert {item["profile_id"] for item in demo_vehicles.json()} == {
                    "tata-nexon-2022",
                    "maruti-baleno-2021",
                    "hyundai-i20-2020",
                }

                duplicate = await client.post("/auth/register", json=credentials)
                assert duplicate.status_code == 409

                invalid_login = await client.post(
                    "/auth/login",
                    json={"email": credentials["email"], "password": "Wrong password value"},
                )
                assert invalid_login.status_code == 401

                valid_login = await client.post(
                    "/auth/login",
                    json={
                        "email": credentials["email"],
                        "password": credentials["password"],
                    },
                )
                assert valid_login.status_code == 200
                assert valid_login.json()["token_type"] == "bearer"

                role_escalation = await client.post(
                    "/auth/register",
                    json={**credentials, "email": "attacker@example.com", "role": "admin"},
                )
                assert role_escalation.status_code == 422

                invalid_vehicle = await client.post(
                    "/auth/register",
                    json={**credentials, "email": "invalid.vehicle@example.com",
                          "demo_vehicle_id": "untrusted-profile"},
                )
                assert invalid_vehicle.status_code == 422

                if verifier is not None:
                    verifier.approved = False
                    rejected_credentials = {
                        **credentials,
                        "email": "unverified.customer@example.com",
                        "policy_document_id": second_document_id,
                        "confirmed_policy": {
                            **credentials["confirmed_policy"],
                            "policy_number": "TEST-POL-002",
                        },
                    }
                    rejected = await client.post(
                        "/auth/register",
                        json=rejected_credentials,
                    )
                    assert rejected.status_code == 403
                    async with session_factory() as session:
                        assert await session.scalar(
                            select(User).where(
                                User.email == "unverified.customer@example.com"
                            )
                        ) is None
                        unverified_document = await session.get(
                            PolicyDocument,
                            second_document_id,
                        )
                        assert unverified_document is not None
                        assert unverified_document.customer_id is None

                missing_token = await client.get("/auth/me")
                assert missing_token.status_code == 401
        finally:
            await engine.dispose()

    try:
        asyncio.run(exercise())
    finally:
        get_settings.cache_clear()


def test_role_guard_uses_database_role_and_rejects_inactive_users(monkeypatch) -> None:
    monkeypatch.setenv("APP_JWT_SECRET", TEST_JWT_SECRET)
    get_settings.cache_clear()

    async def exercise() -> None:
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
            session_factory = async_sessionmaker(engine, expire_on_commit=False)
            application = _app_with_database(session_factory)

            async with session_factory() as session:
                customer = User(
                    email="customer@example.com",
                    password_hash=hash_password(TEST_PASSWORD),
                    role=Role.CUSTOMER.value,
                    is_active=True,
                )
                admin = User(
                    email="admin@example.com",
                    password_hash=hash_password(TEST_PASSWORD),
                    role=Role.ADMIN.value,
                    is_active=True,
                )
                inactive = User(
                    email="inactive@example.com",
                    password_hash=hash_password(TEST_PASSWORD),
                    role=Role.ADMIN.value,
                    is_active=False,
                )
                session.add_all([customer, admin, inactive])
                await session.commit()
                customer_token = create_access_token(customer.id)
                admin_token = create_access_token(admin.id)
                inactive_token = create_access_token(inactive.id)
                admin_id = admin.id

            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=application),
                base_url="http://test",
            ) as client:
                customer_result = await client.get(
                    "/test/admin",
                    headers={"Authorization": f"Bearer {customer_token}"},
                )
                assert customer_result.status_code == 403

                admin_result = await client.get(
                    "/test/admin",
                    headers={"Authorization": f"Bearer {admin_token}"},
                )
                assert admin_result.status_code == 200
                assert admin_result.json() == {"role": "admin"}

            async with session_factory() as session:
                current_admin = await session.get(User, admin_id)
                assert current_admin is not None
                current_admin.role = Role.CUSTOMER.value
                await session.commit()

            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=application),
                base_url="http://test",
            ) as client:
                downgraded_result = await client.get(
                    "/test/admin",
                    headers={"Authorization": f"Bearer {admin_token}"},
                )
                assert downgraded_result.status_code == 403

                inactive_result = await client.get(
                    "/auth/me",
                    headers={"Authorization": f"Bearer {inactive_token}"},
                )
                assert inactive_result.status_code == 401

                invalid_token = await client.get(
                    "/auth/me",
                    headers={"Authorization": "Bearer not-a-valid-jwt"},
                )
                assert invalid_token.status_code == 401
        finally:
            await engine.dispose()

    try:
        asyncio.run(exercise())
    finally:
        get_settings.cache_clear()


def test_registration_fails_closed_without_independent_policy_verifier(monkeypatch) -> None:
    monkeypatch.setenv("APP_JWT_SECRET", TEST_JWT_SECRET)
    monkeypatch.setenv("APP_ENVIRONMENT", "test")
    get_settings.cache_clear()

    async def exercise() -> None:
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
            session_factory = async_sessionmaker(engine, expire_on_commit=False)
            application = _app_with_database(session_factory)

            async with session_factory() as session:
                document = PolicyDocument(
                    original_filename="policy.pdf",
                    mime_type="application/pdf",
                    sha256="b" * 64,
                    size_bytes=100,
                    object_key="policies/unverified.pdf",
                    page_count=1,
                    parse_status="succeeded",
                    extraction_status="succeeded",
                    extracted_json={
                        "policy_number": "TEST-POL-UNVERIFIED",
                        "vehicle_registration": "MH14CD5678",
                        "vehicle_make": "Maruti Suzuki",
                        "vehicle_model": "Baleno",
                        "vehicle_year": 2021,
                        "status": "active",
                        "coverage_type": "comprehensive",
                        "start_date": "2025-01-01",
                        "end_date": "2027-01-01",
                        "coverage_limit": 500000,
                        "deductible": 1000,
                    },
                )
                session.add(document)
                await session.commit()
                await session.refresh(document)
                document_id = document.id

            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=application),
                base_url="http://test",
            ) as client:
                upload = await client.post(
                    "/auth/policy-extract",
                    files={"file": ("policy.pdf", b"not inspected", "application/pdf")},
                )
                assert upload.status_code == 503

                response = await client.post(
                    "/auth/register",
                    json={
                        "email": "unverified@example.com",
                        "password": TEST_PASSWORD,
                        "policy_document_id": document_id,
                        "confirmed_policy": {
                            "policy_number": "TEST-POL-UNVERIFIED",
                            "vehicle_registration": "MH14CD5678",
                            "vehicle_make": "Maruti Suzuki",
                            "vehicle_model": "Baleno",
                            "vehicle_year": 2021,
                            "status": "active",
                            "coverage_type": "comprehensive",
                            "start_date": "2025-01-01",
                            "end_date": "2027-01-01",
                            "coverage_limit": 500000,
                            "deductible": 1000,
                            "zero_depreciation": False,
                        },
                    },
                )
                assert response.status_code == 503
                assert "independent policy ownership verification" in response.json()["detail"]

            async with session_factory() as session:
                assert await session.scalar(select(User)) is None
                assert await session.scalar(select(Policy)) is None
        finally:
            await engine.dispose()

    try:
        asyncio.run(exercise())
    finally:
        get_settings.cache_clear()


def test_logged_in_customer_can_add_additional_vehicle_policy_and_prevent_overlap(
    monkeypatch, tmp_path
) -> None:
    monkeypatch.setenv("APP_JWT_SECRET", TEST_JWT_SECRET)
    monkeypatch.setenv("APP_ENVIRONMENT", "local")
    get_settings.cache_clear()

    async def exercise() -> None:
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
            session_factory = async_sessionmaker(engine, expire_on_commit=False)
            application = _app_with_database(session_factory, AcceptingPolicyOwnershipVerifier())

            async with session_factory() as session:
                user = User(
                    email="multi.car@example.com",
                    password_hash=hash_password(TEST_PASSWORD),
                    role=Role.CUSTOMER.value,
                    is_active=True,
                )
                session.add(user)
                await session.flush()
                from datetime import date
                from decimal import Decimal

                session.add(
                    Policy(
                        customer_id=user.id,
                        policy_number="BAL-001",
                        vehicle_registration="MH14CD5678",
                        vehicle_make="Maruti Suzuki",
                        vehicle_model="Baleno",
                        vehicle_year=2021,
                        status="active",
                        coverage_type="comprehensive",
                        start_date=date(2025, 1, 1),
                        end_date=date(2027, 1, 1),
                        coverage_limit=Decimal("350000"),
                        deductible=Decimal("1500"),
                        zero_dep=False,
                    )
                )
                doc_nexon = PolicyDocument(
                    original_filename="nexon-policy.pdf",
                    mime_type="application/pdf",
                    sha256="b" * 64,
                    size_bytes=512,
                    object_key="policies/nexon.pdf",
                    page_count=1,
                    parse_status="succeeded",
                    extraction_status="succeeded",
                    extraction_method="text",
                    model_name="test-extractor",
                    prompt_version="test-v1",
                    extracted_json={
                        "policy_number": "NEX-002",
                        "vehicle_registration": "MH12XY9876",
                        "vehicle_make": "Tata",
                        "vehicle_model": "Nexon",
                        "vehicle_year": 2022,
                        "status": "active",
                        "coverage_type": "comprehensive",
                        "start_date": "2025-01-01",
                        "end_date": "2027-01-01",
                        "coverage_limit": 500000,
                        "deductible": 1000,
                        "zero_depreciation": True,
                    },
                )
                doc_overlap = PolicyDocument(
                    original_filename="baleno-dup.pdf",
                    mime_type="application/pdf",
                    sha256="c" * 64,
                    size_bytes=512,
                    object_key="policies/baleno-dup.pdf",
                    page_count=1,
                    parse_status="succeeded",
                    extraction_status="succeeded",
                    extraction_method="text",
                    model_name="test-extractor",
                    prompt_version="test-v1",
                    extracted_json={
                        "policy_number": "BAL-DUP-999",
                        "vehicle_registration": "MH 14 CD 5678",
                        "vehicle_make": "Maruti Suzuki",
                        "vehicle_model": "Baleno",
                        "vehicle_year": 2021,
                        "status": "active",
                        "coverage_type": "comprehensive",
                        "start_date": "2026-01-01",
                        "end_date": "2026-12-31",
                        "coverage_limit": 350000,
                        "deductible": 1500,
                        "zero_depreciation": False,
                    },
                )
                session.add_all([doc_nexon, doc_overlap])
                await session.commit()
                token = create_access_token(user.id)
                nexon_doc_id = doc_nexon.id
                overlap_doc_id = doc_overlap.id

            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=application),
                base_url="http://test",
            ) as client:
                headers = {"Authorization": f"Bearer {token}"}
                added = await client.post(
                    "/policies",
                    headers=headers,
                    json={
                        "policy_document_id": nexon_doc_id,
                        "confirmed_policy": {
                            "policy_number": "NEX-002",
                            "vehicle_registration": "MH12XY9876",
                            "vehicle_make": "Tata",
                            "vehicle_model": "Nexon",
                            "vehicle_year": 2022,
                            "status": "active",
                            "coverage_type": "comprehensive",
                            "start_date": "2025-01-01",
                            "end_date": "2027-01-01",
                            "coverage_limit": 500000,
                            "deductible": 1000,
                            "zero_depreciation": True,
                        },
                    },
                )
                assert added.status_code == 201
                assert added.json()["policy_number"] == "NEX-002"

                mine = await client.get("/policies/mine", headers=headers)
                assert mine.status_code == 200
                assert [item["policy_number"] for item in mine.json()] == ["BAL-001", "NEX-002"]

                overlap = await client.post(
                    "/policies",
                    headers=headers,
                    json={
                        "policy_document_id": overlap_doc_id,
                        "confirmed_policy": {
                            "policy_number": "BAL-DUP-999",
                            "vehicle_registration": "MH14CD5678",
                            "vehicle_make": "Maruti Suzuki",
                            "vehicle_model": "Baleno",
                            "vehicle_year": 2021,
                            "status": "active",
                            "coverage_type": "comprehensive",
                            "start_date": "2026-01-01",
                            "end_date": "2026-12-31",
                            "coverage_limit": 350000,
                            "deductible": 1500,
                            "zero_depreciation": False,
                        },
                    },
                )
                assert overlap.status_code == 409
                assert "overlapping coverage dates" in overlap.json()["detail"]
        finally:
            await engine.dispose()

    try:
        asyncio.run(exercise())
    finally:
        get_settings.cache_clear()


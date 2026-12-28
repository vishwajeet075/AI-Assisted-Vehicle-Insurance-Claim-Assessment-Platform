import asyncio
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import httpx
from langgraph.checkpoint.memory import MemorySaver
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.auth.roles import Role
from app.auth.tokens import create_access_token
from app.core.config import get_settings
from app.db.base import Base
from app.db.models import (
    AgentExecutionLog,
    Claim,
    EstimateValidation,
    Policy,
    SettlementResult,
    User,
    WorkflowRun,
)
from app.db.session import get_db_session
from app.main import create_app
from app.workflow.agents import MockClaimAgents
from app.workflow.graph import build_claim_graph

TEST_JWT_SECRET = "test-secret-for-analytics-api-tests-only-123"


def test_analytics_overview_role_guard_and_aggregations(monkeypatch) -> None:
    monkeypatch.setenv("APP_JWT_SECRET", TEST_JWT_SECRET)
    get_settings.cache_clear()

    async def exercise() -> None:
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)

            sf = async_sessionmaker(engine, expire_on_commit=False)
            now = datetime.now(UTC)

            async with sf() as session:
                customer = User(
                    email="cust.analytics@example.com",
                    role=Role.CUSTOMER.value,
                    is_active=True,
                )
                admin = User(
                    email="admin.analytics@example.com",
                    role=Role.ADMIN.value,
                    is_active=True,
                )
                officer = User(
                    email="officer.analytics@example.com",
                    role=Role.CLAIMS_OFFICER.value,
                    is_active=True,
                )
                session.add_all([customer, admin, officer])
                await session.flush()

                p_nexon = Policy(
                    customer_id=customer.id,
                    policy_number="NEX-2026-AN1",
                    vehicle_registration="MH12AN1111",
                    vehicle_make="Tata",
                    vehicle_model="Nexon",
                    vehicle_year=2022,
                    status="active",
                    coverage_type="comprehensive",
                    start_date=date(2026, 1, 1),
                    end_date=date(2026, 12, 31),
                    coverage_limit=Decimal("500000.00"),
                    deductible=Decimal("1000.00"),
                    zero_dep=False,
                )
                p_baleno = Policy(
                    customer_id=customer.id,
                    policy_number="BAL-2026-AN2",
                    vehicle_registration="MH14AN2222",
                    vehicle_make="Maruti Suzuki",
                    vehicle_model="Baleno",
                    vehicle_year=2021,
                    status="active",
                    coverage_type="comprehensive",
                    start_date=date(2026, 1, 1),
                    end_date=date(2026, 12, 31),
                    coverage_limit=Decimal("450000.00"),
                    deductible=Decimal("1500.00"),
                    zero_dep=True,
                )
                session.add_all([p_nexon, p_baleno])
                await session.flush()

                c1 = Claim(
                    customer_id=customer.id,
                    policy_id=p_nexon.id,
                    claim_number="CLM-AN-001",
                    status="approved",
                    description="Front bumper dent",
                    reported_repair_amount=Decimal("20000.00"),
                )
                c2 = Claim(
                    customer_id=customer.id,
                    policy_id=p_baleno.id,
                    claim_number="CLM-AN-002",
                    status="under_review",
                    description="High value crash",
                    reported_repair_amount=Decimal("120000.00"),
                )
                c_draft = Claim(
                    customer_id=customer.id,
                    policy_id=p_baleno.id,
                    claim_number="CLM-AN-DRAFT",
                    status="draft",
                    description="Draft only",
                )
                session.add_all([c1, c2, c_draft])
                await session.flush()

                r1 = WorkflowRun(
                    run_id="run-an-1",
                    claim_id=c1.id,
                    thread_id="t-an-1",
                    graph_version="demo-v2",
                    state_schema_version=5,
                    status="completed",
                    route="auto_approve",
                    fraud_score=10,
                    recommended_payout=Decimal("16000.00"),
                    assessment_summary={
                        "policy": {"summary_status": "succeeded"},
                        "estimate": {"evidence_coverage": 1.0, "reported_amount": 20000.0},
                        "fraud": {"evidence_risk_signals": []},
                        "investigation": {"status": "not_run"},
                        "claim_history": {},
                    },
                )
                r2 = WorkflowRun(
                    run_id="run-an-2",
                    claim_id=c2.id,
                    thread_id="t-an-2",
                    graph_version="demo-v2",
                    state_schema_version=5,
                    status="review_required",
                    route="fraud_investigation",
                    fraud_score=85,
                    recommended_payout=None,
                    assessment_summary={
                        "policy": {"summary_status": "fallback"},
                        "estimate": {
                            "evidence_coverage": 0.75,
                            "reported_amount": 120000.0,
                            "constructive_total_loss_risk": True,
                        },
                        "fraud": {
                            "evidence_risk_signals": [
                                "similar_image_across_claims",
                                "estimate_timeline_conflict",
                            ]
                        },
                        "investigation": {"status": "succeeded"},
                        "claim_history": {
                            "perceptually_similar_evidence": [{"claim_id": 1}]
                        },
                    },
                )
                session.add_all([r1, r2])
                await session.flush()

                session.add_all(
                    [
                        EstimateValidation(
                            workflow_run_id="run-an-1",
                            status="succeeded",
                            reported_amount=Decimal("20000.00"),
                        ),
                        EstimateValidation(
                            workflow_run_id="run-an-2",
                            status="succeeded",
                            reported_amount=Decimal("120000.00"),
                        ),
                        SettlementResult(
                            workflow_run_id="run-an-1",
                            status="succeeded",
                            currency="INR",
                            reported_amount=Decimal("20000.00"),
                            approved_amount=Decimal("17000.00"),
                            recommended_payout=Decimal("16000.00"),
                        ),
                        AgentExecutionLog(
                            workflow_run_id="run-an-1",
                            node_name="claim_intake",
                            agent_name="claim_intake",
                            model_name="gemini-2.5-flash",
                            status="succeeded",
                            attempt_number=1,
                            latency_ms=800,
                            started_at=now - timedelta(seconds=5),
                            completed_at=now - timedelta(seconds=4),
                        ),
                        AgentExecutionLog(
                            workflow_run_id="run-an-2",
                            node_name="claim_intake",
                            agent_name="claim_intake",
                            model_name="gemini-2.5-flash",
                            status="succeeded",
                            attempt_number=1,
                            latency_ms=1200,
                            started_at=now - timedelta(seconds=10),
                            completed_at=now - timedelta(seconds=8),
                        ),
                        AgentExecutionLog(
                            workflow_run_id="run-an-2",
                            node_name="claim_investigator",
                            agent_name="claim_investigator",
                            model_name="claude-sonnet-5",
                            status="succeeded",
                            attempt_number=1,
                            latency_ms=3400,
                            started_at=now - timedelta(seconds=8),
                            completed_at=now - timedelta(seconds=4),
                        ),
                    ]
                )
                await session.commit()

                customer_token = create_access_token(customer.id)
                admin_token = create_access_token(admin.id)
                officer_token = create_access_token(officer.id)

            app = create_app()
            app.state.claim_graph = build_claim_graph(MockClaimAgents(), MemorySaver())

            async def _db_override():
                async with sf() as s:
                    yield s

            app.dependency_overrides[get_db_session] = _db_override

            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                cust_resp = await client.get(
                    "/analytics/overview",
                    headers={"Authorization": f"Bearer {customer_token}"},
                )
                assert cust_resp.status_code == 403

                officer_resp = await client.get(
                    "/analytics/overview",
                    headers={"Authorization": f"Bearer {officer_token}"},
                )
                assert officer_resp.status_code == 200

                admin_resp = await client.get(
                    "/analytics/overview?days=30",
                    headers={"Authorization": f"Bearer {admin_token}"},
                )
                assert admin_resp.status_code == 200
                data = admin_resp.json()

                assert data["kpis"]["total_claims"] == 2
                assert data["kpis"]["draft_claims"] == 1
                assert data["kpis"]["auto_approved_count"] == 1
                assert data["kpis"]["stp_rate_pct"] == 50.0
                assert data["kpis"]["avg_fraud_score"] == 47.5

                assert data["financials"]["total_claimed_estimate"] == 140000.0
                assert data["financials"]["total_recommended_payout"] == 16000.0
                assert data["financials"]["total_savings_amount"] == 4000.0
                assert data["financials"]["ctl_flagged_count"] == 1

                assert data["ai_health"]["avg_evidence_coverage_pct"] == 87.5
                assert data["ai_health"]["investigator_invoked_count"] == 1
                assert data["ai_health"]["investigator_skipped_count"] == 1
                assert data["ai_health"]["policy_fallback_count"] == 1
                assert data["ai_health"]["perceptual_duplicate_hits"] == 1

                intake = next(
                    item for item in data["agent_telemetry"] if item["node_name"] == "claim_intake"
                )
                assert intake["run_count"] == 2
                assert intake["avg_latency_ms"] == 1000
                assert intake["p95_latency_ms"] == 1200
                assert len(data["recent_runs"]) == 2
        finally:
            await engine.dispose()

    asyncio.run(exercise())

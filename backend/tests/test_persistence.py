import asyncio
from datetime import date, datetime

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.base import Base
from app.db.models import (
    AgentExecutionLog,
    Claim,
    ClaimDocument,
    ClaimHistory,
    ClaimImage,
    ClaimReview,
    EstimateExtraction,
    EstimateExtractionItem,
    EstimateValidation,
    FraudAssessment,
    Policy,
    RepairCostMaster,
    RepairPriceReference,
    SettlementResult,
    User,
    WorkflowRun,
)
from app.db.repair_price_seed import REPAIR_PRICE_REFERENCES
from app.db.seed import SEED_CUSTOMER_EMAIL, seed_database
from app.policies.fixtures import DEMO_VEHICLES
from app.repositories.claims import (
    ClaimHistoryRepository,
    ClaimRepository,
    EvidenceRepository,
)
from app.repositories.policies import PolicyRepository
from app.repositories.repair_costs import RepairCostRepository, RepairPriceReferenceRepository
from app.repositories.users import UserRepository
from app.repositories.workflow_audit import WorkflowAuditRepository
from app.repositories.workflows import WorkflowRunRepository
from app.workflow.api_schemas import AssessmentReviewRequest
from app.workflow.execution_audit import AgentExecutionAuditWriter
from app.workflow.parts import SUPPORTED_PART_KEYS
from app.workflow.service import (
    AssessmentApprovalBlockedError,
    AssessmentNotRetryableError,
    WorkflowExecutionService,
)


def test_seed_is_repeatable_and_repositories_retrieve_mock_data() -> None:
    async def exercise() -> None:
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)

            session_factory = async_sessionmaker(engine, expire_on_commit=False)
            await seed_database(session_factory)
            await seed_database(session_factory)

            async with session_factory() as session:
                customer = await UserRepository(session).get_by_email(SEED_CUSTOMER_EMAIL)
                assert customer is not None
                assert customer.password_hash is None

                policies = PolicyRepository(session)
                active_policy = await policies.get_by_policy_number("POL001")
                assert active_policy is not None
                assert active_policy.status == "active"
                assert len(await policies.list_for_customer(customer.id)) == 3

                costs = await RepairCostRepository(session).get_active_by_part_keys(
                    ["BUMPER", "UNKNOWN"]
                )
                assert costs == []
                assert await RepairCostRepository(session).get_active_by_part_keys([]) == []

                history = await ClaimHistoryRepository(session).list_for_customer(customer.id)
                assert [item.mock_reference for item in history] == ["HIST002", "HIST001"]

                assert await session.scalar(select(func.count()).select_from(User)) == 1
                assert await session.scalar(select(func.count()).select_from(Policy)) == 3
                assert await session.scalar(select(func.count()).select_from(RepairCostMaster)) == 0
                price_references = await RepairPriceReferenceRepository(session).list_active()
                assert len(price_references) == len(REPAIR_PRICE_REFERENCES)
                assert sum(
                    item.reference_origin == "public_source" for item in price_references
                ) == 26
                assert sum(
                    item.reference_origin == "educational_fixture"
                    for item in price_references
                ) == len(price_references) - 26
                assert all(
                    item.source_url and item.source_url.startswith("https://")
                    for item in price_references
                    if item.reference_origin == "public_source"
                )
                assert all(
                    item.source_url is None and item.source_observed_at is None
                    for item in price_references
                    if item.reference_origin == "educational_fixture"
                )
                for vehicle in DEMO_VEHICLES:
                    vehicle_part_keys = {
                        item.scope_key
                        for item in price_references
                        if item.scope_type == "part"
                        and item.make == vehicle["vehicle_make"]
                        and item.model == vehicle["vehicle_model"]
                        and item.model_year == vehicle["vehicle_year"]
                    }
                    assert vehicle_part_keys == SUPPORTED_PART_KEYS
                operation_scopes = {
                    (item.vehicle_class, item.scope_key)
                    for item in price_references
                    if item.scope_type == "operation"
                }
                assert operation_scopes == {
                    (vehicle_class, operation)
                    for vehicle_class in {"compact_suv", "hatchback"}
                    for operation in {
                        "PANEL_ALIGNMENT",
                        "ALIGNMENT",
                        "DENTING",
                        "INSPECTION",
                        "LABOR",
                        "PAINTING",
                    }
                }
                assert await session.scalar(
                    select(func.count()).select_from(RepairPriceReference)
                ) == len(REPAIR_PRICE_REFERENCES)
                assert await session.scalar(select(func.count()).select_from(ClaimHistory)) == 2
        finally:
            await engine.dispose()

    asyncio.run(exercise())


def test_claim_history_counts_only_resolved_platform_claims() -> None:
    async def exercise() -> None:
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
            session_factory = async_sessionmaker(engine, expire_on_commit=False)
            async with session_factory() as session:
                customer = User(email="history.customer@example.test", role="customer")
                policy = Policy(
                    customer=customer,
                    policy_number="HISTORY001",
                    vehicle_registration="HISTORY001",
                    vehicle_make="Demo",
                    vehicle_model="Vehicle",
                    vehicle_year=2024,
                    status="active",
                    coverage_type="comprehensive",
                    start_date=date(2025, 1, 1),
                    end_date=date(2027, 1, 1),
                    coverage_limit=100_000,
                    deductible=1_000,
                    zero_dep=False,
                )
                session.add_all(
                    [
                        Claim(
                            customer=customer,
                            policy=policy,
                            claim_number="CLM-HISTORY-001",
                            status="approved",
                            description="Resolved prior claim one.",
                        ),
                        Claim(
                            customer=customer,
                            policy=policy,
                            claim_number="CLM-HISTORY-002",
                            status="fraud_confirmed",
                            description="Resolved prior claim two.",
                        ),
                        Claim(
                            customer=customer,
                            policy=policy,
                            claim_number="CLM-HISTORY-003",
                            status="under_review",
                            description="Unresolved claim must not count.",
                        ),
                        Claim(
                            customer=customer,
                            policy=policy,
                            claim_number="CLM-HISTORY-004",
                            status="approved",
                            description="Current claim must not count.",
                        ),
                    ]
                )
                await session.flush()
                claims = (
                    await session.scalars(
                        select(Claim).order_by(Claim.id)
                    )
                ).all()
                session.add(
                    ClaimHistory(
                        customer_id=customer.id,
                        mock_reference="HIST-LEGACY-001",
                        claim_date=date(2024, 1, 1),
                        claim_type="collision",
                        reported_amount=10_000,
                        outcome="paid",
                    )
                )
                await session.commit()

                count = await ClaimHistoryRepository(session).count_for_customer(
                    customer.id,
                    current_claim_id=claims[-1].id,
                )
                assert count == 3
        finally:
            await engine.dispose()

    asyncio.run(exercise())


def test_failed_workflow_can_be_retried_without_overwriting_its_history() -> None:
    class RetryGraph:
        async def ainvoke(self, graph_input, *, config):
            return {
                **graph_input,
                "workflow_status": "review_required",
                "route": "manual_review",
                "route_reasons": ["Manual review after recovery."],
            }

    async def exercise() -> None:
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
            session_factory = async_sessionmaker(engine, expire_on_commit=False)
            async with session_factory() as session:
                customer = User(email="retry.customer@example.test", role="customer")
                policy = Policy(
                    customer=customer,
                    policy_number="RETRY001",
                    vehicle_registration="RETRY001",
                    vehicle_make="Demo",
                    vehicle_model="Vehicle",
                    vehicle_year=2024,
                    status="active",
                    coverage_type="comprehensive",
                    start_date=date(2025, 1, 1),
                    end_date=date(2027, 1, 1),
                    coverage_limit=100_000,
                    deductible=1_000,
                    zero_dep=False,
                )
                claim = Claim(
                    customer=customer,
                    policy=policy,
                    claim_number="CLM-RETRY-001",
                    status="under_review",
                    description="Synthetic workflow recovery case.",
                )
                session.add(claim)
                await session.flush()
                old_run = WorkflowRun(
                    run_id="retry-old-run",
                    claim_id=claim.id,
                    thread_id="retry-old-thread",
                    graph_version="test",
                    state_schema_version=1,
                    status="failed",
                    error_code="workflow_execution_failed",
                )
                session.add(old_run)
                await session.commit()

                service = WorkflowExecutionService(session, RetryGraph())
                retry = await service.retry_failed(claim.id)
                assert retry.run_id != old_run.run_id
                assert retry.status == "review_required"
                assert old_run.status == "failed"
                assert claim.status == "under_review"
                with pytest.raises(AssessmentNotRetryableError):
                    await service.retry_failed(claim.id)
        finally:
            await engine.dispose()

    asyncio.run(exercise())


def test_workflow_service_blocks_approval_when_policy_is_ineligible() -> None:
    class UnusedGraph:
        async def ainvoke(self, *_args, **_kwargs):
            raise AssertionError("An ineligible claim must not resume into settlement.")

    async def exercise() -> None:
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
            session_factory = async_sessionmaker(engine, expire_on_commit=False)
            async with session_factory() as session:
                customer = User(email="blocked.customer@example.test", role="customer")
                policy = Policy(
                    customer=customer,
                    policy_number="BLOCKED001",
                    vehicle_registration="BLOCKED001",
                    vehicle_make="Demo",
                    vehicle_model="Vehicle",
                    vehicle_year=2024,
                    status="active",
                    coverage_type="third_party",
                    start_date=date(2025, 1, 1),
                    end_date=date(2027, 1, 1),
                    coverage_limit=100_000,
                    deductible=1_000,
                    zero_dep=False,
                )
                claim = Claim(
                    customer=customer,
                    policy=policy,
                    claim_number="CLM-BLOCKED-001",
                    status="under_review",
                    description="Synthetic ineligible approval test.",
                )
                session.add(claim)
                await session.flush()
                session.add(
                    WorkflowRun(
                        run_id="blocked-run",
                        claim_id=claim.id,
                        thread_id="blocked-thread",
                        graph_version="test",
                        state_schema_version=1,
                        status="review_required",
                        route="manual_review",
                        assessment_summary={
                            "policy": {
                                "status": "succeeded",
                                "eligible": False,
                            }
                        },
                    )
                )
                await session.commit()

                with pytest.raises(AssessmentApprovalBlockedError):
                    await WorkflowExecutionService(session, UnusedGraph()).review(
                        claim.id,
                        reviewer_id=7,
                        reviewer_role="claims_officer",
                        request=AssessmentReviewRequest(
                            decision="approve",
                            reason="Policy coverage is not eligible.",
                        ),
                    )
        finally:
            await engine.dispose()

    asyncio.run(exercise())


def test_empty_seed_cost_query_does_not_hit_database() -> None:
    async def exercise() -> None:
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
            session_factory = async_sessionmaker(engine)
            async with session_factory() as session:
                assert await RepairCostRepository(session).get_active_by_part_keys([]) == []
        finally:
            await engine.dispose()

    asyncio.run(exercise())


def test_claim_and_evidence_models_persist_with_repository_access() -> None:
    async def exercise() -> None:
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)

            session_factory = async_sessionmaker(engine, expire_on_commit=False)
            async with session_factory() as session:
                customer = User(email="claim.customer@example.test", role="customer")
                policy = Policy(
                    customer=customer,
                    policy_number="TEST001",
                    vehicle_registration="TEST1234",
                    vehicle_make="Demo",
                    vehicle_model="Vehicle",
                    vehicle_year=2024,
                    status="active",
                    coverage_type="comprehensive",
                    start_date=date(2025, 1, 1),
                    end_date=date(2027, 1, 1),
                    coverage_limit=100000,
                    deductible=1000,
                    zero_dep=False,
                )
                claim = Claim(
                    customer=customer,
                    policy=policy,
                    claim_number="CLM-TEST-001",
                    status="under_review",
                    incident_at=datetime(2026, 1, 1),
                    description="Synthetic test claim",
                    images=[
                        ClaimImage(
                            object_key="claims/test/image.jpg",
                            mime_type="image/jpeg",
                            sha256="a" * 64,
                        )
                    ],
                    documents=[
                        ClaimDocument(
                            object_key="claims/test/estimate.pdf",
                            document_type="garage_estimate",
                            mime_type="application/pdf",
                            sha256="b" * 64,
                        )
                    ],
                )
                session.add(claim)
                await session.flush()
                session.add(
                    WorkflowRun(
                        run_id="cleared-fraud-run",
                        claim_id=claim.id,
                        thread_id="cleared-fraud-thread",
                        graph_version="test-v1",
                        state_schema_version=2,
                        status="review_required",
                        route="fraud_cleared_review",
                    )
                )
                await session.commit()

                retrieved = await ClaimRepository(session).get_by_claim_number("CLM-TEST-001")
                assert retrieved is not None
                assert len(await EvidenceRepository(session).list_images(retrieved.id)) == 1
                assert len(await EvidenceRepository(session).list_documents(retrieved.id)) == 1
                (
                    officer_queue,
                    officer_total,
                    officer_actionable_total,
                    officer_handled_total,
                    officer_all_total,
                    _officer_auto_approved_total,
                ) = await WorkflowRunRepository(session).list_review_queue(
                    role="claims_officer",
                    reviewer_id=customer.id,
                    bucket="all",
                    limit=10,
                    offset=0,
                )
                (
                    investigator_queue,
                    investigator_total,
                    investigator_actionable_total,
                    investigator_handled_total,
                    investigator_all_total,
                    _investigator_auto_approved_total,
                ) = await WorkflowRunRepository(session).list_review_queue(
                    role="fraud_investigator",
                    reviewer_id=customer.id,
                    bucket="all",
                    limit=10,
                    offset=0,
                )
                assert officer_total == 1
                assert officer_actionable_total == 1
                assert officer_handled_total == 0
                assert officer_all_total == 1
                assert officer_queue[0][1].route == "fraud_cleared_review"
                assert investigator_total == 0
                assert investigator_actionable_total == 0
                assert investigator_handled_total == 0
                assert investigator_all_total == 0
                assert investigator_queue == []
        finally:
            await engine.dispose()

    asyncio.run(exercise())


def test_workflow_audit_records_and_results_persist_with_run() -> None:
    async def exercise() -> None:
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)

            session_factory = async_sessionmaker(engine, expire_on_commit=False)
            async with session_factory() as session:
                customer = User(email="audit.customer@example.test", role="customer")
                policy = Policy(
                    customer=customer,
                    policy_number="AUDIT001",
                    vehicle_registration="AUDIT001",
                    vehicle_make="Demo",
                    vehicle_model="Vehicle",
                    vehicle_year=2024,
                    status="active",
                    coverage_type="comprehensive",
                    start_date=date(2025, 1, 1),
                    end_date=date(2027, 1, 1),
                    coverage_limit=500_000,
                    deductible=1_000,
                    zero_dep=False,
                )
                claim = Claim(
                    customer=customer,
                    policy=policy,
                    claim_number="CLM-AUDIT-001",
                    status="submitted",
                    description="Synthetic audit persistence test",
                    documents=[
                        ClaimDocument(
                            object_key="audit/estimate.pdf",
                            document_type="garage_estimate",
                            mime_type="application/pdf",
                            sha256="c" * 64,
                        )
                    ],
                )
                session.add(claim)
                await session.flush()
                workflow_run = WorkflowRun(
                    run_id="audit-run-1",
                    claim_id=claim.id,
                    thread_id="audit-thread-1",
                    graph_version="demo-v1",
                    state_schema_version=1,
                    status="review_required",
                )
                session.add(workflow_run)
                await session.commit()
                document_id = claim.documents[0].id
                execution_writer = AgentExecutionAuditWriter(session_factory)
                execution_entry = {
                    "workflow_run_id": workflow_run.run_id,
                    "node_name": "claim_intake",
                    "agent_name": "claim_intake",
                    "model_name": "gemini-test",
                    "prompt_version": "claim-intake-v1",
                    "status": "succeeded",
                    "attempt_number": 1,
                    "latency_ms": 24,
                    "error_code": None,
                    "retryable": None,
                    "started_at": datetime(2026, 11, 20, 10, 0, 0),
                    "completed_at": datetime(2026, 11, 20, 10, 0, 1),
                }
                await execution_writer(execution_entry)
                await execution_writer(execution_entry)
                persisted_run = await WorkflowExecutionService(
                    session,
                    graph=None,
                )._update_from_state(
                    workflow_run,
                    {
                        "workflow_status": "completed",
                        "route": "reviewer_approved",
                        "route_reasons": ["Large variance reviewed."],
                        "review_request": {
                            "recommended_route": "fraud_investigation",
                        },
                        "errors": [],
                        "estimate_extraction": {
                            "status": "succeeded",
                            "reported_amount": 5_000.0,
                            "manual_reported_amount": 4_800.0,
                            "currency": "INR",
                            "source_evidence_id": document_id,
                            "extraction_method": "pdf_vision_llm",
                            "garage_name": "Synthetic Garage",
                            "confidence": 0.94,
                            "line_items": [
                                {
                                    "description": "Bumper replacement",
                                    "category": "part",
                                    "normalized_part_key": "BUMPER",
                                    "quantity": 1.0,
                                    "unit_amount": 5_000.0,
                                    "line_total": 5_000.0,
                                    "confidence": 0.96,
                                    "source_page": 1,
                                }
                            ],
                        },
                        "estimate_validation": {
                            "status": "succeeded",
                            "expected_amount": 33_000.0,
                            "expected_min": 28_000.0,
                            "expected_max": 38_000.0,
                            "reported_amount": 5_000.0,
                            "variance_score": 84.85,
                            "comparison_status": "market_range",
                            "market_range_position": "below",
                            "evidence_coverage": 1.0,
                            "cost_breakdown": {"parts": {"minimum": 20_000.0, "maximum": 28_000.0}},
                            "sources": [
                                {
                                    "source_id": "BUMPER-1",
                                    "scope": "BUMPER",
                                    "title": "Public price reference",
                                    "url": "https://example.test/bumper",
                                    "query": "Tata Nexon bumper price",
                                    "excerpt": "Example market listing.",
                                    "retrieved_at": "2026-11-24T00:00:00+00:00",
                                    "published_date": None,
                                }
                            ],
                            "market_research_status": "succeeded",
                            "market_notes": "Approximate market research.",
                            "repair_cost_version": "cost-v2",
                            "unpriced_parts": [],
                            "summary": "The estimate differs from catalog cost.",
                        },
                        "fraud_analysis": {
                            "status": "succeeded",
                            "anomaly_indicators": [],
                            "summary": "No cross-evidence mismatch was found.",
                        },
                        "fraud_result": {
                            "status": "succeeded",
                            "score": 28,
                            "category": "low",
                            "components": {"policy_behavior": 25.0},
                        },
                        "settlement_result": {
                            "status": "succeeded",
                            "currency": "INR",
                            "expected_cost": 33_000.0,
                            "reported_amount": 5_000.0,
                            "approved_amount": 33_000.0,
                            "recommended_payout": 32_000.0,
                            "rule_version": "demo-settlement-v1",
                        },
                        "policy_result": {
                            "status": "succeeded",
                            "coverage_limit": 500_000.0,
                            "deductible": 1_000.0,
                        },
                        "review_decision": {
                            "reviewer_id": str(customer.id),
                            "decision": "approve",
                            "reason": "Reviewed synthetic audit case.",
                        },
                        "review_decisions": [
                            {
                                "reviewer_id": str(customer.id),
                                "reviewer_role": "fraud_investigator",
                                "recommended_route": "fraud_investigation",
                                "decision": "not_fraud",
                                "reason": "The discrepancy has a documented explanation.",
                            },
                            {
                                "reviewer_id": str(customer.id),
                                "reviewer_role": "claims_officer",
                                "recommended_route": "fraud_cleared_review",
                                "decision": "approve",
                                "reason": "Approved after fraud was ruled out.",
                            },
                        ],
                    },
                )

                assert persisted_run.status == "completed"
                assert (
                    await session.scalar(select(func.count()).select_from(AgentExecutionLog)) == 1
                )
                assert (
                    await session.scalar(select(func.count()).select_from(EstimateExtraction)) == 1
                )
                assert (
                    await session.scalar(select(func.count()).select_from(EstimateExtractionItem))
                    == 1
                )
                assert (
                    await session.scalar(select(func.count()).select_from(EstimateValidation)) == 1
                )
                market_estimate = await WorkflowAuditRepository(session).get_estimate_validation(
                    workflow_run.run_id
                )
                assert market_estimate is not None
                assert market_estimate.expected_min_amount == 28_000
                assert market_estimate.expected_max_amount == 38_000
                assert market_estimate.market_evidence_coverage == 1
                assert market_estimate.market_sources[0]["source_id"] == "BUMPER-1"
                assert await session.scalar(select(func.count()).select_from(FraudAssessment)) == 1
                assert await session.scalar(select(func.count()).select_from(SettlementResult)) == 1
                assert await session.scalar(select(func.count()).select_from(ClaimReview)) == 2
                settlement = await session.scalar(select(SettlementResult))
                assert settlement is not None
                assert settlement.expected_cost == 33_000
                assert settlement.recommended_payout == 32_000
                reviews = await WorkflowAuditRepository(session).list_reviews(workflow_run.run_id)
                assert [review.review_sequence for review in reviews] == [1, 2]
                assert [review.reviewer_role for review in reviews] == [
                    "fraud_investigator",
                    "claims_officer",
                ]
                assert [review.recommended_route for review in reviews] == [
                    "fraud_investigation",
                    "fraud_cleared_review",
                ]
                await WorkflowAuditRepository(session).record_review(
                    workflow_run_id=workflow_run.run_id,
                    reviewer_id=customer.id,
                    reviewer_role="fraud_investigator",
                    review_sequence=1,
                    recommended_route="fraud_investigation",
                    decision="not_fraud",
                    comment="The discrepancy has a documented explanation.",
                    created_at=datetime(2026, 11, 20, 10, 0, 0),
                )
                await session.commit()
                assert await session.scalar(select(func.count()).select_from(ClaimReview)) == 2
                extraction = await session.scalar(select(EstimateExtraction))
                assert extraction is not None
                assert extraction.extraction_method == "pdf_vision_llm"
                assert extraction.reported_total == 4_800
                assert extraction.extracted_total == 5_000
                estimate_document = await session.get(ClaimDocument, document_id)
                assert estimate_document is not None
                assert estimate_document.parse_status == "succeeded"
                item = await session.scalar(select(EstimateExtractionItem))
                assert item is not None
                assert item.normalized_part_key == "BUMPER"
                assert item.line_total == 5_000
        finally:
            await engine.dispose()

    asyncio.run(exercise())


def test_unknown_user_is_not_found() -> None:
    async def exercise() -> None:
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
            session_factory = async_sessionmaker(engine)
            async with session_factory() as session:
                assert await UserRepository(session).get_by_id(-1) is None
        finally:
            await engine.dispose()

    asyncio.run(exercise())


def test_settings_reject_non_async_mysql_url() -> None:
    from pydantic import ValidationError

    from app.core.config import Settings

    with pytest.raises(ValidationError, match="mysql\\+asyncmy://"):
        Settings(database_url="mysql://user:pass@localhost/db")

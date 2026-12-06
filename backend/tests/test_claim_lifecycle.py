import asyncio
from datetime import date

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.claims.lifecycle import (
    ClaimLifecycleTransitionError,
    claim_status_for_workflow,
    transition_claim_status,
)
from app.claims.schemas import ClaimStatus
from app.db.base import Base
from app.db.models import Claim, Policy, User, WorkflowRun
from app.workflow.api_schemas import AssessmentReviewRequest
from app.workflow.service import (
    AssessmentDecisionNotAllowedError,
    AssessmentReviewerNotAllowedError,
    WorkflowExecutionService,
)


@pytest.mark.parametrize(
    ("workflow_status", "settlement_succeeded", "expected"),
    [
        ("running", False, ClaimStatus.PROCESSING),
        ("review_required", False, ClaimStatus.UNDER_REVIEW),
        ("needs_input", False, ClaimStatus.ACTION_REQUIRED),
        ("completed", True, ClaimStatus.APPROVED),
        ("completed", False, ClaimStatus.UNDER_REVIEW),
        ("closed", False, ClaimStatus.REJECTED),
        ("fraud_confirmed", False, ClaimStatus.FRAUD_CONFIRMED),
        ("failed", False, ClaimStatus.UNDER_REVIEW),
        ("failed_validation", False, ClaimStatus.UNDER_REVIEW),
    ],
)
def test_maps_workflow_status_to_customer_claim_status(
    workflow_status: str,
    settlement_succeeded: bool,
    expected: ClaimStatus,
) -> None:
    assert (
        claim_status_for_workflow(
            workflow_status,
            settlement_succeeded=settlement_succeeded,
        )
        == expected
    )


def test_allows_claim_lifecycle_transitions_and_legacy_submitted_claims() -> None:
    assert transition_claim_status("draft", ClaimStatus.PROCESSING) == ClaimStatus.PROCESSING
    assert (
        transition_claim_status("submitted", ClaimStatus.UNDER_REVIEW)
        == ClaimStatus.UNDER_REVIEW
    )
    assert (
        transition_claim_status("under_review", ClaimStatus.ACTION_REQUIRED)
        == ClaimStatus.ACTION_REQUIRED
    )
    assert (
        transition_claim_status("action_required", ClaimStatus.PROCESSING)
        == ClaimStatus.PROCESSING
    )
    assert (
        transition_claim_status("under_review", ClaimStatus.FRAUD_CONFIRMED)
        == ClaimStatus.FRAUD_CONFIRMED
    )


def test_rejects_invalid_or_terminal_claim_status_transitions() -> None:
    with pytest.raises(ClaimLifecycleTransitionError):
        transition_claim_status("draft", ClaimStatus.APPROVED)
    with pytest.raises(ClaimLifecycleTransitionError):
        transition_claim_status("approved", ClaimStatus.REJECTED)
    with pytest.raises(ValueError):
        claim_status_for_workflow("unknown", settlement_succeeded=False)


def test_generic_approval_cannot_bypass_fraud_adjudication() -> None:
    async def exercise() -> None:
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)

            session_factory = async_sessionmaker(engine, expire_on_commit=False)
            async with session_factory() as session:
                customer = User(email="fraud-route@example.test", role="customer")
                policy = Policy(
                    customer=customer,
                    policy_number="FRAUD001",
                    vehicle_registration="FRAUD001",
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
                    claim_number="CLM-FRAUD-001",
                    status="under_review",
                    description="Synthetic fraud route test claim.",
                )
                session.add(claim)
                await session.flush()
                run = WorkflowRun(
                    run_id="fraud-route-run",
                    claim_id=claim.id,
                    thread_id="fraud-route-thread",
                    graph_version="test-v1",
                    state_schema_version=1,
                    status="review_required",
                    route="fraud_investigation",
                )
                session.add(run)
                await session.commit()

                with pytest.raises(AssessmentDecisionNotAllowedError):
                    await WorkflowExecutionService(session, graph=None).review(
                        claim.id,
                        reviewer_id=1,
                        request=AssessmentReviewRequest(
                            decision="approve",
                            reason="This generic approval must not bypass adjudication.",
                        ),
                    )

                with pytest.raises(AssessmentReviewerNotAllowedError):
                    await WorkflowExecutionService(session, graph=None).review(
                        claim.id,
                        reviewer_id=1,
                        reviewer_role="claims_officer",
                        request=AssessmentReviewRequest(
                            decision="not_fraud",
                            reason="This user is not an investigator.",
                        ),
                    )
        finally:
            await engine.dispose()

    asyncio.run(exercise())

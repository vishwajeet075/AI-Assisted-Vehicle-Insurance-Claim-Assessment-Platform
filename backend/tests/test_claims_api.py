import asyncio
import tempfile
from pathlib import Path

import httpx
from langgraph.checkpoint.memory import MemorySaver
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api.evidence import get_evidence_storage
from app.auth.roles import Role
from app.auth.tokens import create_access_token
from app.core.config import get_settings
from app.db.base import Base
from app.db.models import User
from app.db.seed import SEED_CUSTOMER_EMAIL, seed_database
from app.db.session import get_db_session
from app.evidence.storage import LocalEvidenceStorage
from app.main import create_app
from app.workflow.agents import MockClaimAgents
from app.workflow.graph import build_claim_graph

TEST_JWT_SECRET = "test-secret-for-claim-api-tests-only-123456"


def test_claim_lifecycle_and_role_scoped_access(monkeypatch) -> None:
    monkeypatch.setenv("APP_JWT_SECRET", TEST_JWT_SECRET)
    get_settings.cache_clear()

    async def exercise() -> None:
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)

            session_factory = async_sessionmaker(engine, expire_on_commit=False)
            await seed_database(session_factory)
            async with session_factory() as session:
                customer = await session.scalar(
                    select(User).where(User.email == SEED_CUSTOMER_EMAIL)
                )
                assert customer is not None
                other_customer = User(
                    email="other.customer@example.com",
                    role=Role.CUSTOMER.value,
                    is_active=True,
                )
                officer = User(
                    email="claims.officer@example.com",
                    role=Role.CLAIMS_OFFICER.value,
                    is_active=True,
                )
                investigator = User(
                    email="fraud.investigator@example.com",
                    role=Role.FRAUD_INVESTIGATOR.value,
                    is_active=True,
                )
                admin = User(
                    email="administrator@example.com",
                    role=Role.ADMIN.value,
                    is_active=True,
                )
                session.add_all([other_customer, officer, investigator, admin])
                await session.commit()
                customer_token = create_access_token(customer.id)
                other_token = create_access_token(other_customer.id)
                officer_token = create_access_token(officer.id)
                investigator_token = create_access_token(investigator.id)
                admin_token = create_access_token(admin.id)

            application = create_app()

            class FixedEstimateExtractionAgent:
                model = "test-estimate-extractor"
                prompt_version = "test-v1"

                async def estimate_extraction(self, state):
                    source_id = next(
                        item["evidence_id"]
                        for item in state["evidence_refs"]
                        if item["kind"] == "garage_estimate"
                    )
                    return {
                        "status": "succeeded",
                        "reported_amount": 15_000.0,
                        "manual_reported_amount": state["reported_repair_amount"],
                        "currency": "INR",
                        "source_evidence_id": source_id,
                        "extraction_method": "pdf_vision_llm",
                        "confidence": 0.95,
                        "line_items": [
                            {
                                "description": "Bumper replacement",
                                "category": "part",
                                "normalized_part_key": "BUMPER",
                                "quantity": 1.0,
                                "unit_amount": 15_000.0,
                                "line_total": 15_000.0,
                                "confidence": 0.95,
                                "source_page": 1,
                            }
                        ],
                    }

                async def aclose(self) -> None:
                    return None

            application.state.claim_graph = build_claim_graph(
                MockClaimAgents(
                    prior_claim_count=2,
                    policy_behavior_flags=("recent_change",),
                    estimate_extraction_adapter=FixedEstimateExtractionAgent(),
                ),
                MemorySaver(),
            )
            evidence_directory = tempfile.TemporaryDirectory()

            async def override_db_session():
                async with session_factory() as session:
                    yield session

            application.dependency_overrides[get_evidence_storage] = lambda: LocalEvidenceStorage(
                Path(evidence_directory.name)
            )
            application.dependency_overrides[get_db_session] = override_db_session
            try:
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=application),
                    base_url="http://test",
                ) as client:
                    customer_headers = {"Authorization": f"Bearer {customer_token}"}
                    other_headers = {"Authorization": f"Bearer {other_token}"}
                    officer_headers = {"Authorization": f"Bearer {officer_token}"}
                    investigator_headers = {"Authorization": f"Bearer {investigator_token}"}
                    admin_headers = {"Authorization": f"Bearer {admin_token}"}

                    future_incident = await client.post(
                        "/claims",
                        headers=customer_headers,
                        json={
                            "policy_number": "POL001",
                            "incident_at": "2099-12-02T10:30:00Z",
                            "description": "A road collision damaged the front bumper.",
                            "reported_repair_amount": 15000,
                        },
                    )
                    assert future_incident.status_code == 422

                    created = await client.post(
                        "/claims",
                        headers=customer_headers,
                        json={
                            "policy_number": " pol001 ",
                            "incident_at": "2026-10-12T10:30:00Z",
                            "description": "Front bumper damage after a road collision.",
                            "reported_repair_amount": 15000,
                        },
                    )
                    assert created.status_code == 201
                    claim = created.json()
                    assert claim["claim_number"].startswith("CLM-")
                    assert claim["policy_number"] == "POL001"
                    assert claim["status"] == "draft"
                    assert claim["reported_repair_amount"] == 15000

                    own_claim = await client.get(f"/claims/{claim['id']}", headers=customer_headers)
                    assert own_claim.status_code == 200
                    assert own_claim.json()["id"] == claim["id"]
                    assert own_claim.json()["policy"]["vehicle_make"] == "Tata"
                    assert own_claim.json()["policy"]["vehicle_model"] == "Nexon"
                    assert own_claim.json()["policy"]["coverage_limit"] == 500000

                    cross_customer_claim = await client.get(
                        f"/claims/{claim['id']}", headers=other_headers
                    )
                    assert cross_customer_claim.status_code == 404

                    own_list = await client.get(
                        "/claims?limit=1&offset=0", headers=customer_headers
                    )
                    assert own_list.status_code == 200
                    assert own_list.json()["total"] == 1
                    assert len(own_list.json()["items"]) == 1

                    other_list = await client.get("/claims", headers=other_headers)
                    assert other_list.status_code == 200
                    assert other_list.json()["total"] == 0

                    staff_list = await client.get("/claims", headers=officer_headers)
                    assert staff_list.status_code == 403

                    customer_policies = await client.get("/policies/mine", headers=customer_headers)
                    assert customer_policies.status_code == 200
                    assert [policy["policy_number"] for policy in customer_policies.json()] == [
                        "POL001",
                        "POL002",
                        "POL003",
                    ]
                    other_policies = await client.get("/policies/mine", headers=other_headers)
                    assert other_policies.status_code == 200
                    assert other_policies.json() == []
                    staff_policies = await client.get("/policies/mine", headers=officer_headers)
                    assert staff_policies.status_code == 403

                    incomplete_submission = await client.post(
                        f"/claims/{claim['id']}/submit", headers=customer_headers
                    )
                    assert incomplete_submission.status_code == 422
                    assert "vehicle image" in incomplete_submission.json()["detail"]

                    image_bytes = b"\xff\xd8\xff" + b"synthetic-image"
                    image_upload = await client.post(
                        f"/claims/{claim['id']}/images",
                        headers=customer_headers,
                        files={"file": ("front.jpg", image_bytes, "image/jpeg")},
                    )
                    assert image_upload.status_code == 201
                    image_metadata = image_upload.json()
                    assert image_metadata["mime_type"] == "image/jpeg"
                    assert image_metadata["size_bytes"] == len(image_bytes)
                    assert image_metadata["created_at"] is not None

                    image_content = await client.get(
                        f"/claims/{claim['id']}/images/{image_metadata['id']}/content",
                        headers=customer_headers,
                    )
                    assert image_content.status_code == 200
                    assert image_content.content == image_bytes
                    assert image_content.headers["content-type"] == "image/jpeg"
                    assert image_content.headers["x-content-type-options"] == "nosniff"

                    other_image_content = await client.get(
                        f"/claims/{claim['id']}/images/{image_metadata['id']}/content",
                        headers=other_headers,
                    )
                    assert other_image_content.status_code == 404

                    duplicate_image = await client.post(
                        f"/claims/{claim['id']}/images",
                        headers=customer_headers,
                        files={"file": ("another-name.jpg", image_bytes, "image/jpeg")},
                    )
                    assert duplicate_image.status_code == 409

                    document_bytes = b"%PDF-1.4\nsynthetic-estimate"
                    document_upload = await client.post(
                        f"/claims/{claim['id']}/documents",
                        headers=customer_headers,
                        data={"document_type": "garage_estimate"},
                        files={"file": ("estimate.pdf", document_bytes, "application/pdf")},
                    )
                    assert document_upload.status_code == 201
                    assert document_upload.json()["document_type"] == "garage_estimate"
                    assert document_upload.json()["size_bytes"] == len(document_bytes)
                    assert document_upload.json()["created_at"] is not None
                    document_id = document_upload.json()["id"]

                    document_content = await client.get(
                        f"/claims/{claim['id']}/documents/{document_id}/content",
                        headers=customer_headers,
                    )
                    assert document_content.status_code == 200
                    assert document_content.content == document_bytes
                    assert document_content.headers["content-type"] == "application/pdf"

                    evidence_list = await client.get(
                        f"/claims/{claim['id']}/evidence", headers=customer_headers
                    )
                    assert evidence_list.status_code == 200
                    assert len(evidence_list.json()["images"]) == 1
                    assert len(evidence_list.json()["documents"]) == 1

                    removable_image = await client.post(
                        f"/claims/{claim['id']}/images",
                        headers=customer_headers,
                        files={
                            "file": (
                                "rear.jpg",
                                b"\xff\xd8\xff" + b"second-synthetic-image",
                                "image/jpeg",
                            )
                        },
                    )
                    assert removable_image.status_code == 201
                    removable_image_id = removable_image.json()["id"]
                    cross_customer_delete = await client.delete(
                        f"/claims/{claim['id']}/images/{removable_image_id}",
                        headers=other_headers,
                    )
                    assert cross_customer_delete.status_code == 404
                    image_delete = await client.delete(
                        f"/claims/{claim['id']}/images/{removable_image_id}",
                        headers=customer_headers,
                    )
                    assert image_delete.status_code == 204
                    remaining_files = [
                        path for path in Path(evidence_directory.name).rglob("*") if path.is_file()
                    ]
                    assert len(remaining_files) == 2
                    missing_image_content = await client.get(
                        f"/claims/{claim['id']}/images/{removable_image_id}/content",
                        headers=customer_headers,
                    )
                    assert missing_image_content.status_code == 404

                    document_delete = await client.delete(
                        f"/claims/{claim['id']}/documents/{document_id}",
                        headers=customer_headers,
                    )
                    assert document_delete.status_code == 204
                    remaining_files = [
                        path for path in Path(evidence_directory.name).rglob("*") if path.is_file()
                    ]
                    assert len(remaining_files) == 1
                    incomplete_after_delete = await client.post(
                        f"/claims/{claim['id']}/submit", headers=customer_headers
                    )
                    assert incomplete_after_delete.status_code == 422
                    document_upload = await client.post(
                        f"/claims/{claim['id']}/documents",
                        headers=customer_headers,
                        data={"document_type": "garage_estimate"},
                        files={"file": ("estimate.pdf", document_bytes, "application/pdf")},
                    )
                    assert document_upload.status_code == 201
                    document_id = document_upload.json()["id"]

                    other_evidence = await client.get(
                        f"/claims/{claim['id']}/evidence", headers=other_headers
                    )
                    assert other_evidence.status_code == 404

                    other_upload = await client.post(
                        f"/claims/{claim['id']}/images",
                        headers=other_headers,
                        files={"file": ("front.jpg", image_bytes, "image/jpeg")},
                    )
                    assert other_upload.status_code == 404

                    invalid_image = await client.post(
                        f"/claims/{claim['id']}/images",
                        headers=customer_headers,
                        files={"file": ("bad.jpg", b"not-an-image", "image/jpeg")},
                    )
                    assert invalid_image.status_code == 415

                    staff_upload = await client.post(
                        f"/claims/{claim['id']}/images",
                        headers=officer_headers,
                        files={"file": ("front.jpg", image_bytes, "image/jpeg")},
                    )
                    assert staff_upload.status_code == 403

                    submission = await client.post(
                        f"/claims/{claim['id']}/submit", headers=customer_headers
                    )
                    assert submission.status_code == 200
                    assert submission.json()["status"] == "under_review"
                    assessment = await client.get(
                        f"/claims/{claim['id']}/assessment",
                        headers=customer_headers,
                    )
                    assert assessment.status_code == 200
                    assert assessment.json()["status"] == "review_required"
                    assert assessment.json()["route"] == "manual_review"
                    assert assessment.json()["fraud_score"] is None
                    assert assessment.json()["assessment_summary"] is None
                    assert assessment.json()["review_history"] == []
                    assert {
                        event["event_type"] for event in assessment.json()["timeline_events"]
                    } >= {"claim_submitted", "assessment_started", "claims_review_started"}
                    assert assessment.json()["route_reasons"] == []
                    staff_assessment = await client.get(
                        f"/claims/{claim['id']}/assessment",
                        headers=officer_headers,
                    )
                    assert staff_assessment.status_code == 200
                    assert (
                        staff_assessment.json()["assessment_summary"]["damage"]["confidence"] == 0.9
                    )
                    assert (
                        staff_assessment.json()["assessment_summary"]["claim_history"][
                            "prior_claim_count"
                        ]
                        == 2
                    )
                    assert (
                        "estimate_variance"
                        not in staff_assessment.json()["assessment_summary"]["fraud"]["components"]
                    )
                    invalid_retry = await client.post(
                        f"/claims/{claim['id']}/assessment/retry",
                        headers=officer_headers,
                    )
                    assert invalid_retry.status_code == 409
                    officer_queue = await client.get(
                        "/claims/review-queue",
                        headers=officer_headers,
                    )
                    assert officer_queue.status_code == 200
                    assert officer_queue.json()["total"] == 1
                    assert officer_queue.json()["items"][0]["claim_id"] == claim["id"]
                    officer_actionable = await client.get(
                        "/claims/review-queue?bucket=actionable",
                        headers=officer_headers,
                    )
                    assert officer_actionable.json()["total"] == 1
                    officer_handled = await client.get(
                        "/claims/review-queue?bucket=handled",
                        headers=officer_headers,
                    )
                    assert officer_handled.json()["total"] == 0
                    investigator_queue = await client.get(
                        "/claims/review-queue",
                        headers=investigator_headers,
                    )
                    assert investigator_queue.status_code == 200
                    assert investigator_queue.json()["total"] == 0
                    investigator_claim = await client.get(
                        f"/claims/{claim['id']}",
                        headers=investigator_headers,
                    )
                    assert investigator_claim.status_code == 404
                    officer_claim = await client.get(
                        f"/claims/{claim['id']}",
                        headers=officer_headers,
                    )
                    assert officer_claim.status_code == 200

                    fraud_referral = await client.post(
                        f"/claims/{claim['id']}/assessment/review",
                        headers=officer_headers,
                        json={
                            "decision": "refer_fraud",
                            "reason": "The evidence indicators need specialist assessment.",
                        },
                    )
                    assert fraud_referral.status_code == 200
                    assert fraud_referral.json()["route"] == "fraud_investigation"
                    assert fraud_referral.json()["status"] == "review_required"
                    customer_handoff = await client.get(
                        f"/claims/{claim['id']}/assessment",
                        headers=customer_headers,
                    )
                    assert customer_handoff.json()["route"] == "manual_review"
                    assert customer_handoff.json()["fraud_score"] is None
                    assert customer_handoff.json()["route_reasons"] == []
                    assert customer_handoff.json()["review_history"] == []
                    assert customer_handoff.json()["timeline_events"][-1]["event_type"] == (
                        "additional_review_started"
                    )
                    assert "fraud" not in customer_handoff.json()["timeline_events"][-1][
                        "message"
                    ].lower()
                    officer_work = await client.get(
                        "/claims/review-queue",
                        headers=officer_headers,
                    )
                    assert officer_work.json()["total"] == 1
                    assert officer_work.json()["actionable_total"] == 0
                    assert officer_work.json()["items"][0]["is_actionable"] is False
                    assert officer_work.json()["items"][0]["last_decision"] == "refer_fraud"
                    assert officer_work.json()["handled_total"] == 1
                    officer_handled = await client.get(
                        "/claims/review-queue?bucket=handled",
                        headers=officer_headers,
                    )
                    assert officer_handled.json()["total"] == 1
                    investigator_queue = await client.get(
                        "/claims/review-queue",
                        headers=investigator_headers,
                    )
                    assert investigator_queue.json()["total"] == 1
                    assert investigator_queue.json()["actionable_total"] == 1
                    investigator_claim = await client.get(
                        f"/claims/{claim['id']}",
                        headers=investigator_headers,
                    )
                    assert investigator_claim.status_code == 200
                    invalid_investigator_action = await client.post(
                        f"/claims/{claim['id']}/assessment/review",
                        headers=investigator_headers,
                        json={
                            "decision": "approve",
                            "reason": "Investigators do not approve claim coverage.",
                        },
                    )
                    assert invalid_investigator_action.status_code == 409
                    fraud_cleared = await client.post(
                        f"/claims/{claim['id']}/assessment/review",
                        headers=investigator_headers,
                        json={
                            "decision": "not_fraud",
                            "reason": "The claim evidence supports the stated incident.",
                        },
                    )
                    assert fraud_cleared.status_code == 200
                    assert fraud_cleared.json()["route"] == "fraud_cleared_review"
                    assert [
                        entry["decision"] for entry in fraud_cleared.json()["review_history"]
                    ] == ["refer_fraud", "not_fraud"]
                    customer_return = await client.get(
                        f"/claims/{claim['id']}/assessment",
                        headers=customer_headers,
                    )
                    assert customer_return.json()["timeline_events"][-1]["event_type"] == (
                        "returned_to_claims_team"
                    )
                    assert customer_return.json()["route"] == "manual_review"
                    assert customer_return.json()["review_history"] == []
                    officer_work = await client.get(
                        "/claims/review-queue",
                        headers=officer_headers,
                    )
                    assert officer_work.json()["actionable_total"] == 1
                    investigator_work = await client.get(
                        "/claims/review-queue",
                        headers=investigator_headers,
                    )
                    assert investigator_work.json()["total"] == 1
                    assert investigator_work.json()["actionable_total"] == 0
                    assert investigator_work.json()["handled_total"] == 1
                    historical_investigator_claim = await client.get(
                        f"/claims/{claim['id']}",
                        headers=investigator_headers,
                    )
                    assert historical_investigator_claim.status_code == 200

                    officer_evidence = await client.get(
                        f"/claims/{claim['id']}/evidence",
                        headers=officer_headers,
                    )
                    assert officer_evidence.status_code == 200
                    investigator_evidence = await client.get(
                        f"/claims/{claim['id']}/evidence",
                        headers=investigator_headers,
                    )
                    assert investigator_evidence.status_code == 200
                    admin_evidence = await client.get(
                        f"/claims/{claim['id']}/evidence",
                        headers=admin_headers,
                    )
                    assert admin_evidence.status_code == 200
                    customer_queue = await client.get(
                        "/claims/review-queue",
                        headers=customer_headers,
                    )
                    assert customer_queue.status_code == 403
                    admin_queue = await client.get(
                        "/claims/review-queue",
                        headers=admin_headers,
                    )
                    assert admin_queue.status_code == 200
                    assert admin_queue.json()["total"] == 1

                    estimate_extraction = assessment.json()["estimate_extraction"]
                    assert estimate_extraction["status"] == "succeeded"
                    assert estimate_extraction["extraction_method"] == "pdf_vision_llm"
                    assert estimate_extraction["extracted_total"] == 15_000
                    assert estimate_extraction["line_items"][0]["normalized_part_key"] == "BUMPER"

                    customer_review = await client.post(
                        f"/claims/{claim['id']}/assessment/review",
                        headers=customer_headers,
                        json={
                            "decision": "approve",
                            "reason": "Customer cannot provide a review decision.",
                        },
                    )
                    assert customer_review.status_code == 403

                    other_assessment = await client.get(
                        f"/claims/{claim['id']}/assessment",
                        headers=other_headers,
                    )
                    assert other_assessment.status_code == 404

                    evidence_request = await client.post(
                        f"/claims/{claim['id']}/assessment/review",
                        headers=officer_headers,
                        json={
                            "decision": "request_more_evidence",
                            "reason": "Upload a clearer photo of the damaged bumper.",
                        },
                    )
                    assert evidence_request.status_code == 200
                    assert evidence_request.json()["status"] == "needs_input"
                    assert evidence_request.json()["review_history"][-1]["decision"] == (
                        "request_more_evidence"
                    )

                    action_required_claim = await client.get(
                        f"/claims/{claim['id']}", headers=customer_headers
                    )
                    assert action_required_claim.json()["status"] == "action_required"
                    evidence_action = await client.get(
                        f"/claims/{claim['id']}/assessment", headers=customer_headers
                    )
                    assert evidence_action.json()["evidence_request_open"] is True
                    assert evidence_action.json()["can_resubmit"] is False
                    assert evidence_action.json()["review_history"] == []
                    assert evidence_action.json()["evidence_request_message"] == (
                        "Upload a clearer photo of the damaged bumper."
                    )
                    no_evidence_resubmit = await client.post(
                        f"/claims/{claim['id']}/resubmit", headers=customer_headers
                    )
                    assert no_evidence_resubmit.status_code == 409

                    additional_evidence = await client.post(
                        f"/claims/{claim['id']}/images",
                        headers=customer_headers,
                        files={
                            "file": (
                                "clearer-bumper.jpg",
                                b"\xff\xd8\xff" + b"new-clearer-bumper-photo",
                                "image/jpeg",
                            )
                        },
                    )
                    assert additional_evidence.status_code == 201
                    evidence_action = await client.get(
                        f"/claims/{claim['id']}/assessment", headers=customer_headers
                    )
                    assert evidence_action.json()["can_resubmit"] is True

                    resubmission = await client.post(
                        f"/claims/{claim['id']}/resubmit", headers=customer_headers
                    )
                    assert resubmission.status_code == 200
                    assert resubmission.json()["status"] == "under_review"
                    reassessment = await client.get(
                        f"/claims/{claim['id']}/assessment", headers=customer_headers
                    )
                    assert reassessment.json()["route"] == "manual_review"
                    assert reassessment.json()["review_history"] == []
                    assert any(
                        event["event_type"] == "additional_evidence_submitted"
                        for event in reassessment.json()["timeline_events"]
                    )

                    bad_override = await client.post(
                        f"/claims/{claim['id']}/assessment/review",
                        headers=officer_headers,
                        json={
                            "decision": "approve",
                            "reason": "Override exceeds estimate.",
                            "approved_amount_override": 20000,
                        },
                    )
                    assert bad_override.status_code == 409

                    review = await client.post(
                        f"/claims/{claim['id']}/assessment/review",
                        headers=officer_headers,
                        json={
                            "decision": "approve",
                            "reason": "Reviewed the additional bumper photo.",
                        },
                    )
                    assert review.status_code == 200
                    assert review.json()["status"] == "completed"
                    assert review.json()["route"] == "reviewer_approved"
                    assert review.json()["recommended_payout"] == 8000
                    assert review.json()["settlement"]["reported_amount"] == 15000
                    assert review.json()["settlement"]["approved_amount"] == 9000
                    assert review.json()["settlement"]["parts_depreciation"] == 6000
                    assert review.json()["settlement"]["zero_depreciation_applied"] is False
                    assert review.json()["settlement"]["deductible"] == 1000
                    assert review.json()["settlement"]["recommended_payout"] == 8000
                    assert [entry["decision"] for entry in review.json()["review_history"]] == [
                        "refer_fraud",
                        "not_fraud",
                        "request_more_evidence",
                        "approve",
                    ]
                    assert [
                        entry["reviewer_role"] for entry in review.json()["review_history"]
                    ] == [
                        "claims_officer",
                        "fraud_investigator",
                        "claims_officer",
                        "claims_officer",
                    ]
                    customer_approved_assessment = await client.get(
                        f"/claims/{claim['id']}/assessment",
                        headers=customer_headers,
                    )
                    assert customer_approved_assessment.json()["settlement"][
                        "recommended_payout"
                    ] == 8000
                    assert customer_approved_assessment.json()["review_history"] == []
                    assert customer_approved_assessment.json()["fraud_score"] is None
                    approved_claim = await client.get(
                        f"/claims/{claim['id']}", headers=customer_headers
                    )
                    assert approved_claim.status_code == 200
                    assert approved_claim.json()["status"] == "approved"
                    approved_officer_queue = await client.get(
                        "/claims/review-queue",
                        headers=officer_headers,
                    )
                    assert approved_officer_queue.status_code == 200
                    assert approved_officer_queue.json()["total"] == 1
                    assert approved_officer_queue.json()["actionable_total"] == 0
                    assert approved_officer_queue.json()["handled_total"] == 1
                    updated_admin_queue = await client.get(
                        "/claims/review-queue",
                        headers=admin_headers,
                    )
                    assert updated_admin_queue.status_code == 200
                    assert updated_admin_queue.json()["total"] == 1
                    assert updated_admin_queue.json()["all_total"] == 1
                    assert updated_admin_queue.json()["items"][0]["claim_status"] == "approved"

                    submitted_list = await client.get(
                        "/claims?status=submitted", headers=customer_headers
                    )
                    assert submitted_list.status_code == 200
                    assert submitted_list.json()["total"] == 1

                    repeated_submission = await client.post(
                        f"/claims/{claim['id']}/submit", headers=customer_headers
                    )
                    assert repeated_submission.status_code == 409

                    late_delete = await client.delete(
                        f"/claims/{claim['id']}/images/{image_metadata['id']}",
                        headers=customer_headers,
                    )
                    assert late_delete.status_code == 409

                    other_submission = await client.post(
                        f"/claims/{claim['id']}/submit", headers=other_headers
                    )
                    assert other_submission.status_code == 404

                    submitted_claim_delete = await client.delete(
                        f"/claims/{claim['id']}", headers=customer_headers
                    )
                    assert submitted_claim_delete.status_code == 409

                    draft = await client.post(
                        "/claims",
                        headers=customer_headers,
                        json={
                            "policy_number": "POL001",
                            "description": "A second draft for deletion testing.",
                        },
                    )
                    assert draft.status_code == 201
                    draft_id = draft.json()["id"]
                    draft_image = await client.post(
                        f"/claims/{draft_id}/images",
                        headers=customer_headers,
                        files={
                            "file": (
                                "draft.jpg",
                                b"\xff\xd8\xff" + b"draft-image",
                                "image/jpeg",
                            )
                        },
                    )
                    assert draft_image.status_code == 201
                    draft_document = await client.post(
                        f"/claims/{draft_id}/documents",
                        headers=customer_headers,
                        data={"document_type": "garage_estimate"},
                        files={"file": ("draft.pdf", b"%PDF-1.4\ndraft", "application/pdf")},
                    )
                    assert draft_document.status_code == 201

                    other_draft_delete = await client.delete(
                        f"/claims/{draft_id}", headers=other_headers
                    )
                    assert other_draft_delete.status_code == 404
                    staff_draft_delete = await client.delete(
                        f"/claims/{draft_id}", headers=officer_headers
                    )
                    assert staff_draft_delete.status_code == 403

                    draft_delete = await client.delete(
                        f"/claims/{draft_id}", headers=customer_headers
                    )
                    assert draft_delete.status_code == 204
                    missing_draft = await client.get(
                        f"/claims/{draft_id}", headers=customer_headers
                    )
                    assert missing_draft.status_code == 404
                    remaining_files = [
                        path for path in Path(evidence_directory.name).rglob("*") if path.is_file()
                    ]
                    assert len(remaining_files) == 3

                    staff_create = await client.post(
                        "/claims",
                        headers=officer_headers,
                        json={
                            "policy_number": "POL001",
                            "description": "Staff should not create customer claims.",
                        },
                    )
                    assert staff_create.status_code == 403

                    unowned_policy = await client.post(
                        "/claims",
                        headers=other_headers,
                        json={
                            "policy_number": "POL001",
                            "description": "This policy belongs to someone else.",
                        },
                    )
                    assert unowned_policy.status_code == 404

                    role_override = await client.post(
                        "/claims",
                        headers=customer_headers,
                        json={
                            "policy_number": "POL001",
                            "description": "A customer cannot set the owner id.",
                            "customer_id": customer.id,
                        },
                    )
                    assert role_override.status_code == 422

                    invalid_page = await client.get("/claims?limit=0", headers=customer_headers)
                    assert invalid_page.status_code == 422

                    pol1_claims = await client.get(
                        "/claims?policy_number=pol001", headers=customer_headers
                    )
                    assert pol1_claims.status_code == 200
                    assert pol1_claims.json()["total"] == 1
                    pol2_claims = await client.get(
                        "/claims?policy_number=POL002", headers=customer_headers
                    )
                    assert pol2_claims.status_code == 200
                    assert pol2_claims.json()["total"] == 0

                    policies_summary = await client.get(
                        "/policies/mine", headers=customer_headers
                    )
                    assert policies_summary.status_code == 200
                    assert policies_summary.json()[0]["open_claim_count"] == 0
            finally:
                evidence_directory.cleanup()
        finally:
            await engine.dispose()

    try:
        asyncio.run(exercise())
    finally:
        get_settings.cache_clear()


def test_async_submit_returns_202_and_completes_in_background(monkeypatch) -> None:
    from app.workflow.dependencies import get_claim_graph

    monkeypatch.setenv("APP_JWT_SECRET", TEST_JWT_SECRET)
    get_settings.cache_clear()

    async def exercise() -> None:
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)

            sf = async_sessionmaker(engine, expire_on_commit=False)
            await seed_database(sf)
            async with sf() as session:
                customer = await session.scalar(
                    select(User).where(User.email == SEED_CUSTOMER_EMAIL)
                )
                assert customer is not None
                token = create_access_token(customer.id)

            application = create_app()
            graph = build_claim_graph(MockClaimAgents(), MemorySaver())
            evidence_dir = tempfile.TemporaryDirectory()
            try:
                async def override_db():
                    async with sf() as s:
                        yield s

                application.dependency_overrides[get_db_session] = override_db
                application.dependency_overrides[get_claim_graph] = lambda: graph
                application.dependency_overrides[get_evidence_storage] = (
                    lambda: LocalEvidenceStorage(Path(evidence_dir.name))
                )
                headers = {"Authorization": f"Bearer {token}"}
                transport = httpx.ASGITransport(app=application)
                async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                    created = await client.post(
                        "/claims",
                        headers=headers,
                        json={
                            "policy_number": "POL001",
                            "incident_at": "2026-10-12T10:30:00Z",
                            "description": "Front bumper scraped.",
                            "reported_repair_amount": 15000,
                        },
                    )
                    assert created.status_code == 201
                    cid = created.json()["id"]
                    await client.post(
                        f"/claims/{cid}/images",
                        headers=headers,
                        files={"file": ("car.jpg", b"\xff\xd8\xff" + b"img", "image/jpeg")},
                    )
                    await client.post(
                        f"/claims/{cid}/documents",
                        headers=headers,
                        data={"document_type": "garage_estimate"},
                        files={"file": ("est.pdf", b"%PDF-1.4\nest", "application/pdf")},
                    )

                    resp = await client.post(
                        f"/claims/{cid}/submit?async_mode=true",
                        headers=headers,
                    )
                    assert resp.status_code == 202
                    assert resp.json()["status"] == "processing"

                    pending = list(application.state.background_tasks)
                    if pending:
                        await asyncio.gather(*pending)

                    done_claim = await client.get(f"/claims/{cid}", headers=headers)
                    assert done_claim.status_code == 200
                    assert done_claim.json()["status"] == "approved"
                    prog = await client.get(f"/claims/{cid}/assessment/progress", headers=headers)
                    assert prog.status_code == 200
                    assert prog.json()["workflow_status"] == "completed"
            finally:
                evidence_dir.cleanup()
        finally:
            await engine.dispose()

    try:
        asyncio.run(exercise())
    finally:
        get_settings.cache_clear()

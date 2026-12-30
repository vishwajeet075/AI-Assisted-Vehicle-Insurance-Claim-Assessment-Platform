import logging
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command
from sqlalchemy import select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auth.roles import Role
from app.claims.lifecycle import claim_status_for_workflow, transition_claim_status
from app.claims.schemas import ClaimStatus
from app.db.models import Claim, WorkflowRun
from app.repositories.claims import EvidenceRepository
from app.repositories.workflow_audit import WorkflowAuditRepository
from app.repositories.workflows import WorkflowRunRepository
from app.workflow.api_schemas import AssessmentReviewRequest
from app.workflow.schemas import ClaimWorkflowInput
from app.workflow.state import ClaimState

logger = logging.getLogger(__name__)

_VALID_STATUSES = {
    "running",
    "review_required",
    "completed",
    "needs_input",
    "failed_validation",
    "failed",
    "closed",
    "fraud_confirmed",
}


class AssessmentNotFoundError(Exception):
    pass


class AssessmentNotReviewableError(Exception):
    pass


class AssessmentNotRetryableError(Exception):
    pass


class AssessmentDecisionNotAllowedError(Exception):
    pass


class AssessmentApprovalBlockedError(Exception):
    pass


class AssessmentReviewerNotAllowedError(Exception):
    pass


class WorkflowExecutionError(Exception):
    pass


class WorkflowPersistenceError(Exception):
    pass


class WorkflowExecutionService:
    def __init__(
        self,
        session: AsyncSession,
        graph: CompiledStateGraph,
    ) -> None:
        self._session = session
        self._graph = graph
        self._evidence = EvidenceRepository(session)
        self._runs = WorkflowRunRepository(session)

    async def prepare_start(self, claim: Claim) -> tuple[WorkflowRun, ClaimState]:
        run_id = str(uuid4())
        thread_id = f"claim-{claim.id}-{run_id}"
        initial_state = await self._build_initial_state(claim, run_id, thread_id)
        run = WorkflowRun(
            run_id=run_id,
            claim_id=claim.id,
            thread_id=thread_id,
            graph_version=initial_state["graph_version"],
            state_schema_version=initial_state["state_schema_version"],
            status="running",
        )
        self._session.add(run)
        try:
            await WorkflowAuditRepository(self._session).record_timeline_event(
                claim_id=claim.id,
                workflow_run_id=run_id,
                event_key=f"run:{run_id}:assessment-started",
                event_type="assessment_started",
            )
            await self._session.commit()
        except SQLAlchemyError as error:
            await self._session.rollback()
            logger.exception("Could not persist workflow run metadata for claim %s.", claim.id)
            raise WorkflowPersistenceError from error
        return run, initial_state

    async def run_prepared(
        self,
        run: WorkflowRun,
        initial_state: ClaimState,
        *,
        restore_on_error: bool = False,
    ) -> WorkflowRun:
        try:
            return await self._execute(run, initial_state)
        except (WorkflowExecutionError, WorkflowPersistenceError):
            if restore_on_error:
                await self._restore_retryable_claim(run.claim_id)
            raise

    async def start(self, claim: Claim) -> WorkflowRun:
        run, initial_state = await self.prepare_start(claim)
        return await self.run_prepared(run, initial_state)

    async def get_latest(self, claim_id: int) -> WorkflowRun:
        run = await self._runs.get_latest_for_claim(claim_id)
        if run is None:
            raise AssessmentNotFoundError
        return run

    async def review(
        self,
        claim_id: int,
        *,
        reviewer_id: int,
        reviewer_role: str = "unknown",
        request: AssessmentReviewRequest,
    ) -> WorkflowRun:
        run = await self.get_latest(claim_id)
        if run.status != "review_required":
            raise AssessmentNotReviewableError
        fraud_decisions = {"fraud_confirmed", "not_fraud"}
        if run.route == "fraud_investigation":
            if request.decision not in fraud_decisions:
                raise AssessmentDecisionNotAllowedError
            if request.approved_amount_override is not None:
                raise AssessmentDecisionNotAllowedError
            if reviewer_role not in {Role.FRAUD_INVESTIGATOR.value, Role.ADMIN.value}:
                raise AssessmentReviewerNotAllowedError
        else:
            if request.decision in fraud_decisions:
                raise AssessmentDecisionNotAllowedError
            if request.approved_amount_override is not None and request.decision != "approve":
                raise AssessmentDecisionNotAllowedError
            if reviewer_role == Role.FRAUD_INVESTIGATOR.value:
                raise AssessmentReviewerNotAllowedError
            if request.decision == "refer_fraud" and reviewer_role not in {
                Role.CLAIMS_OFFICER.value,
                Role.ADMIN.value,
            }:
                raise AssessmentReviewerNotAllowedError
            if request.decision == "refer_fraud":
                summary = run.assessment_summary or {}
                fraud = summary.get("fraud")
                if not isinstance(fraud, dict) or fraud.get("status") != "succeeded":
                    raise AssessmentDecisionNotAllowedError
            if request.decision == "approve":
                summary = run.assessment_summary or {}
                policy = summary.get("policy", {})
                estimate = summary.get("estimate", {})
                fraud_block = summary.get("fraud", {})
                if (
                    not isinstance(policy, dict)
                    or not isinstance(estimate, dict)
                    or policy.get("status") != "succeeded"
                    or policy.get("eligible") is not True
                    or estimate.get("status") != "succeeded"
                    or estimate.get("reported_amount") is None
                ):
                    raise AssessmentApprovalBlockedError
                eligibility = (
                    fraud_block.get("approval_eligibility")
                    if isinstance(fraud_block, dict)
                    else None
                )
                if (
                    isinstance(eligibility, dict)
                    and eligibility.get("status") == "blocked"
                    and run.route != "fraud_cleared_review"
                ):
                    reasons_text = "; ".join(
                        str(item) for item in (eligibility.get("blocking_reasons") or [])
                    )
                    raise AssessmentApprovalBlockedError(reasons_text)
                if (
                    request.approved_amount_override is not None
                    and request.approved_amount_override > float(estimate["reported_amount"])
                ):
                    raise AssessmentDecisionNotAllowedError

        config = {"configurable": {"thread_id": run.thread_id}}
        images = await self._evidence.list_images(claim_id)
        documents = await self._evidence.list_documents(claim_id)
        await self._session.commit()
        try:
            result = await self._graph.ainvoke(
                Command(
                    resume={
                        "decision": request.decision,
                        "reason": request.reason,
                        "reviewer_id": str(reviewer_id),
                        "reviewer_role": reviewer_role,
                        "recommended_route": run.route or "manual_review",
                        "evidence_snapshot": {
                            "image_ids": [image.id for image in images],
                            "document_ids": [document.id for document in documents],
                        },
                        "approved_amount_override": request.approved_amount_override,
                    }
                ),
                config=config,
            )
        except Exception as error:
            await self._mark_failed(run.run_id)
            logger.exception("Could not resume workflow run %s.", run.run_id)
            raise WorkflowExecutionError from error

        return await self._update_from_state(run, result)

    @staticmethod
    def _is_retryable_run(run: WorkflowRun) -> bool:
        if run.status in {"failed", "failed_validation"} and run.route is None:
            return True
        if run.status != "review_required" or not isinstance(run.assessment_summary, dict):
            return False
        summary = run.assessment_summary
        for key in ("policy", "damage", "estimate", "fraud", "investigation"):
            block = summary.get(key)
            if isinstance(block, dict) and block.get("status") in {"failed", "degraded"}:
                return True
        return False

    async def prepare_retry_failed(self, claim_id: int) -> tuple[WorkflowRun, ClaimState]:
        run = await self.get_latest(claim_id)
        if not self._is_retryable_run(run):
            raise AssessmentNotRetryableError

        result = await self._session.execute(
            update(Claim)
            .where(
                Claim.id == claim_id,
                Claim.status == ClaimStatus.UNDER_REVIEW.value,
            )
            .values(status=ClaimStatus.PROCESSING.value)
        )
        if result.rowcount != 1:
            await self._session.rollback()
            raise AssessmentNotRetryableError
        claim = await self._session.get(Claim, claim_id)
        if claim is None:
            await self._session.rollback()
            raise AssessmentNotFoundError
        try:
            await self._session.commit()
            claim = await self._session.scalar(
                select(Claim)
                .options(selectinload(Claim.policy))
                .where(Claim.id == claim_id)
            )
            if claim is None:
                raise AssessmentNotFoundError
        except SQLAlchemyError as error:
            await self._session.rollback()
            logger.exception("Could not begin assessment recovery for claim %s.", claim_id)
            raise WorkflowPersistenceError from error

        try:
            return await self.prepare_start(claim)
        except (WorkflowExecutionError, WorkflowPersistenceError):
            await self._restore_retryable_claim(claim_id)
            raise

    async def retry_failed(self, claim_id: int) -> WorkflowRun:
        run, initial_state = await self.prepare_retry_failed(claim_id)
        return await self.run_prepared(run, initial_state, restore_on_error=True)

    async def _restore_retryable_claim(self, claim_id: int) -> None:
        try:
            await self._session.execute(
                update(Claim)
                .where(
                    Claim.id == claim_id,
                    Claim.status == ClaimStatus.PROCESSING.value,
                )
                .values(status=ClaimStatus.UNDER_REVIEW.value)
            )
            await self._session.commit()
        except SQLAlchemyError as error:
            await self._session.rollback()
            logger.exception(
                "Could not restore claim %s after assessment recovery failed.",
                claim_id,
            )
            raise WorkflowPersistenceError from error

    async def _build_initial_state(
        self,
        claim: Claim,
        run_id: str,
        thread_id: str,
    ) -> ClaimState:
        images = await self._evidence.list_images(claim.id)
        documents = await self._evidence.list_documents(claim.id)
        evidence_refs = [{"evidence_id": image.id, "kind": "image"} for image in images]
        evidence_refs.extend(
            {
                "evidence_id": document.id,
                "kind": (
                    "garage_estimate" if document.document_type == "garage_estimate" else "other"
                ),
            }
            for document in documents
        )
        return ClaimWorkflowInput(
            claim_id=claim.id,
            customer_id=claim.customer_id,
            policy_number=claim.policy.policy_number,
            vehicle_make=claim.policy.vehicle_make,
            vehicle_model=claim.policy.vehicle_model,
            vehicle_year=claim.policy.vehicle_year,
            vehicle_registration=claim.policy.vehicle_registration,
            incident_at=claim.incident_at,
            description=claim.description,
            evidence_refs=evidence_refs,
            reported_repair_amount=(
                float(claim.reported_repair_amount)
                if claim.reported_repair_amount is not None
                else None
            ),
        ).to_state(run_id, thread_id)

    async def _execute(self, run: WorkflowRun, initial_state: ClaimState) -> WorkflowRun:
        try:
            state = await self._graph.ainvoke(
                initial_state,
                config={"configurable": {"thread_id": run.thread_id}},
            )
        except Exception as error:
            await self._mark_failed(run.run_id)
            logger.exception("Workflow run %s failed during graph execution.", run.run_id)
            raise WorkflowExecutionError from error
        return await self._update_from_state(run, state)

    async def _update_from_state(
        self,
        run: WorkflowRun,
        state: dict[str, object],
    ) -> WorkflowRun:
        status = state.get("workflow_status")
        if status is None or status not in _VALID_STATUSES:
            await self._mark_failed(run.run_id)
            raise WorkflowExecutionError("Graph returned an invalid workflow status.")

        previous_status = run.status
        previous_route = run.route
        route = state.get("route")
        fraud_result = state.get("fraud_result")
        settlement_result = state.get("settlement_result")
        errors = state["errors"]
        claim = await self._session.get(Claim, run.claim_id)
        if claim is None:
            raise WorkflowPersistenceError("The claim for this workflow run no longer exists.")
        target_claim_status = claim_status_for_workflow(
            status,
            settlement_succeeded=(
                bool(settlement_result) and settlement_result.get("status") == "succeeded"
            ),
        )
        claim.status = transition_claim_status(
            claim.status,
            target_claim_status,
        ).value
        run.status = status
        run.route = route
        run.fraud_score = fraud_result.get("score") if fraud_result else None
        payout = settlement_result.get("recommended_payout") if settlement_result else None
        run.recommended_payout = Decimal(str(payout)) if payout is not None else None
        run.route_reasons = state.get("route_reasons")
        run.assessment_summary = _build_assessment_summary(state)
        run.error_code = errors[0]["code"] if errors else None
        damage_result = state.get("damage_result")
        if isinstance(damage_result, dict):
            if damage_result.get("status") == "succeeded":
                target_image_quality = (
                    "low_quality"
                    if damage_result.get("image_quality")
                    in {"low_light_or_blurry", "occluded"}
                    else "clear"
                )
            elif damage_result.get("status") == "failed":
                target_image_quality = "failed"
            else:
                target_image_quality = None
            if target_image_quality is not None:
                for image in await self._evidence.list_images(run.claim_id):
                    image.quality_status = target_image_quality
        audit = WorkflowAuditRepository(self._session)
        timeline_events: list[tuple[str, str]] = []
        if previous_status == "running" and status != "running":
            timeline_events.append(("assessment_completed", "assessment-completed"))
        if status == "review_required" and route == "manual_review" and previous_route is None:
            timeline_events.append(("claims_review_started", "claims-review-initial"))
        if route == "fraud_investigation" and previous_route != route:
            timeline_events.append(("additional_review_started", "additional-review"))
        if route == "fraud_cleared_review" and previous_route != route:
            timeline_events.append(("returned_to_claims_team", "claims-review-return"))
        if status == "needs_input" and previous_status != status:
            timeline_events.append(("evidence_requested", "evidence-requested"))
        if status == "completed" and previous_status != status:
            timeline_events.append(("claim_approved", "claim-approved"))
            if payout is not None:
                timeline_events.append(("payout_recommendation_ready", "payout-recommendation"))
        if status == "closed" and previous_status != status:
            timeline_events.append(("claim_declined", "claim-declined"))
        if status == "fraud_confirmed" and previous_status != status:
            timeline_events.append(("claim_closed_after_review", "claim-closed-review"))
        if status in {"failed", "failed_validation"} and previous_status != status:
            timeline_events.append(("assessment_attention_required", "assessment-attention"))
        for event_type, event_key in timeline_events:
            await audit.record_timeline_event(
                claim_id=run.claim_id,
                workflow_run_id=run.run_id,
                event_key=f"run:{run.run_id}:{event_key}",
                event_type=event_type,
            )
        await audit.persist_run_results(
            run.run_id,
            estimate_extraction=state.get("estimate_extraction"),
            estimate_validation=state.get("estimate_validation"),
            fraud_analysis=state.get("fraud_analysis"),
            fraud_result=state.get("fraud_result"),
            settlement_result=state.get("settlement_result"),
            policy_result=state.get("policy_result"),
            errors=errors,
        )
        review_decisions = state.get("review_decisions") or []
        if not review_decisions and state.get("review_decision") is not None:
            review_decisions = [state["review_decision"]]
        for sequence, review_decision in enumerate(review_decisions, start=1):
            await audit.record_review(
                workflow_run_id=run.run_id,
                reviewer_id=int(review_decision["reviewer_id"]),
                reviewer_role=review_decision.get("reviewer_role", "unknown"),
                review_sequence=sequence,
                recommended_route=review_decision.get(
                    "recommended_route",
                    run.route or "manual_review",
                ),
                decision=review_decision["decision"],
                comment=review_decision["reason"],
                evidence_snapshot=review_decision.get("evidence_snapshot"),
                created_at=datetime.now(UTC),
            )
        try:
            await self._session.commit()
            await self._session.refresh(run)
            await self._session.refresh(claim)
        except SQLAlchemyError as error:
            await self._session.rollback()
            logger.exception("Could not save workflow run state for %s.", run.run_id)
            raise WorkflowPersistenceError from error
        return run

    async def _mark_failed(self, run_id: str) -> None:
        await self._session.rollback()
        run = await self._runs.get_by_run_id(run_id)
        if run is None:
            raise WorkflowPersistenceError("Workflow run metadata disappeared.")
        run.status = "failed"
        run.error_code = "workflow_execution_failed"
        claim = await self._session.get(Claim, run.claim_id)
        if claim is not None:
            claim.status = transition_claim_status(
                claim.status,
                ClaimStatus.UNDER_REVIEW,
            ).value
        try:
            await self._session.commit()
        except SQLAlchemyError as error:
            await self._session.rollback()
            raise WorkflowPersistenceError from error


def _build_assessment_summary(state: dict[str, object]) -> dict[str, object]:
    def result_for(key: str, fields: tuple[str, ...]) -> dict[str, object]:
        value = state.get(key)
        if not isinstance(value, dict):
            return {"status": "not_run"}
        result: dict[str, object] = {
            "status": value.get("status", "unknown"),
        }
        for field in fields:
            if field in value:
                result[field] = value[field]
        return result

    fraud_result = state.get("fraud_result")
    fraud_analysis = state.get("fraud_analysis")
    fraud_score = fraud_result.get("score") if isinstance(fraud_result, dict) else None
    anomaly_indicators = (
        fraud_analysis.get("anomaly_indicators", []) if isinstance(fraud_analysis, dict) else []
    )
    fraud_referral_recommended = bool(anomaly_indicators) or (
        isinstance(fraud_score, int) and fraud_score > 70
    )
    route = state.get("route")
    ai_recommendation = (
        "consider_fraud_referral"
        if fraud_referral_recommended
        else "claims_officer_review"
        if route != "auto_approve"
        else "auto_approval"
    )
    return {
        "ai_recommendation": ai_recommendation,
        "current_route": route,
        "claim_intake": result_for(
            "intake_result",
            ("accident_type", "normalized_description"),
        ),
        "policy": result_for(
            "policy_result",
            (
                "eligible",
                "verification_status",
                "coverage_type",
                "coverage_limit",
                "deductible",
                "zero_depreciation",
                "behavior_flags",
                "insured_declared_value",
                "add_ons",
                "insurer_clearance_flags",
                "insurer_reference_id",
                "coverage_summary",
                "summary_status",
                "summary_warning",
                "summary_error",
            ),
        ),
        "damage": result_for(
            "damage_result",
            (
                "damaged_parts",
                "severity",
                "confidence",
                "impact_zones",
                "observed_vehicle_class",
                "image_quality",
                "observed_registration",
                "photo_authenticity",
                "authenticity_cues",
            ),
        ),
        "claim_history": result_for(
            "claim_history",
            (
                "prior_claim_count",
                "prior_fraud_confirmed_count",
                "same_policy_prior_claim_count",
                "other_vehicles_prior_claim_count",
                "same_policy_open_claims",
                "same_incident_date_claims",
                "reused_evidence_matches",
                "perceptually_similar_evidence",
                "cross_account_vehicle_claims",
                "prior_claimed_parts",
                "evidence_forensics",
            ),
        ),
        "estimate": {
            **result_for(
                "estimate_validation",
                (
                    "comparison_status",
                    "reported_amount",
                    "variance_score",
                    "midpoint_deviation_pct",
                    "comparison_note",
                    "market_range_position",
                    "evidence_coverage",
                    "unbenchmarked_categories",
                    "unmatched_parts",
                    "unmatched_estimate_lines",
                    "estimate_parts_not_image_confirmed",
                    "image_parts_not_on_estimate",
                    "image_comparison_status",
                    "uncovered_market_scopes",
                    "line_comparisons",
                    "tax_validation",
                    "constructive_total_loss_risk",
                    "policy_exclusion_warnings",
                    "cited_policy_clauses",
                    "garage_verification",
                    "evidence_reconciliation",
                    "document_vehicle_conflict",
                    "vehicle_class_conflict",
                    "vehicle_registration_conflict",
                    "timeline_conflicts",
                    "partial_reference_overrun",
                    "summary",
                ),
            ),
            **(
                {
                    "estimate_date": state["estimate_extraction"].get("estimate_date"),
                    "document_incident_date": state["estimate_extraction"].get(
                        "document_incident_date"
                    ),
                }
                if isinstance(state.get("estimate_extraction"), dict)
                else {}
            ),
        },
        "fraud": {
            **result_for(
                "fraud_result",
                (
                    "score",
                    "base_score",
                    "risk_floor",
                    "category",
                    "components",
                    "evidence_risk_signals",
                    "risk_floor_triggers",
                    "approval_eligibility",
                ),
            ),
            "anomaly_indicators": anomaly_indicators,
            "analysis_summary": (
                fraud_analysis.get("summary") if isinstance(fraud_analysis, dict) else None
            ),
            "score_note": (
                "Risk indicator summarizing historical claim frequency and cross-evidence signals. "
                "Policy flags and image confidence route for review without adding fraud points."
            ),
        },
        "investigation": result_for(
            "investigation_result",
            (
                "triggered_by",
                "executive_brief",
                "key_findings",
                "recommended_actions",
                "tool_trace",
            ),
        ),
        "settlement": result_for(
            "settlement_result",
            (
                "parts_depreciation",
                "excluded_consumables",
                "zero_depreciation_applied",
                "approved_amount_override",
                "settlement_notes",
            ),
        ),
        "warnings": [
            {"node": item.get("node"), "code": item.get("code"), "message": item.get("message")}
            for item in state.get("warnings", [])
        ],
        "errors": [
            {"node": item.get("node"), "code": item.get("code"), "message": item.get("message")}
            for item in state.get("errors", [])
        ],
    }

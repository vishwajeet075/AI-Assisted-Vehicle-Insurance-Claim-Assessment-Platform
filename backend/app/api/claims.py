import asyncio
import logging
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user, require_roles
from app.auth.roles import Role
from app.claims.schemas import (
    ClaimCreate,
    ClaimPage,
    ClaimPolicySummary,
    ClaimResponse,
    ClaimStatus,
)
from app.claims.service import (
    ClaimAlreadySubmittedError,
    ClaimDeletionError,
    ClaimNotEditableError,
    ClaimNotFoundError,
    ClaimPersistenceError,
    ClaimResubmissionNotAllowedError,
    ClaimService,
    MissingRequiredEvidenceError,
    PolicyNotAvailableError,
)
from app.core.config import get_settings
from app.db.models import Claim, User
from app.db.session import get_db_session, get_session_factory
from app.evidence.dependencies import get_evidence_storage
from app.evidence.storage import LocalEvidenceStorage
from app.repositories.workflow_audit import WorkflowAuditRepository
from app.repositories.workflows import WorkflowRunRepository
from app.workflow.api_schemas import (
    AssessmentProgressNode,
    AssessmentProgressResponse,
    AssessmentResponse,
    AssessmentReviewRequest,
    CaseCopilotRequest,
    CaseCopilotResponse,
    ClaimTimelineEventResponse,
    EstimateExtractionResponse,
    EstimateLineItemResponse,
    MarketEstimateResponse,
    MarketEstimateSourceResponse,
    ReviewHistoryItem,
    ReviewQueueItem,
    ReviewQueueResponse,
    SettlementSummaryResponse,
)
from app.workflow.copilot import (
    OpenAICompatibleCaseCopilot,
    reconstruct_claim_state_from_run,
)
from app.workflow.dependencies import get_claim_graph
from app.workflow.repair_costs import RepairCostCatalogLoader
from app.workflow.service import (
    AssessmentApprovalBlockedError,
    AssessmentDecisionNotAllowedError,
    AssessmentNotFoundError,
    AssessmentNotRetryableError,
    AssessmentNotReviewableError,
    AssessmentReviewerNotAllowedError,
    WorkflowExecutionError,
    WorkflowExecutionService,
    WorkflowPersistenceError,
)
from app.workflow.settlement_pdf import build_settlement_advice_pdf

router = APIRouter(prefix="/claims", tags=["claims"])
_bg_logger = logging.getLogger(__name__)


async def _run_background_assessment(
    *,
    app,
    graph,
    run_id: str,
    claim_id: int,
    initial_state: dict[str, object],
    restore_on_error: bool = False,
) -> None:
    db_override = app.dependency_overrides.get(get_db_session)
    if db_override is not None:
        agen = db_override()
        session = await anext(agen)
        try:
            service = WorkflowExecutionService(session, graph)
            run = await WorkflowRunRepository(session).get_by_run_id(run_id)
            if run is not None:
                await service.run_prepared(
                    run, initial_state, restore_on_error=restore_on_error
                )
        except Exception:
            _bg_logger.exception(
                "Background assessment failed for run %s (claim %s).",
                run_id,
                claim_id,
            )
        finally:
            await agen.aclose()
        return

    session_factory = get_session_factory()
    async with session_factory() as session:
        try:
            service = WorkflowExecutionService(session, graph)
            run = await WorkflowRunRepository(session).get_by_run_id(run_id)
            if run is not None:
                await service.run_prepared(
                    run, initial_state, restore_on_error=restore_on_error
                )
        except Exception:
            _bg_logger.exception(
                "Background assessment failed for run %s (claim %s).",
                run_id,
                claim_id,
            )


def _schedule_background_assessment(
    request: Request,
    *,
    graph,
    run_id: str,
    claim_id: int,
    initial_state: dict[str, object],
    restore_on_error: bool = False,
) -> None:
    tasks = getattr(request.app.state, "background_tasks", None)
    if tasks is None:
        tasks = set()
        request.app.state.background_tasks = tasks
    task = asyncio.create_task(
        _run_background_assessment(
            app=request.app,
            graph=graph,
            run_id=run_id,
            claim_id=claim_id,
            initial_state=initial_state,
            restore_on_error=restore_on_error,
        )
    )
    tasks.add(task)
    task.add_done_callback(tasks.discard)


@router.post(
    "",
    response_model=ClaimResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_claim(
    request: ClaimCreate,
    user: User = Depends(require_roles(Role.CUSTOMER)),
    session: AsyncSession = Depends(get_db_session),
) -> ClaimResponse:
    try:
        claim = await ClaimService(session).create_claim(
            customer_id=user.id,
            policy_number=request.policy_number,
            incident_at=request.incident_at,
            description=request.description,
            reported_repair_amount=request.reported_repair_amount,
        )
    except PolicyNotAvailableError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Policy not found or not assigned to the current customer.",
        ) from error
    return _claim_response(claim)


@router.get("", response_model=ClaimPage)
async def list_claims(
    status_filter: ClaimStatus | None = Query(default=None, alias="status"),
    policy_number: str | None = Query(default=None, min_length=1, max_length=32),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(require_roles(Role.CUSTOMER)),
    session: AsyncSession = Depends(get_db_session),
) -> ClaimPage:
    claims, total = await ClaimService(session).list_claims(
        user=user,
        status=status_filter,
        policy_number=policy_number,
        limit=limit,
        offset=offset,
    )
    return ClaimPage(
        items=[_claim_response(claim) for claim in claims],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/review-queue", response_model=ReviewQueueResponse)
async def list_review_queue(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    bucket: Literal["all", "actionable", "handled", "auto_approved"] = Query(default="all"),
    user: User = Depends(
        require_roles(
            Role.CLAIMS_OFFICER,
            Role.FRAUD_INVESTIGATOR,
            Role.ADMIN,
        )
    ),
    session: AsyncSession = Depends(get_db_session),
) -> ReviewQueueResponse:
    rows, total, actionable_total, handled_total, all_total, auto_approved_total = (
        await WorkflowRunRepository(session).list_review_queue(
            role=user.role,
            reviewer_id=user.id,
            bucket=bucket,
            limit=limit,
            offset=offset,
        )
    )
    return ReviewQueueResponse(
        items=[
            ReviewQueueItem(
                claim_id=claim.id,
                claim_number=claim.claim_number,
                policy_number=claim.policy.policy_number,
                claim_status=claim.status,
                workflow_status=run.status if run else None,
                route=run.route if run else None,
                fraud_score=run.fraud_score if run else None,
                recommended_payout=(
                    float(run.recommended_payout)
                    if run and run.recommended_payout is not None
                    else None
                ),
                route_reasons=run.route_reasons or [] if run else [],
                is_actionable=is_actionable,
                last_decision=last_decision,
                last_reviewed_at=last_reviewed_at,
                created_at=claim.created_at,
                updated_at=claim.updated_at,
            )
            for claim, run, is_actionable, last_decision, last_reviewed_at in rows
        ],
        total=total,
        actionable_total=actionable_total,
        handled_total=handled_total,
        all_total=all_total,
        auto_approved_total=auto_approved_total,
        limit=limit,
        offset=offset,
    )


@router.get("/{claim_id}", response_model=ClaimResponse)
async def get_claim(
    claim_id: int,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> ClaimResponse:
    try:
        claim = await ClaimService(session).get_claim(claim_id, user)
    except ClaimNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Claim not found.",
        ) from error
    return _claim_response(claim)


@router.delete(
    "/{claim_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
async def delete_claim(
    claim_id: int,
    user: User = Depends(require_roles(Role.CUSTOMER)),
    session: AsyncSession = Depends(get_db_session),
    storage: LocalEvidenceStorage = Depends(get_evidence_storage),
) -> Response:
    try:
        await ClaimService(session).delete_claim(claim_id, user.id, storage)
    except ClaimNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Claim not found.",
        ) from error
    except ClaimNotEditableError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only draft claims can be deleted.",
        ) from error
    except ClaimDeletionError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Claim deletion could not be completed. Try again.",
        ) from error
    except ClaimPersistenceError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Claim deletion could not be completed. Try again.",
        ) from error
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{claim_id}/submit", response_model=ClaimResponse)
async def submit_claim(
    claim_id: int,
    request: Request,
    response: Response,
    async_mode: bool = Query(default=False),
    user: User = Depends(require_roles(Role.CUSTOMER)),
    session: AsyncSession = Depends(get_db_session),
    graph=Depends(get_claim_graph),
) -> ClaimResponse:
    try:
        claim = await ClaimService(session).submit_claim(claim_id, user.id)
    except ClaimNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Claim not found.",
        ) from error
    except ClaimAlreadySubmittedError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only draft claims can be submitted.",
        ) from error
    except MissingRequiredEvidenceError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Upload at least one vehicle image and one garage estimate before submitting.",
        ) from error
    service = WorkflowExecutionService(session, graph)
    if async_mode:
        try:
            run, initial_state = await service.prepare_start(claim)
        except WorkflowPersistenceError as error:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="The claim was submitted, but assessment status could not be saved.",
            ) from error
        _schedule_background_assessment(
            request,
            graph=graph,
            run_id=run.run_id,
            claim_id=claim.id,
            initial_state=initial_state,
        )
        response.status_code = status.HTTP_202_ACCEPTED
        return _claim_response(claim)
    try:
        await service.start(claim)
    except WorkflowExecutionError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "The claim was submitted, but its assessment failed. "
                "Check the assessment status for details."
            ),
        ) from error
    except WorkflowPersistenceError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The claim was submitted, but assessment status could not be saved.",
        ) from error
    return _claim_response(claim)


@router.post("/{claim_id}/resubmit", response_model=ClaimResponse)
async def resubmit_claim(
    claim_id: int,
    request: Request,
    response: Response,
    async_mode: bool = Query(default=False),
    user: User = Depends(require_roles(Role.CUSTOMER)),
    session: AsyncSession = Depends(get_db_session),
    graph=Depends(get_claim_graph),
) -> ClaimResponse:
    try:
        claim = await ClaimService(session).resubmit_claim(claim_id, user.id)
    except ClaimNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Claim not found.",
        ) from error
    except ClaimResubmissionNotAllowedError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Add new evidence to an open evidence request before resubmitting.",
        ) from error
    except ClaimPersistenceError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The claim could not be prepared for reassessment.",
        ) from error
    service = WorkflowExecutionService(session, graph)
    if async_mode:
        try:
            run, initial_state = await service.prepare_start(claim)
        except WorkflowPersistenceError as error:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="The reassessment result could not be saved.",
            ) from error
        _schedule_background_assessment(
            request,
            graph=graph,
            run_id=run.run_id,
            claim_id=claim.id,
            initial_state=initial_state,
        )
        response.status_code = status.HTTP_202_ACCEPTED
        return _claim_response(claim)
    try:
        await service.start(claim)
    except WorkflowExecutionError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "The additional evidence was accepted, but reassessment failed. "
                "Check the assessment status for details."
            ),
        ) from error
    except WorkflowPersistenceError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The reassessment result could not be saved.",
        ) from error
    return _claim_response(claim)


@router.get("/{claim_id}/assessment/progress", response_model=AssessmentProgressResponse)
async def get_claim_assessment_progress(
    claim_id: int,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> AssessmentProgressResponse:
    try:
        await ClaimService(session).get_claim(claim_id, user)
    except ClaimNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Claim not found.",
        ) from error
    run = await WorkflowRunRepository(session).get_latest_for_claim(claim_id)
    if run is None:
        return AssessmentProgressResponse(claim_id=claim_id)
    logs = await WorkflowAuditRepository(session).list_agent_executions(run.run_id)
    return AssessmentProgressResponse(
        claim_id=claim_id,
        run_id=run.run_id,
        workflow_status=run.status,
        nodes=[
            AssessmentProgressNode(
                node_name=log.node_name,
                status=log.status,
                latency_ms=log.latency_ms,
                completed_at=log.completed_at,
            )
            for log in logs
        ],
    )


@router.get("/{claim_id}/assessment", response_model=AssessmentResponse)
async def get_claim_assessment(
    claim_id: int,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> AssessmentResponse:
    try:
        claim = await ClaimService(session).get_claim(claim_id, user)
    except ClaimNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Claim not found.",
        ) from error
    run = await WorkflowRunRepository(session).get_latest_for_claim(claim_id)
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No assessment run exists for this claim.",
        )
    audit = WorkflowAuditRepository(session)
    extraction_result = await audit.get_estimate_extraction(run.run_id)
    market_result = await audit.get_estimate_validation(run.run_id)
    settlement_result = await audit.get_settlement_result(run.run_id)
    review_history = await audit.list_reviews_for_claim(claim_id)
    timeline_events = await audit.list_timeline_events(claim_id)
    claims = ClaimService(session)
    try:
        evidence_request_open = await claims.can_upload_requested_evidence(
            claim_id,
            claim.customer_id,
        )
        can_resubmit = await claims.can_resubmit_claim(claim_id, claim.customer_id)
    except ClaimPersistenceError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Evidence-request status could not be loaded.",
        ) from error
    return _assessment_response(
        run,
        extraction_result,
        market_result,
        settlement_result,
        timeline_events,
        review_history,
        include_staff_summary=user.role != Role.CUSTOMER.value,
        evidence_request_open=evidence_request_open,
        can_resubmit=can_resubmit,
    )


@router.get("/{claim_id}/settlement/advice.pdf")
async def download_settlement_advice_pdf(
    claim_id: int,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    try:
        claim = await ClaimService(session).get_claim(claim_id, user)
    except ClaimNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Claim not found.",
        ) from error
    run = await WorkflowRunRepository(session).get_latest_for_claim(claim_id)
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No assessment run exists for this claim.",
        )
    settlement = await WorkflowAuditRepository(session).get_settlement_result(run.run_id)
    if settlement is None or settlement.status != "succeeded":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Settlement calculation is not available for this claim yet.",
        )
    summary = run.assessment_summary if isinstance(run.assessment_summary, dict) else {}
    settle_meta = summary.get("settlement") if isinstance(summary.get("settlement"), dict) else {}
    est_meta = summary.get("estimate") if isinstance(summary.get("estimate"), dict) else {}
    pol_meta = summary.get("policy") if isinstance(summary.get("policy"), dict) else {}
    cited_labels = [
        f"{c.get('clause_id')}: {c.get('title')}"
        for c in (est_meta.get("cited_policy_clauses") or [])
        if isinstance(c, dict) and c.get("clause_id")
    ]
    policy = claim.policy
    vehicle_label = f"{policy.vehicle_year} {policy.vehicle_make} {policy.vehicle_model}"
    pdf_bytes = build_settlement_advice_pdf(
        claim_number=claim.claim_number,
        policy_number=policy.policy_number,
        insurer_name=policy.insurer_name,
        vehicle_label=vehicle_label,
        vehicle_registration=policy.vehicle_registration,
        coverage_type=policy.coverage_type,
        zero_depreciation=bool(
            settle_meta.get("zero_depreciation_applied", policy.zero_dep)
        ),
        reported_amount=(
            float(settlement.reported_amount) if settlement.reported_amount is not None else None
        ),
        approved_amount=(
            float(settlement.approved_amount) if settlement.approved_amount is not None else None
        ),
        parts_depreciation=(
            float(settle_meta["parts_depreciation"])
            if isinstance(settle_meta.get("parts_depreciation"), (int, float))
            else None
        ),
        excluded_consumables=(
            float(settle_meta["excluded_consumables"])
            if isinstance(settle_meta.get("excluded_consumables"), (int, float))
            else None
        ),
        coverage_limit=(
            float(settlement.coverage_limit) if settlement.coverage_limit is not None else None
        ),
        deductible=float(settlement.deductible) if settlement.deductible is not None else None,
        recommended_payout=(
            float(settlement.recommended_payout)
            if settlement.recommended_payout is not None
            else None
        ),
        rule_version=settlement.rule_version,
        settlement_notes=(
            str(settle_meta["settlement_notes"])
            if settle_meta.get("settlement_notes")
            else None
        ),
        cited_clause_labels=cited_labels or (
            [f"Deductible: INR {float(policy.deductible):,.2f}"]
            if pol_meta
            else None
        ),
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": (
                f'attachment; filename="{claim.claim_number}-settlement-advice.pdf"'
            )
        },
    )


@router.post("/{claim_id}/copilot", response_model=CaseCopilotResponse)
async def ask_case_copilot(
    claim_id: int,
    payload: CaseCopilotRequest,
    request: Request,
    user: User = Depends(
        require_roles(Role.CLAIMS_OFFICER, Role.FRAUD_INVESTIGATOR, Role.ADMIN)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> CaseCopilotResponse:
    try:
        claim = await ClaimService(session).get_claim(claim_id, user)
    except ClaimNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Claim not found.",
        ) from error
    run = await WorkflowRunRepository(session).get_latest_for_claim(claim_id)
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No assessment run exists for this claim.",
        )

    state = None
    graph = getattr(request.app.state, "claim_graph", None)
    if graph is not None and hasattr(graph, "aget_state"):
        try:
            snapshot = await graph.aget_state({"configurable": {"thread_id": run.thread_id}})
            if snapshot is not None and isinstance(getattr(snapshot, "values", None), dict):
                if snapshot.values.get("claim_id") == claim_id:
                    state = snapshot.values
        except Exception:
            state = None
    if state is None:
        audit = WorkflowAuditRepository(session)
        extraction_rec = await audit.get_estimate_extraction(run.run_id)
        market_rec = await audit.get_estimate_validation(run.run_id)
        state = reconstruct_claim_state_from_run(
            claim,
            run,
            extraction_record=extraction_rec,
            market_record=market_rec,
        )

    custom_copilot = getattr(request.app.state, "case_copilot", None)
    owns_copilot = custom_copilot is None
    if custom_copilot is None:
        settings = get_settings()
        loader = None
        if settings.database_url is not None:
            loader = RepairCostCatalogLoader(get_session_factory()).load
        custom_copilot = OpenAICompatibleCaseCopilot(
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url,
            model=settings.investigator_model,
            repair_cost_loader=loader,
            trace_enabled=settings.agent_trace_enabled,
        )
    try:
        result = await custom_copilot.answer_question(
            state=state,
            question=payload.question,
            history=[item.model_dump() for item in payload.history],
        )
    finally:
        if owns_copilot:
            await custom_copilot.aclose()

    return CaseCopilotResponse(
        claim_id=claim_id,
        mode=result["mode"],
        answer=result["answer"],
        cited_clauses=result.get("cited_clauses", []),
        suggested_override_amount=result.get("suggested_override_amount"),
        tool_trace=result.get("tool_trace", []),
    )


@router.post("/{claim_id}/assessment/retry", response_model=AssessmentResponse)
async def retry_claim_assessment(
    claim_id: int,
    request: Request,
    response: Response,
    async_mode: bool = Query(default=False),
    user: User = Depends(require_roles(Role.CLAIMS_OFFICER, Role.ADMIN)),
    session: AsyncSession = Depends(get_db_session),
    graph=Depends(get_claim_graph),
) -> AssessmentResponse:
    try:
        await ClaimService(session).get_claim(claim_id, user)
        service = WorkflowExecutionService(session, graph)
        if async_mode:
            run, initial_state = await service.prepare_retry_failed(claim_id)
            _schedule_background_assessment(
                request,
                graph=graph,
                run_id=run.run_id,
                claim_id=claim_id,
                initial_state=initial_state,
                restore_on_error=True,
            )
            response.status_code = status.HTTP_202_ACCEPTED
        else:
            run = await service.retry_failed(claim_id)
    except ClaimNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Claim not found.",
        ) from error
    except AssessmentNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No assessment run exists for this claim.",
        ) from error
    except AssessmentNotRetryableError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This assessment cannot be retried in its current state.",
        ) from error
    except WorkflowExecutionError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The assessment retry failed. The claim remains available for staff review.",
        ) from error
    except WorkflowPersistenceError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The assessment recovery state could not be saved.",
        ) from error

    audit = WorkflowAuditRepository(session)
    extraction_result = await audit.get_estimate_extraction(run.run_id)
    market_result = await audit.get_estimate_validation(run.run_id)
    settlement_result = await audit.get_settlement_result(run.run_id)
    review_history = await audit.list_reviews_for_claim(claim_id)
    timeline_events = await audit.list_timeline_events(claim_id)
    return _assessment_response(
        run,
        extraction_result,
        market_result,
        settlement_result,
        timeline_events,
        review_history,
        include_staff_summary=True,
    )


@router.post("/{claim_id}/assessment/review", response_model=AssessmentResponse)
async def review_claim_assessment(
    claim_id: int,
    request: AssessmentReviewRequest,
    user: User = Depends(require_roles(Role.CLAIMS_OFFICER, Role.FRAUD_INVESTIGATOR, Role.ADMIN)),
    session: AsyncSession = Depends(get_db_session),
    graph=Depends(get_claim_graph),
) -> AssessmentResponse:
    try:
        claim = await ClaimService(session).get_claim(claim_id, user)
        run = await WorkflowExecutionService(session, graph).review(
            claim_id,
            reviewer_id=user.id,
            reviewer_role=user.role,
            request=request,
        )
    except ClaimNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Claim not found.",
        ) from error
    except AssessmentNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No assessment run exists for this claim.",
        ) from error
    except AssessmentNotReviewableError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This assessment is not waiting for a review decision.",
        ) from error
    except AssessmentDecisionNotAllowedError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This decision is not valid for the assessment's current route.",
        ) from error
    except AssessmentApprovalBlockedError as error:
        reason_detail = str(error).strip()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Approval is blocked: {reason_detail}"
                if reason_detail
                else (
                    "Approval is blocked because policy eligibility or required estimate "
                    "inputs are not confirmed."
                )
            ),
        ) from error
    except AssessmentReviewerNotAllowedError as error:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This role cannot take the requested review action.",
        ) from error
    except WorkflowExecutionError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The review decision could not be applied to the assessment.",
        ) from error
    except WorkflowPersistenceError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The assessment result could not be saved.",
        ) from error
    audit = WorkflowAuditRepository(session)
    extraction_result = await audit.get_estimate_extraction(run.run_id)
    market_result = await audit.get_estimate_validation(run.run_id)
    settlement_result = await audit.get_settlement_result(run.run_id)
    review_history = await audit.list_reviews_for_claim(claim_id)
    timeline_events = await audit.list_timeline_events(claim_id)
    claims = ClaimService(session)
    try:
        evidence_request_open = await claims.can_upload_requested_evidence(
            claim_id,
            claim.customer_id,
        )
        can_resubmit = await claims.can_resubmit_claim(claim_id, claim.customer_id)
    except ClaimPersistenceError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Evidence-request status could not be loaded.",
        ) from error
    return _assessment_response(
        run,
        extraction_result,
        market_result,
        settlement_result,
        timeline_events,
        review_history,
        include_staff_summary=True,
        evidence_request_open=evidence_request_open,
        can_resubmit=can_resubmit,
    )


def _claim_response(claim: Claim) -> ClaimResponse:
    return ClaimResponse(
        id=claim.id,
        claim_number=claim.claim_number,
        customer_id=claim.customer_id,
        policy_id=claim.policy_id,
        policy_number=claim.policy.policy_number,
        policy=ClaimPolicySummary(
            vehicle_registration=claim.policy.vehicle_registration,
            vehicle_make=claim.policy.vehicle_make,
            vehicle_model=claim.policy.vehicle_model,
            vehicle_year=claim.policy.vehicle_year,
            status=claim.policy.status,
            coverage_type=claim.policy.coverage_type,
            start_date=claim.policy.start_date,
            end_date=claim.policy.end_date,
            coverage_limit=float(claim.policy.coverage_limit),
            deductible=float(claim.policy.deductible),
            zero_dep=claim.policy.zero_dep,
        ),
        status=claim.status,
        incident_at=claim.incident_at,
        description=claim.description,
        reported_repair_amount=(
            float(claim.reported_repair_amount)
            if claim.reported_repair_amount is not None
            else None
        ),
        created_at=claim.created_at,
        updated_at=claim.updated_at,
    )


def _assessment_response(
    run,
    extraction_result,
    market_result,
    settlement_result,
    timeline_events,
    review_history,
    *,
    include_staff_summary: bool = False,
    evidence_request_open: bool = False,
    can_resubmit: bool = False,
) -> AssessmentResponse:
    estimate_extraction = None
    if extraction_result is not None:
        extraction, items = extraction_result
        estimate_extraction = EstimateExtractionResponse(
            status=extraction.status,
            extraction_method=extraction.extraction_method,
            currency=extraction.currency,
            reported_total=(
                float(extraction.reported_total) if extraction.reported_total is not None else None
            ),
            extracted_total=(
                float(extraction.extracted_total)
                if extraction.extracted_total is not None
                else None
            ),
            confidence=float(extraction.confidence) if extraction.confidence is not None else None,
            error_code=extraction.error_code,
            line_items=[
                EstimateLineItemResponse(
                    line_number=item.line_number,
                    description=item.description,
                    category=item.category,
                    normalized_part_key=item.normalized_part_key,
                    quantity=float(item.quantity) if item.quantity is not None else None,
                    unit_amount=float(item.unit_amount) if item.unit_amount is not None else None,
                    line_total=float(item.line_total),
                    confidence=float(item.confidence) if item.confidence is not None else None,
                    source_page=item.source_page,
                )
                for item in items
            ],
        )
    market_estimate = None
    if market_result is not None and market_result.market_research_status is not None:
        market_estimate = MarketEstimateResponse(
            status=market_result.market_research_status,
            minimum_total=(
                float(market_result.expected_min_amount)
                if market_result.expected_min_amount is not None
                else None
            ),
            maximum_total=(
                float(market_result.expected_max_amount)
                if market_result.expected_max_amount is not None
                else None
            ),
            evidence_coverage=(
                float(market_result.market_evidence_coverage)
                if market_result.market_evidence_coverage is not None
                else None
            ),
            range_position=market_result.market_range_position,
            cost_breakdown=market_result.market_cost_breakdown,
            sources=[
                MarketEstimateSourceResponse(**source)
                for source in (market_result.market_sources or [])
            ],
            notes=market_result.market_notes,
        )
    settlement = None
    if settlement_result is not None:
        settlement_summary_meta = (
            (run.assessment_summary or {}).get("settlement")
            if isinstance(run.assessment_summary, dict)
            else None
        )
        settlement_meta = (
            settlement_summary_meta if isinstance(settlement_summary_meta, dict) else {}
        )
        settlement = SettlementSummaryResponse(
            status=settlement_result.status,
            currency=settlement_result.currency,
            reported_amount=(
                float(settlement_result.reported_amount)
                if settlement_result.reported_amount is not None
                else None
            ),
            approved_amount=(
                float(settlement_result.approved_amount)
                if settlement_result.approved_amount is not None
                else None
            ),
            coverage_limit=(
                float(settlement_result.coverage_limit)
                if settlement_result.coverage_limit is not None
                else None
            ),
            deductible=(
                float(settlement_result.deductible)
                if settlement_result.deductible is not None
                else None
            ),
            recommended_payout=(
                float(settlement_result.recommended_payout)
                if settlement_result.recommended_payout is not None
                else None
            ),
            rule_version=settlement_result.rule_version,
            parts_depreciation=settlement_meta.get("parts_depreciation"),
            excluded_consumables=settlement_meta.get("excluded_consumables"),
            zero_depreciation_applied=settlement_meta.get("zero_depreciation_applied"),
            settlement_notes=settlement_meta.get("settlement_notes"),
        )
    is_customer = not include_staff_summary
    customer_route = run.route
    if is_customer and customer_route in {
        "fraud_investigation",
        "fraud_cleared_review",
    }:
        customer_route = "manual_review"
    evidence_request_message = None
    if evidence_request_open:
        evidence_request_message = next(
            (
                review.comment
                for review in reversed(review_history)
                if review.decision == "request_more_evidence"
            ),
            None,
        )
    return AssessmentResponse(
        run_id=run.run_id,
        claim_id=run.claim_id,
        status=run.status,
        route=customer_route,
        fraud_score=None if is_customer else run.fraud_score,
        recommended_payout=(
            float(run.recommended_payout) if run.recommended_payout is not None else None
        ),
        route_reasons=[] if is_customer else (run.route_reasons or []),
        error_code=None if is_customer else run.error_code,
        assessment_summary=run.assessment_summary if include_staff_summary else None,
        estimate_extraction=estimate_extraction,
        market_estimate=market_estimate,
        settlement=settlement,
        timeline_events=[
            _timeline_event_response(event) for event in timeline_events
        ],
        evidence_request_message=evidence_request_message,
        review_history=(
            [
                ReviewHistoryItem(
                    id=review.id,
                    sequence=review.review_sequence,
                    reviewer_role=review.reviewer_role,
                    decision=review.decision,
                    comment=review.comment,
                    created_at=review.created_at,
                )
                for review in review_history
            ]
            if not is_customer
            else []
        ),
        evidence_request_open=evidence_request_open,
        can_resubmit=can_resubmit,
        created_at=run.created_at,
        updated_at=run.updated_at,
    )


_CUSTOMER_TIMELINE_COPY = {
    "claim_submitted": (
        "Claim received",
        "Your claim and supporting evidence have been received.",
    ),
    "assessment_started": (
        "Assessment started",
        "We are reviewing your claim details and uploaded evidence.",
    ),
    "assessment_completed": (
        "Initial assessment complete",
        "The initial checks are complete and your claim is moving to the next step.",
    ),
    "claims_review_started": (
        "Claims team review",
        "A claims specialist is reviewing your case. No action is needed right now.",
    ),
    "additional_review_started": (
        "Additional specialist review",
        "Your claim needs an additional specialist check. No action is needed right now.",
    ),
    "returned_to_claims_team": (
        "Back with the claims team",
        "The additional check is complete and the claims team will continue the review.",
    ),
    "evidence_requested": (
        "More information needed",
        "Please review the request above and upload the requested evidence.",
    ),
    "additional_evidence_submitted": (
        "Additional evidence received",
        "We have received your new evidence and started reassessing your claim.",
    ),
    "claim_approved": (
        "Claim approved",
        "Your claim has been approved.",
    ),
    "payout_recommendation_ready": (
        "Payout recommendation ready",
        "A payout recommendation is available. This does not mean payment has been sent.",
    ),
    "claim_declined": (
        "Claim decision recorded",
        "The review is complete. Contact support if you need more information.",
    ),
    "claim_closed_after_review": (
        "Review completed",
        "The review is complete. Contact support if you need more information.",
    ),
    "assessment_attention_required": (
        "Additional review needed",
        "We need to complete an additional check before updating your claim.",
    ),
}


def _timeline_event_response(event) -> ClaimTimelineEventResponse:
    title, message = _CUSTOMER_TIMELINE_COPY.get(
        event.event_type,
        ("Claim update", "Your claim status has been updated."),
    )
    return ClaimTimelineEventResponse(
        id=event.id,
        event_type=event.event_type,
        title=title,
        message=message,
        created_at=event.created_at,
    )

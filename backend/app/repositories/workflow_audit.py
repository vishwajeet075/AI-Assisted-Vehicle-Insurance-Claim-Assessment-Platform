from datetime import datetime
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    AgentExecutionLog,
    ClaimDocument,
    ClaimReview,
    ClaimTimelineEvent,
    EstimateExtraction,
    EstimateExtractionItem,
    EstimateValidation,
    FraudAssessment,
    SettlementResult,
    WorkflowRun,
)


class WorkflowAuditRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def record_agent_execution(self, values: dict[str, Any]) -> None:
        existing = await self._session.scalar(
            select(AgentExecutionLog).where(
                AgentExecutionLog.workflow_run_id == values["workflow_run_id"],
                AgentExecutionLog.node_name == values["node_name"],
                AgentExecutionLog.attempt_number == values["attempt_number"],
            )
        )
        if existing is None:
            self._session.add(AgentExecutionLog(**values))
            return
        for key, value in values.items():
            setattr(existing, key, value)

    async def persist_run_results(
        self,
        workflow_run_id: str,
        *,
        estimate_extraction: dict[str, Any] | None,
        estimate_validation: dict[str, Any] | None,
        fraud_analysis: dict[str, Any] | None,
        fraud_result: dict[str, Any] | None,
        settlement_result: dict[str, Any] | None,
        policy_result: dict[str, Any] | None,
        errors: list[dict[str, Any]],
    ) -> None:
        extraction_record = None
        if estimate_extraction is not None:
            extraction_record = await self._get_or_create(
                EstimateExtraction,
                workflow_run_id=workflow_run_id,
            )
            status = estimate_extraction.get("status", "failed")
            source_document_id = estimate_extraction.get("source_evidence_id")
            extraction_record.source_document_id = (
                source_document_id if source_document_id and source_document_id > 0 else None
            )
            extraction_method = estimate_extraction.get(
                "extraction_method",
                "manual_demo_input",
            )
            extraction_record.extraction_method = extraction_method
            extraction_record.status = status
            extraction_record.currency = estimate_extraction.get("currency", "INR")
            extraction_record.garage_name = estimate_extraction.get("garage_name")
            manual_amount = estimate_extraction.get("manual_reported_amount")
            if extraction_method == "manual_demo_input" and manual_amount is None:
                manual_amount = estimate_extraction.get("reported_amount")
            extraction_record.reported_total = manual_amount
            extraction_record.extracted_total = (
                None
                if extraction_method == "manual_demo_input"
                else estimate_extraction.get("reported_amount")
            )
            extraction_record.confidence = estimate_extraction.get("confidence")
            extraction_record.error_code = self._error_code(errors, "estimate_extraction")
            await self._session.flush()
            if extraction_record.source_document_id is not None:
                document = await self._session.get(
                    ClaimDocument,
                    extraction_record.source_document_id,
                )
                if document is not None:
                    document.parse_status = (
                        "failed"
                        if status != "succeeded"
                        else "review_required"
                        if extraction_record.error_code is not None
                        else "succeeded"
                    )
            await self._session.execute(
                delete(EstimateExtractionItem).where(
                    EstimateExtractionItem.estimate_extraction_id == extraction_record.id
                )
            )
            for line_number, item in enumerate(
                estimate_extraction.get("line_items", []),
                start=1,
            ):
                self._session.add(
                    EstimateExtractionItem(
                        estimate_extraction_id=extraction_record.id,
                        line_number=line_number,
                        description=item["description"],
                        category=item["category"],
                        normalized_part_key=item.get("normalized_part_key"),
                        quantity=item.get("quantity"),
                        unit_amount=item.get("unit_amount"),
                        line_total=item["line_total"],
                        confidence=item.get("confidence"),
                        source_page=item.get("source_page"),
                    )
                )

        if estimate_validation is not None:
            validation = await self._get_or_create(
                EstimateValidation,
                workflow_run_id=workflow_run_id,
            )
            validation.status = estimate_validation.get("status", "failed")
            validation.currency = "INR"
            validation.expected_amount = estimate_validation.get("expected_amount")
            validation.expected_min_amount = estimate_validation.get("expected_min")
            validation.expected_max_amount = estimate_validation.get("expected_max")
            validation.reported_amount = estimate_validation.get("reported_amount")
            validation.variance_score = estimate_validation.get("variance_score")
            validation.repair_cost_version = estimate_validation.get("repair_cost_version")
            validation.unpriced_parts = estimate_validation.get("unpriced_parts")
            validation.market_research_status = estimate_validation.get(
                "market_research_status"
            )
            validation.market_range_position = estimate_validation.get(
                "market_range_position"
            )
            evidence_coverage = estimate_validation.get("evidence_coverage")
            validation.market_evidence_coverage = (
                evidence_coverage if evidence_coverage is not None else None
            )
            validation.market_cost_breakdown = estimate_validation.get("cost_breakdown")
            validation.market_sources = estimate_validation.get("sources")
            validation.market_notes = (
                estimate_validation.get("market_notes")
                or estimate_validation.get("comparison_note")
            )
            validation.summary = estimate_validation.get("summary")
            validation.error_code = self._error_code(errors, "estimate_validation")
            if extraction_record is not None:
                validation.estimate_extraction_id = extraction_record.id

        if fraud_result is not None:
            fraud = await self._get_or_create(
                FraudAssessment,
                workflow_run_id=workflow_run_id,
            )
            fraud.status = fraud_result.get("status", "failed")
            fraud.score = fraud_result.get("score")
            fraud.category = fraud_result.get("category")
            fraud.feature_scores = fraud_result.get("components")
            fraud.anomaly_indicators = (
                fraud_analysis.get("anomaly_indicators") if fraud_analysis is not None else None
            )
            fraud.summary = fraud_analysis.get("summary") if fraud_analysis else None
            fraud.error_code = self._error_code(errors, "fraud_scoring")

        if settlement_result is not None:
            settlement = await self._get_or_create(
                SettlementResult,
                workflow_run_id=workflow_run_id,
            )
            settlement.status = settlement_result.get("status", "failed")
            settlement.currency = settlement_result.get("currency", "INR")
            settlement.expected_cost = (
                estimate_validation.get("expected_amount")
                if estimate_validation is not None
                else None
            )
            settlement.reported_amount = (
                estimate_validation.get("reported_amount")
                if estimate_validation is not None
                else None
            )
            settlement.coverage_limit = (
                policy_result.get("coverage_limit") if policy_result else None
            )
            settlement.deductible = policy_result.get("deductible") if policy_result else None
            settlement.approved_amount = settlement_result.get(
                "approved_amount",
                settlement.expected_cost,
            )
            settlement.recommended_payout = settlement_result.get("recommended_payout")
            settlement.rule_version = settlement_result.get("rule_version")
            settlement.error_code = self._error_code(errors, "settlement_calculation")

    async def record_review(
        self,
        *,
        workflow_run_id: str,
        reviewer_id: int,
        reviewer_role: str,
        review_sequence: int,
        recommended_route: str,
        decision: str,
        comment: str,
        evidence_snapshot: dict[str, list[int]] | None = None,
        created_at: datetime,
    ) -> None:
        review = await self._session.scalar(
            select(ClaimReview).where(
                ClaimReview.workflow_run_id == workflow_run_id,
                ClaimReview.review_sequence == review_sequence,
            )
        )
        if review is None:
            review = ClaimReview(
                workflow_run_id=workflow_run_id,
                reviewer_id=reviewer_id,
                review_sequence=review_sequence,
                created_at=created_at,
            )
            self._session.add(review)
        review.reviewer_id = reviewer_id
        review.reviewer_role = reviewer_role
        review.recommended_route = recommended_route
        review.decision = decision
        review.comment = comment
        review.evidence_snapshot = evidence_snapshot

    async def record_timeline_event(
        self,
        *,
        claim_id: int,
        event_key: str,
        event_type: str,
        workflow_run_id: str | None = None,
    ) -> None:
        existing = await self._session.scalar(
            select(ClaimTimelineEvent.id).where(ClaimTimelineEvent.event_key == event_key)
        )
        if existing is None:
            self._session.add(
                ClaimTimelineEvent(
                    claim_id=claim_id,
                    workflow_run_id=workflow_run_id,
                    event_key=event_key,
                    event_type=event_type,
                )
            )

    async def list_timeline_events(self, claim_id: int) -> list[ClaimTimelineEvent]:
        result = await self._session.execute(
            select(ClaimTimelineEvent)
            .where(ClaimTimelineEvent.claim_id == claim_id)
            .order_by(ClaimTimelineEvent.created_at, ClaimTimelineEvent.id)
        )
        return list(result.scalars().all())

    async def list_agent_executions(self, workflow_run_id: str) -> list[AgentExecutionLog]:
        result = await self._session.execute(
            select(AgentExecutionLog)
            .where(AgentExecutionLog.workflow_run_id == workflow_run_id)
            .order_by(AgentExecutionLog.started_at, AgentExecutionLog.id)
        )
        return list(result.scalars().all())

    async def list_reviews(self, workflow_run_id: str) -> list[ClaimReview]:
        result = await self._session.execute(
            select(ClaimReview)
            .where(ClaimReview.workflow_run_id == workflow_run_id)
            .order_by(ClaimReview.review_sequence)
        )
        return list(result.scalars().all())

    async def list_reviews_for_claim(self, claim_id: int) -> list[ClaimReview]:
        result = await self._session.execute(
            select(ClaimReview)
            .join(WorkflowRun, WorkflowRun.run_id == ClaimReview.workflow_run_id)
            .where(WorkflowRun.claim_id == claim_id)
            .order_by(WorkflowRun.id, ClaimReview.review_sequence)
        )
        return list(result.scalars().all())

    async def get_latest_review(self, workflow_run_id: str) -> ClaimReview | None:
        return await self._session.scalar(
            select(ClaimReview)
            .where(ClaimReview.workflow_run_id == workflow_run_id)
            .order_by(ClaimReview.review_sequence.desc())
            .limit(1)
        )

    async def get_estimate_extraction(
        self,
        workflow_run_id: str,
    ) -> tuple[EstimateExtraction, list[EstimateExtractionItem]] | None:
        extraction = await self._session.scalar(
            select(EstimateExtraction).where(EstimateExtraction.workflow_run_id == workflow_run_id)
        )
        if extraction is None:
            return None
        result = await self._session.execute(
            select(EstimateExtractionItem)
            .where(EstimateExtractionItem.estimate_extraction_id == extraction.id)
            .order_by(EstimateExtractionItem.line_number)
        )
        return extraction, list(result.scalars().all())

    async def get_estimate_validation(self, workflow_run_id: str) -> EstimateValidation | None:
        return await self._session.scalar(
            select(EstimateValidation).where(
                EstimateValidation.workflow_run_id == workflow_run_id
            )
        )

    async def get_settlement_result(self, workflow_run_id: str) -> SettlementResult | None:
        return await self._session.scalar(
            select(SettlementResult).where(SettlementResult.workflow_run_id == workflow_run_id)
        )

    async def _get_or_create(self, model: type[Any], **identity: Any) -> Any:
        record = await self._session.scalar(select(model).filter_by(**identity))
        if record is None:
            record = model(**identity)
            self._session.add(record)
        return record

    @staticmethod
    def _error_code(errors: list[dict[str, Any]], node_name: str) -> str | None:
        return next(
            (error["code"] for error in reversed(errors) if error.get("node") == node_name),
            None,
        )

from datetime import datetime

from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.db.models import Claim, ClaimReview, WorkflowRun


class WorkflowRunRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_latest_for_claim(self, claim_id: int) -> WorkflowRun | None:
        result = await self._session.execute(
            select(WorkflowRun)
            .where(WorkflowRun.claim_id == claim_id)
            .order_by(WorkflowRun.id.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def get_by_run_id(self, run_id: str) -> WorkflowRun | None:
        result = await self._session.execute(
            select(WorkflowRun).where(WorkflowRun.run_id == run_id)
        )
        return result.scalar_one_or_none()

    async def list_review_queue(
        self,
        *,
        role: str,
        reviewer_id: int,
        bucket: str,
        limit: int,
        offset: int,
    ) -> tuple[
        list[tuple[Claim, WorkflowRun | None, bool, str | None, datetime | None]],
        int,
        int,
        int,
        int,
        int,
    ]:
        latest_runs = (
            select(
                WorkflowRun.claim_id.label("claim_id"),
                func.max(WorkflowRun.id).label("run_id"),
            )
            .group_by(WorkflowRun.claim_id)
            .subquery()
        )
        query = (
            select(
                Claim,
                WorkflowRun,
                self._actionable_filter(role).label("is_actionable"),
                self._last_decision(reviewer_id, role).label("last_decision"),
                self._last_reviewed_at(reviewer_id, role).label("last_reviewed_at"),
            )
            .outerjoin(latest_runs, latest_runs.c.claim_id == Claim.id)
            .outerjoin(WorkflowRun, WorkflowRun.id == latest_runs.c.run_id)
            .options(joinedload(Claim.policy))
        )

        actionable = self._actionable_filter(role)
        history = self._has_review_by_user(reviewer_id, role)
        auto_approved = self._auto_approved_filter(role)
        if role not in {"claims_officer", "fraud_investigator", "admin"}:
            raise ValueError(f"Role {role} cannot access a staff claim queue.")
        if bucket == "actionable":
            query = query.where(actionable)
        elif bucket == "handled":
            query = query.where(history)
        elif bucket == "auto_approved":
            query = query.where(auto_approved)
        elif bucket == "all":
            if role != "admin":
                query = query.where(or_(actionable, history, auto_approved))
        else:
            raise ValueError(f"Unknown review queue bucket: {bucket}.")

        count_query = select(func.count()).select_from(query.order_by(None).subquery())
        total = int(await self._session.scalar(count_query) or 0)
        actionable_count_query = (
            select(func.count())
            .select_from(Claim)
            .outerjoin(latest_runs, latest_runs.c.claim_id == Claim.id)
            .outerjoin(WorkflowRun, WorkflowRun.id == latest_runs.c.run_id)
            .where(actionable)
        )
        actionable_total = int(await self._session.scalar(actionable_count_query) or 0)
        handled_count_query = (
            select(func.count())
            .select_from(Claim)
            .where(history)
        )
        handled_total = int(await self._session.scalar(handled_count_query) or 0)
        auto_approved_count_query = (
            select(func.count())
            .select_from(Claim)
            .outerjoin(latest_runs, latest_runs.c.claim_id == Claim.id)
            .outerjoin(WorkflowRun, WorkflowRun.id == latest_runs.c.run_id)
            .where(auto_approved)
        )
        auto_approved_total = int(await self._session.scalar(auto_approved_count_query) or 0)
        all_count_query = (
            select(func.count())
            .select_from(Claim)
            .outerjoin(latest_runs, latest_runs.c.claim_id == Claim.id)
            .outerjoin(WorkflowRun, WorkflowRun.id == latest_runs.c.run_id)
        )
        if role != "admin":
            all_count_query = all_count_query.where(or_(actionable, history, auto_approved))
        all_total = int(await self._session.scalar(all_count_query) or 0)
        result = await self._session.execute(
            query.order_by(Claim.updated_at.desc(), Claim.id.desc()).limit(limit).offset(offset)
        )
        rows = [
            (
                claim,
                run,
                bool(is_actionable),
                last_decision,
                last_reviewed_at,
            )
            for claim, run, is_actionable, last_decision, last_reviewed_at in result.unique().all()
        ]
        return rows, total, actionable_total, handled_total, all_total, auto_approved_total

    async def has_review_by_user(
        self,
        *,
        claim_id: int,
        reviewer_id: int,
        reviewer_role: str,
    ) -> bool:
        return bool(
            await self._session.scalar(
                select(
                    exists(
                        select(ClaimReview.id)
                        .join(WorkflowRun, WorkflowRun.run_id == ClaimReview.workflow_run_id)
                        .where(
                            WorkflowRun.claim_id == claim_id,
                            ClaimReview.reviewer_id == reviewer_id,
                            ClaimReview.reviewer_role == reviewer_role,
                        )
                    )
                )
            )
        )

    @staticmethod
    def _actionable_filter(role: str):
        waiting = and_(
            Claim.status == "under_review",
            WorkflowRun.status == "review_required",
        )
        if role == "claims_officer":
            return or_(
                and_(
                    waiting,
                    WorkflowRun.route.in_(("manual_review", "fraud_cleared_review")),
                ),
                and_(
                    Claim.status == "under_review",
                    WorkflowRun.status.in_(("failed", "failed_validation")),
                    WorkflowRun.route.is_(None),
                ),
            )
        if role == "fraud_investigator":
            return and_(waiting, WorkflowRun.route == "fraud_investigation")
        return and_(waiting, WorkflowRun.route.is_not(None))

    @staticmethod
    def _auto_approved_filter(role: str):
        if role in {"claims_officer", "admin"}:
            return and_(
                Claim.status == "approved",
                WorkflowRun.route == "auto_approve",
            )
        return Claim.id < 0

    @staticmethod
    def _has_review_by_user(reviewer_id: int, reviewer_role: str):
        return exists(
            select(ClaimReview.id)
            .join(WorkflowRun, WorkflowRun.run_id == ClaimReview.workflow_run_id)
            .where(
                WorkflowRun.claim_id == Claim.id,
                ClaimReview.reviewer_id == reviewer_id,
                ClaimReview.reviewer_role == reviewer_role,
            )
        )

    @staticmethod
    def _last_decision(reviewer_id: int, reviewer_role: str):
        return (
            select(ClaimReview.decision)
            .join(WorkflowRun, WorkflowRun.run_id == ClaimReview.workflow_run_id)
            .where(
                WorkflowRun.claim_id == Claim.id,
                ClaimReview.reviewer_id == reviewer_id,
                ClaimReview.reviewer_role == reviewer_role,
            )
            .order_by(WorkflowRun.id.desc(), ClaimReview.review_sequence.desc())
            .limit(1)
            .scalar_subquery()
        )

    @staticmethod
    def _last_reviewed_at(reviewer_id: int, reviewer_role: str):
        return (
            select(ClaimReview.created_at)
            .join(WorkflowRun, WorkflowRun.run_id == ClaimReview.workflow_run_id)
            .where(
                WorkflowRun.claim_id == Claim.id,
                ClaimReview.reviewer_id == reviewer_id,
                ClaimReview.reviewer_role == reviewer_role,
            )
            .order_by(WorkflowRun.id.desc(), ClaimReview.review_sequence.desc())
            .limit(1)
            .scalar_subquery()
        )

from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from math import ceil
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.analytics.schemas import (
    AgentTelemetryItem,
    AIHealthTelemetry,
    AnalyticsKPIs,
    AnalyticsOverviewResponse,
    CountMetricItem,
    FinancialTelemetry,
    RecentPipelineRunItem,
    VehicleFleetMetric,
)
from app.db.models import (
    AgentExecutionLog,
    Claim,
    EstimateValidation,
    Policy,
    SettlementResult,
    WorkflowRun,
)

_PIPELINE_NODE_ORDER = {
    "validate_submission": 1,
    "claim_intake": 2,
    "policy_verification": 3,
    "damage_assessment": 4,
    "estimate_extraction": 5,
    "claim_history": 6,
    "market_repair_estimation": 7,
    "estimate_validation": 8,
    "fraud_analysis": 9,
    "fraud_scoring": 10,
    "claim_investigator": 11,
    "route_claim": 12,
    "settlement_calculation": 13,
}

_ROUTE_LABELS = {
    "auto_approve": "Auto approve",
    "manual_review": "Manual review",
    "fraud_investigation": "Fraud investigation",
    "fraud_cleared_review": "Fraud cleared review",
    "reviewer_approved": "Reviewer approved",
    "unassigned": "Unassigned",
}


class AnalyticsRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_overview(self, *, days: int | None = 30) -> AnalyticsOverviewResponse:
        now = datetime.now(UTC)
        cutoff = (now - timedelta(days=days)).replace(tzinfo=None) if days is not None else None

        claims_stmt = select(Claim, Policy).join(Policy, Policy.id == Claim.policy_id)
        if cutoff is not None:
            claims_stmt = claims_stmt.where(Claim.created_at >= cutoff)
        claim_rows = (await self._session.execute(claims_stmt)).all()

        runs_stmt = select(WorkflowRun).order_by(
            WorkflowRun.created_at.desc(),
            WorkflowRun.id.desc(),
        )
        if cutoff is not None:
            runs_stmt = runs_stmt.where(WorkflowRun.created_at >= cutoff)
        all_runs = list((await self._session.scalars(runs_stmt)).all())

        run_ids = [run.run_id for run in all_runs]
        logs_by_run: dict[str, list[AgentExecutionLog]] = defaultdict(list)
        all_logs: list[AgentExecutionLog] = []
        validations_by_run: dict[str, EstimateValidation] = {}
        settlements_by_run: dict[str, SettlementResult] = {}

        if run_ids:
            logs_result = await self._session.scalars(
                select(AgentExecutionLog).where(AgentExecutionLog.workflow_run_id.in_(run_ids))
            )
            all_logs = list(logs_result.all())
            for log in all_logs:
                logs_by_run[log.workflow_run_id].append(log)

            val_result = await self._session.scalars(
                select(EstimateValidation).where(EstimateValidation.workflow_run_id.in_(run_ids))
            )
            for val in val_result.all():
                validations_by_run[val.workflow_run_id] = val

            settle_result = await self._session.scalars(
                select(SettlementResult).where(SettlementResult.workflow_run_id.in_(run_ids))
            )
            for s in settle_result.all():
                settlements_by_run[s.workflow_run_id] = s

        # Map claim_id -> (Claim, Policy) and keep latest WorkflowRun per claim
        claims_by_id: dict[int, tuple[Claim, Policy]] = {
            claim.id: (claim, policy) for claim, policy in claim_rows
        }
        latest_run_by_claim: dict[int, WorkflowRun] = {}
        for run in all_runs:
            if run.claim_id not in latest_run_by_claim:
                latest_run_by_claim[run.claim_id] = run

        non_draft_claims = [c for c, _ in claim_rows if c.status != "draft"]
        draft_claims = [c for c, _ in claim_rows if c.status == "draft"]

        latest_runs = list(latest_run_by_claim.values())
        route_counter: Counter[str] = Counter()
        risk_counter: Counter[str] = Counter({"low": 0, "medium": 0, "high": 0})
        signal_counter: Counter[str] = Counter()

        fraud_scores: list[int] = []
        run_latencies: list[int] = []
        coverages: list[float] = []
        investigator_invoked = 0
        investigator_skipped = 0
        policy_fallback_count = 0
        reused_evidence_hits = 0
        perceptual_duplicate_hits = 0
        forensics_anomaly_hits = 0
        synthetic_or_spoofed_media_hits = 0
        ctl_flagged_count = 0

        total_claimed_estimate = 0.0
        total_approved_repair_amount = 0.0
        total_recommended_payout = 0.0
        total_savings_amount = 0.0
        settled_claims_count = 0

        vehicle_groups: dict[str, list[tuple[float | None, int | None]]] = defaultdict(list)

        for run in latest_runs:
            route_key = run.route or "unassigned"
            route_counter[route_key] += 1

            if run.fraud_score is not None:
                fraud_scores.append(run.fraud_score)
                if run.fraud_score < 30:
                    risk_counter["low"] += 1
                elif run.fraud_score <= 70:
                    risk_counter["medium"] += 1
                else:
                    risk_counter["high"] += 1

            run_logs = logs_by_run.get(run.run_id, [])
            run_total_ms = _wall_or_sum_latency_ms(run_logs)
            if run_total_ms is not None:
                run_latencies.append(run_total_ms)

            summary = run.assessment_summary or {}
            if isinstance(summary, dict):
                fraud_block = summary.get("fraud") or {}
                if isinstance(fraud_block, dict):
                    for sig in fraud_block.get("evidence_risk_signals") or []:
                        if isinstance(sig, str):
                            signal_counter[sig] += 1

                policy_block = summary.get("policy") or {}
                if (
                    isinstance(policy_block, dict)
                    and policy_block.get("summary_status") == "fallback"
                ):
                    policy_fallback_count += 1

                history_block = summary.get("claim_history") or {}
                if isinstance(history_block, dict):
                    if history_block.get("reused_evidence_matches"):
                        reused_evidence_hits += 1
                    if history_block.get("perceptually_similar_evidence"):
                        perceptual_duplicate_hits += 1
                    forensics_block = history_block.get("evidence_forensics")
                    tamper_set = (
                        set(forensics_block.get("tamper_signals") or [])
                        if isinstance(forensics_block, dict)
                        else set()
                    )
                    if tamper_set:
                        forensics_anomaly_hits += 1
                    damage_block = summary.get("damage") or {}
                    auth_val = (
                        damage_block.get("photo_authenticity")
                        if isinstance(damage_block, dict)
                        else None
                    )
                    if (
                        auth_val in {"suspected_synthetic_or_ai", "screen_recapture"}
                        or bool(
                            tamper_set
                            & {"c2pa_ai_provenance_detected", "spoofed_camera_exif_suspected"}
                        )
                    ):
                        synthetic_or_spoofed_media_hits += 1

                est_block = summary.get("estimate") or {}
                if isinstance(est_block, dict):
                    if est_block.get("constructive_total_loss_risk"):
                        ctl_flagged_count += 1
                    cov = est_block.get("evidence_coverage")
                    if isinstance(cov, (int, float)):
                        coverages.append(float(cov) * 100.0)

                inv_block = summary.get("investigation") or {}
                if isinstance(inv_block, dict) and inv_block.get("status") in {
                    "succeeded",
                    "degraded",
                }:
                    investigator_invoked += 1
                else:
                    investigator_skipped += 1

            val = validations_by_run.get(run.run_id)
            reported_amt = (
                float(val.reported_amount)
                if val is not None and val.reported_amount is not None
                else _extract_reported_amount(summary)
            )
            if reported_amt is not None:
                total_claimed_estimate += reported_amt

            settlement = settlements_by_run.get(run.run_id)
            if settlement is not None and settlement.status == "succeeded":
                settled_claims_count += 1
                s_reported = (
                    float(settlement.reported_amount)
                    if settlement.reported_amount is not None
                    else (reported_amt or 0.0)
                )
                s_approved = float(settlement.approved_amount or 0.0)
                s_payout = float(settlement.recommended_payout or 0.0)
                total_approved_repair_amount += s_approved
                total_recommended_payout += s_payout
                total_savings_amount += max(0.0, s_reported - s_payout)

            claim_pair = claims_by_id.get(run.claim_id)
            if claim_pair is not None:
                _, policy = claim_pair
                label = f"{policy.vehicle_make} {policy.vehicle_model}".strip()
                vehicle_groups[label].append((reported_amt, run.fraud_score))

        # Per-agent model telemetry across all runs in window
        grouped_logs: dict[tuple[str, str], list[AgentExecutionLog]] = defaultdict(list)
        for log in all_logs:
            grouped_logs[(log.node_name, log.model_name)].append(log)

        agent_telemetry: list[AgentTelemetryItem] = []
        for (node_name, model_name), logs in sorted(
            grouped_logs.items(),
            key=lambda kv: (_PIPELINE_NODE_ORDER.get(kv[0][0], 99), kv[0][0], kv[0][1]),
        ):
            total_node_runs = len(logs)
            success_count = sum(1 for item in logs if item.status == "succeeded")
            failed_count = total_node_runs - success_count
            latencies = sorted(
                int(item.latency_ms) for item in logs if item.latency_ms is not None
            )
            last_error = next(
                (item.error_code for item in reversed(logs) if item.error_code),
                None,
            )
            agent_telemetry.append(
                AgentTelemetryItem(
                    node_name=node_name,
                    model_name=model_name,
                    run_count=total_node_runs,
                    success_count=success_count,
                    failed_count=failed_count,
                    success_rate_pct=round((success_count / total_node_runs) * 100.0, 1),
                    avg_latency_ms=(
                        round(sum(latencies) / len(latencies)) if latencies else None
                    ),
                    p95_latency_ms=_percentile(latencies, 0.95),
                    max_latency_ms=latencies[-1] if latencies else None,
                    last_error_code=last_error,
                )
            )

        auto_approved_count = route_counter.get("auto_approve", 0)
        assessed_count = len(latest_runs)
        stp_rate = (
            round((auto_approved_count / assessed_count) * 100.0, 1)
            if assessed_count > 0
            else 0.0
        )

        kpis = AnalyticsKPIs(
            total_claims=len(non_draft_claims),
            draft_claims=len(draft_claims),
            total_runs=len(all_runs),
            auto_approved_count=auto_approved_count,
            stp_rate_pct=stp_rate,
            manual_review_count=route_counter.get("manual_review", 0)
            + route_counter.get("fraud_cleared_review", 0),
            fraud_investigation_count=route_counter.get("fraud_investigation", 0),
            reviewer_approved_count=route_counter.get("reviewer_approved", 0),
            approved_claims_count=sum(1 for c in non_draft_claims if c.status == "approved"),
            rejected_claims_count=sum(1 for c in non_draft_claims if c.status == "rejected"),
            fraud_confirmed_count=sum(1 for c in non_draft_claims if c.status == "fraud_confirmed"),
            under_review_count=sum(
                1
                for c in non_draft_claims
                if c.status in {"under_review", "action_required", "processing"}
            ),
            avg_fraud_score=(
                round(sum(fraud_scores) / len(fraud_scores), 1) if fraud_scores else None
            ),
            avg_turnaround_ms=(
                round(sum(run_latencies) / len(run_latencies)) if run_latencies else None
            ),
        )

        route_breakdown = [
            CountMetricItem(
                key=key,
                label=_ROUTE_LABELS.get(key, key.replace("_", " ").title()),
                count=count,
            )
            for key, count in route_counter.most_common()
        ]
        risk_distribution = [
            CountMetricItem(key="low", label="Low (<30)", count=risk_counter["low"]),
            CountMetricItem(key="medium", label="Medium (30-70)", count=risk_counter["medium"]),
            CountMetricItem(key="high", label="High (71+)", count=risk_counter["high"]),
        ]
        signal_frequency = [
            CountMetricItem(
                key=sig,
                label=sig.replace("_", " ").capitalize(),
                count=count,
            )
            for sig, count in signal_counter.most_common(10)
        ]

        vehicle_breakdown: list[VehicleFleetMetric] = []
        for label, records in sorted(
            vehicle_groups.items(), key=lambda kv: len(kv[1]), reverse=True
        ):
            amts = [amt for amt, _ in records if amt is not None]
            scores = [sc for _, sc in records if sc is not None]
            vehicle_breakdown.append(
                VehicleFleetMetric(
                    vehicle_label=label,
                    claim_count=len(records),
                    avg_reported_amount=round(sum(amts) / len(amts), 2) if amts else None,
                    avg_fraud_score=round(sum(scores) / len(scores), 1) if scores else None,
                )
            )

        recent_runs: list[RecentPipelineRunItem] = []
        for run in all_runs[:10]:
            claim_pair = claims_by_id.get(run.claim_id)
            if claim_pair is None:
                claim_obj = await self._session.get(Claim, run.claim_id)
                policy_obj = (
                    await self._session.get(Policy, claim_obj.policy_id)
                    if claim_obj is not None
                    else None
                )
            else:
                claim_obj, policy_obj = claim_pair
            if claim_obj is None:
                continue
            vehicle_label = (
                f"{policy_obj.vehicle_year} {policy_obj.vehicle_make} {policy_obj.vehicle_model}"
                if policy_obj is not None
                else "Unknown vehicle"
            )
            val = validations_by_run.get(run.run_id)
            summary = run.assessment_summary or {}
            reported_amt = (
                float(val.reported_amount)
                if val is not None and val.reported_amount is not None
                else _extract_reported_amount(summary)
            )
            inv_block = summary.get("investigation") if isinstance(summary, dict) else {}
            inv_ran = isinstance(inv_block, dict) and inv_block.get("status") in {
                "succeeded",
                "degraded",
            }
            recent_runs.append(
                RecentPipelineRunItem(
                    claim_id=run.claim_id,
                    claim_number=claim_obj.claim_number,
                    vehicle_label=vehicle_label,
                    route=run.route,
                    workflow_status=run.status,
                    fraud_score=run.fraud_score,
                    reported_amount=reported_amt,
                    recommended_payout=(
                        float(run.recommended_payout)
                        if run.recommended_payout is not None
                        else None
                    ),
                    total_latency_ms=_wall_or_sum_latency_ms(logs_by_run.get(run.run_id, [])),
                    investigator_ran=inv_ran,
                    created_at=run.created_at,
                )
            )

        return AnalyticsOverviewResponse(
            window_days=days,
            generated_at=now,
            kpis=kpis,
            financials=FinancialTelemetry(
                total_claimed_estimate=round(total_claimed_estimate, 2),
                total_approved_repair_amount=round(total_approved_repair_amount, 2),
                total_recommended_payout=round(total_recommended_payout, 2),
                total_savings_amount=round(total_savings_amount, 2),
                settled_claims_count=settled_claims_count,
                ctl_flagged_count=ctl_flagged_count,
            ),
            route_breakdown=route_breakdown,
            risk_distribution=risk_distribution,
            agent_telemetry=agent_telemetry,
            signal_frequency=signal_frequency,
            ai_health=AIHealthTelemetry(
                avg_evidence_coverage_pct=(
                    round(sum(coverages) / len(coverages), 1) if coverages else None
                ),
                investigator_invoked_count=investigator_invoked,
                investigator_skipped_count=investigator_skipped,
                policy_fallback_count=policy_fallback_count,
                reused_evidence_hits=reused_evidence_hits,
                perceptual_duplicate_hits=perceptual_duplicate_hits,
                forensics_anomaly_hits=forensics_anomaly_hits,
                synthetic_or_spoofed_media_hits=synthetic_or_spoofed_media_hits,
            ),
            vehicle_breakdown=vehicle_breakdown,
            recent_runs=recent_runs,
        )


def _wall_or_sum_latency_ms(logs: list[AgentExecutionLog]) -> int | None:
    if not logs:
        return None
    starts = [log.started_at for log in logs if log.started_at is not None]
    ends = [log.completed_at for log in logs if log.completed_at is not None]
    if starts and ends:
        elapsed_ms = round((max(ends) - min(starts)).total_seconds() * 1000)
        if elapsed_ms >= 0:
            return elapsed_ms
    latencies = [int(log.latency_ms) for log in logs if log.latency_ms is not None]
    return sum(latencies) if latencies else None


def _percentile(sorted_values: list[int], quantile: float) -> int | None:
    if not sorted_values:
        return None
    idx = max(0, min(len(sorted_values) - 1, ceil(len(sorted_values) * quantile) - 1))
    return sorted_values[idx]


def _extract_reported_amount(summary: Any) -> float | None:
    if not isinstance(summary, dict):
        return None
    est = summary.get("estimate")
    if isinstance(est, dict) and isinstance(est.get("reported_amount"), (int, float)):
        return float(est["reported_amount"])
    return None

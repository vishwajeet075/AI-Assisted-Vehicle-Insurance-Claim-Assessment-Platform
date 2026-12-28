from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.repositories.claims import ClaimHistoryRepository, EvidenceRepository
from app.workflow.agents import AgentExecutionError
from app.workflow.state import ClaimHistoryResult, ClaimState


class DatabaseClaimHistoryAgent:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def claim_history(self, state: ClaimState) -> ClaimHistoryResult:
        try:
            async with self._session_factory() as session:
                history_repo = ClaimHistoryRepository(session)
                evidence_repo = EvidenceRepository(session)
                prior_claim_count = await history_repo.count_for_customer(
                    state["customer_id"],
                    current_claim_id=state["claim_id"],
                )
                prior_fraud_confirmed_count = (
                    await history_repo.count_fraud_confirmed_for_customer(
                        state["customer_id"],
                        current_claim_id=state["claim_id"],
                    )
                )
                reused_evidence_matches = await evidence_repo.find_reused_evidence_matches(
                    state["claim_id"]
                )
                find_similar = getattr(evidence_repo, "find_similar_images_by_dhash", None)
                perceptually_similar = (
                    await find_similar(state["claim_id"])
                    if callable(find_similar)
                    else []
                )
                summarize_policy = getattr(history_repo, "summarize_policy_context", None)
                policy_context = (
                    await summarize_policy(
                        customer_id=state["customer_id"],
                        current_claim_id=state["claim_id"],
                        incident_at=state.get("incident_at"),
                    )
                    if callable(summarize_policy)
                    else None
                )
                find_cross = getattr(history_repo, "find_cross_account_vehicle_claims", None)
                cross_account = (
                    await find_cross(
                        current_claim_id=state["claim_id"],
                        customer_id=state["customer_id"],
                    )
                    if callable(find_cross)
                    else []
                )
                find_parts = getattr(history_repo, "find_repeat_claimed_parts", None)
                prior_parts = (
                    await find_parts(current_claim_id=state["claim_id"])
                    if callable(find_parts)
                    else []
                )
                inspect_forensics = getattr(evidence_repo, "inspect_evidence_forensics", None)
                evidence_forensics = (
                    await inspect_forensics(
                        state["claim_id"],
                        incident_at=state.get("incident_at"),
                    )
                    if callable(inspect_forensics)
                    else None
                )
        except SQLAlchemyError as error:
            raise AgentExecutionError(
                "claim_history_unavailable",
                "Customer claim history could not be retrieved.",
                retryable=True,
            ) from error
        result: ClaimHistoryResult = {
            "status": "succeeded",
            "prior_claim_count": prior_claim_count,
            "prior_fraud_confirmed_count": prior_fraud_confirmed_count,
            "reused_evidence_matches": reused_evidence_matches,
        }
        if perceptually_similar:
            result["perceptually_similar_evidence"] = perceptually_similar
        if cross_account:
            result["cross_account_vehicle_claims"] = cross_account
        if prior_parts:
            result["prior_claimed_parts"] = prior_parts
        if evidence_forensics is not None and (
            evidence_forensics.get("images") or evidence_forensics.get("documents")
        ):
            result["evidence_forensics"] = evidence_forensics
        if policy_context is not None:
            same_policy_prior, open_claims, same_incident_claims = policy_context
            result["same_policy_prior_claim_count"] = same_policy_prior
            result["other_vehicles_prior_claim_count"] = max(
                0, prior_claim_count - same_policy_prior
            )
            result["same_policy_open_claims"] = open_claims
            result["same_incident_date_claims"] = same_incident_claims
        return result

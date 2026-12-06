from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.repositories.claims import ClaimHistoryRepository
from app.workflow.agents import AgentExecutionError
from app.workflow.state import ClaimHistoryResult, ClaimState


class DatabaseClaimHistoryAgent:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def claim_history(self, state: ClaimState) -> ClaimHistoryResult:
        try:
            async with self._session_factory() as session:
                prior_claim_count = await ClaimHistoryRepository(session).count_for_customer(
                    state["customer_id"],
                    current_claim_id=state["claim_id"],
                )
        except SQLAlchemyError as error:
            raise AgentExecutionError(
                "claim_history_unavailable",
                "Customer claim history could not be retrieved.",
                retryable=True,
            ) from error
        return {
            "status": "succeeded",
            "prior_claim_count": prior_claim_count,
        }

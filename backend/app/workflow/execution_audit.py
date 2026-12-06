from typing import Any

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.repositories.workflow_audit import WorkflowAuditRepository


class AgentExecutionAuditWriter:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def __call__(self, entry: dict[str, Any]) -> None:
        try:
            async with self._session_factory() as session, session.begin():
                await WorkflowAuditRepository(session).record_agent_execution(entry)
        except SQLAlchemyError as error:
            raise RuntimeError(
                "Could not persist the workflow agent execution audit record."
            ) from error

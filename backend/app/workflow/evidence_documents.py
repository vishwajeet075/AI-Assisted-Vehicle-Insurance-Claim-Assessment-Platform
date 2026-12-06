from dataclasses import dataclass

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.evidence.storage import LocalEvidenceStorage
from app.repositories.claims import EvidenceRepository
from app.workflow.agents import AgentExecutionError
from app.workflow.state import ClaimState


@dataclass(frozen=True)
class EstimateDocument:
    evidence_id: int
    mime_type: str
    content: bytes


class ClaimEvidenceDocumentLoader:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        storage: LocalEvidenceStorage,
    ) -> None:
        self._session_factory = session_factory
        self._storage = storage

    async def load_document(self, state: ClaimState) -> EstimateDocument:
        document_ids = [
            item["evidence_id"]
            for item in state["evidence_refs"]
            if item["kind"] == "garage_estimate"
        ]
        if not document_ids:
            raise AgentExecutionError(
                "garage_estimate_required",
                "No garage estimate document is available for extraction.",
            )
        try:
            async with self._session_factory() as session:
                documents = await EvidenceRepository(session).list_documents(state["claim_id"])
                latest_estimate_id = document_ids[-1]
                document = next(
                    (
                        item
                        for item in documents
                        if item.id == latest_estimate_id
                        and item.document_type == "garage_estimate"
                    ),
                    None,
                )
                if document is None:
                    raise AgentExecutionError(
                        "evidence_unavailable",
                        "The referenced garage estimate could not be found.",
                    )
                content = await self._storage.read(document.object_key)
        except SQLAlchemyError as error:
            raise AgentExecutionError(
                "evidence_unavailable",
                "Garage estimate metadata could not be loaded.",
                retryable=True,
            ) from error
        except OSError as error:
            raise AgentExecutionError(
                "evidence_unavailable",
                "The garage estimate document could not be read.",
            ) from error

        return EstimateDocument(
            evidence_id=document.id,
            mime_type=document.mime_type,
            content=content,
        )

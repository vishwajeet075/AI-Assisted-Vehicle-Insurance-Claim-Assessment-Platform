from dataclasses import dataclass

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.evidence.storage import LocalEvidenceStorage
from app.repositories.claims import EvidenceRepository
from app.workflow.agents import AgentExecutionError
from app.workflow.state import ClaimState


@dataclass(frozen=True)
class EvidenceImage:
    evidence_id: int
    mime_type: str
    content: bytes


class ClaimEvidenceImageLoader:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        storage: LocalEvidenceStorage,
    ) -> None:
        self._session_factory = session_factory
        self._storage = storage

    async def load_images(self, state: ClaimState) -> list[EvidenceImage]:
        image_ids = [
            item["evidence_id"]
            for item in state["evidence_refs"]
            if item["kind"] == "image"
        ]
        if not image_ids:
            raise AgentExecutionError(
                "vehicle_image_required",
                "No vehicle images are available for damage assessment.",
            )

        try:
            async with self._session_factory() as session:
                records = await EvidenceRepository(session).list_images(state["claim_id"])
                images_by_id = {image.id: image for image in records}
                images: list[EvidenceImage] = []
                for evidence_id in image_ids:
                    image = images_by_id.get(evidence_id)
                    if image is None:
                        raise AgentExecutionError(
                            "evidence_unavailable",
                            "A referenced vehicle image could not be found.",
                        )
                    content = await self._storage.read(image.object_key)
                    images.append(
                        EvidenceImage(
                            evidence_id=image.id,
                            mime_type=image.mime_type,
                            content=content,
                        )
                    )
                return images
        except SQLAlchemyError as error:
            raise AgentExecutionError(
                "evidence_unavailable",
                "Vehicle image metadata could not be loaded.",
                retryable=True,
            ) from error
        except OSError as error:
            raise AgentExecutionError(
                "evidence_unavailable",
                "A referenced vehicle image could not be read.",
                retryable=False,
            ) from error

import asyncio
import os
from pathlib import Path, PurePosixPath
from uuid import uuid4

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import EvidenceBlob


def _validate_object_key(object_key: str) -> PurePosixPath:
    relative_path = PurePosixPath(object_key)
    if (
        relative_path.is_absolute()
        or "\\" in object_key
        or not relative_path.parts
        or any(part in {"", ".", ".."} for part in relative_path.parts)
    ):
        raise ValueError("Invalid evidence object key.")
    return relative_path


class LocalEvidenceStorage:
    def __init__(self, root: Path) -> None:
        self._root = root.resolve()

    async def store(self, claim_id: int, content: bytes, suffix: str) -> str:
        object_key = f"claims/{claim_id}/{uuid4().hex}{suffix}"
        path = self._path_for_key(object_key)
        await asyncio.to_thread(self._store_sync, path, content)
        return object_key

    async def store_policy_document(self, content: bytes, suffix: str) -> str:
        object_key = f"policies/{uuid4().hex}{suffix}"
        path = self._path_for_key(object_key)
        await asyncio.to_thread(self._store_sync, path, content)
        return object_key

    async def read(self, object_key: str) -> bytes:
        return await asyncio.to_thread(self._path_for_key(object_key).read_bytes)

    async def restore(self, object_key: str, content: bytes) -> None:
        path = self._path_for_key(object_key)
        await asyncio.to_thread(self._store_sync, path, content)

    async def delete(self, object_key: str) -> None:
        await asyncio.to_thread(self._path_for_key(object_key).unlink)

    def _path_for_key(self, object_key: str) -> Path:
        relative_path = _validate_object_key(object_key)
        path = self._root.joinpath(*relative_path.parts).resolve()
        if not path.is_relative_to(self._root):
            raise ValueError("Evidence object key is outside the storage root.")
        return path

    @staticmethod
    def _store_sync(path: Path, content: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
        try:
            with temporary_path.open("xb") as temporary_file:
                temporary_file.write(content)
                temporary_file.flush()
                os.fsync(temporary_file.fileno())
            os.replace(temporary_path, path)
        except OSError:
            temporary_path.unlink(missing_ok=True)
            raise


class DatabaseEvidenceStorage:
    """Stores evidence bytes in MySQL (LONGBLOB) so uploads survive ephemeral container restarts."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        fallback_local: LocalEvidenceStorage | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._fallback_local = fallback_local

    async def store(self, claim_id: int, content: bytes, suffix: str) -> str:
        object_key = f"claims/{claim_id}/{uuid4().hex}{suffix}"
        await self.restore(object_key, content)
        return object_key

    async def store_policy_document(self, content: bytes, suffix: str) -> str:
        object_key = f"policies/{uuid4().hex}{suffix}"
        await self.restore(object_key, content)
        return object_key

    async def read(self, object_key: str) -> bytes:
        _validate_object_key(object_key)
        async with self._session_factory() as session:
            content = await session.scalar(
                select(EvidenceBlob.content).where(EvidenceBlob.object_key == object_key)
            )
            if content is not None:
                return bytes(content)
        if self._fallback_local is not None:
            return await self._fallback_local.read(object_key)
        raise FileNotFoundError(f"Evidence blob not found: {object_key}")

    async def restore(self, object_key: str, content: bytes) -> None:
        _validate_object_key(object_key)
        async with self._session_factory() as session:
            existing = await session.get(EvidenceBlob, object_key)
            if existing is None:
                session.add(EvidenceBlob(object_key=object_key, content=content))
            else:
                existing.content = content
            await session.commit()

    async def delete(self, object_key: str) -> None:
        _validate_object_key(object_key)
        async with self._session_factory() as session:
            await session.execute(
                delete(EvidenceBlob).where(EvidenceBlob.object_key == object_key)
            )
            await session.commit()
        if self._fallback_local is not None:
            try:
                await self._fallback_local.delete(object_key)
            except FileNotFoundError:
                pass

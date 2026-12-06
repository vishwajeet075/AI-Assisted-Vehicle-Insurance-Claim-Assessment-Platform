import asyncio

import pytest

from app.evidence.storage import LocalEvidenceStorage
from app.evidence.validation import (
    EvidenceTooLargeError,
    UnsupportedEvidenceError,
    validate_evidence,
)


def test_evidence_validation_checks_content_type_extension_and_size() -> None:
    jpeg = b"\xff\xd8\xffsynthetic"
    validated = validate_evidence(
        filename="damage.JPG",
        declared_mime_type="image/jpeg",
        content=jpeg,
        allowed_mime_types={"image/jpeg"},
        max_size_bytes=100,
    )
    assert validated.mime_type == "image/jpeg"
    assert validated.suffix == ".jpg"
    assert validated.size_bytes == len(jpeg)

    with pytest.raises(UnsupportedEvidenceError, match="extension"):
        validate_evidence(
            filename="damage.png",
            declared_mime_type="image/jpeg",
            content=jpeg,
            allowed_mime_types={"image/jpeg"},
            max_size_bytes=100,
        )

    with pytest.raises(UnsupportedEvidenceError, match="content type"):
        validate_evidence(
            filename="damage.jpg",
            declared_mime_type="image/png",
            content=jpeg,
            allowed_mime_types={"image/jpeg"},
            max_size_bytes=100,
        )

    with pytest.raises(EvidenceTooLargeError):
        validate_evidence(
            filename="damage.jpg",
            declared_mime_type="image/jpeg",
            content=jpeg,
            allowed_mime_types={"image/jpeg"},
            max_size_bytes=2,
        )


def test_local_evidence_storage_round_trip_and_path_traversal_protection(tmp_path) -> None:
    async def exercise() -> None:
        storage = LocalEvidenceStorage(tmp_path)
        key = await storage.store(42, b"evidence-bytes", ".jpg")
        assert await storage.read(key) == b"evidence-bytes"
        await storage.delete(key)
        with pytest.raises(FileNotFoundError):
            await storage.read(key)
        with pytest.raises(ValueError, match="Invalid evidence object key"):
            await storage.read("../outside.jpg")

    asyncio.run(exercise())

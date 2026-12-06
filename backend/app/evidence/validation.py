from dataclasses import dataclass
from pathlib import PurePath


class EvidenceValidationError(Exception):
    pass


class EvidenceTooLargeError(EvidenceValidationError):
    pass


class EmptyEvidenceError(EvidenceValidationError):
    pass


class UnsupportedEvidenceError(EvidenceValidationError):
    pass


@dataclass(frozen=True)
class ValidatedEvidence:
    content: bytes
    mime_type: str
    suffix: str

    @property
    def size_bytes(self) -> int:
        return len(self.content)


MAX_IMAGE_SIZE_BYTES = 10 * 1024 * 1024
MAX_DOCUMENT_SIZE_BYTES = 20 * 1024 * 1024

_SIGNATURES = {
    "image/jpeg": (".jpg", ".jpeg"),
    "image/png": (".png",),
    "image/webp": (".webp",),
    "application/pdf": (".pdf",),
}


def validate_evidence(
    *,
    filename: str | None,
    declared_mime_type: str | None,
    content: bytes,
    allowed_mime_types: set[str],
    max_size_bytes: int,
) -> ValidatedEvidence:
    if not content:
        raise EmptyEvidenceError("The uploaded file is empty.")
    if len(content) > max_size_bytes:
        raise EvidenceTooLargeError(
            f"The uploaded file exceeds the {max_size_bytes // (1024 * 1024)} MB limit."
        )

    detected_mime_type = _detect_mime_type(content)
    if detected_mime_type not in allowed_mime_types:
        raise UnsupportedEvidenceError("The file content is not an allowed evidence type.")

    extension = PurePath(filename or "").suffix.lower()
    if extension not in _SIGNATURES[detected_mime_type]:
        raise UnsupportedEvidenceError("The file extension does not match its content.")

    declared_type = (declared_mime_type or "").split(";", maxsplit=1)[0].strip().lower()
    if declared_type and declared_type not in {detected_mime_type, "application/octet-stream"}:
        raise UnsupportedEvidenceError("The declared content type does not match the file content.")

    suffix = ".jpg" if detected_mime_type == "image/jpeg" else extension
    return ValidatedEvidence(content, detected_mime_type, suffix)


def _detect_mime_type(content: bytes) -> str | None:
    if content.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return "image/webp"
    if content.startswith(b"%PDF-"):
        return "application/pdf"
    return None

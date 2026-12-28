from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel


class DocumentType(StrEnum):
    GARAGE_ESTIMATE = "garage_estimate"
    OTHER = "other"


class ImageEvidenceResponse(BaseModel):
    id: int
    mime_type: str
    sha256: str
    size_bytes: int
    quality_status: str
    forensics_metadata: dict[str, Any] | None = None
    created_at: datetime


class DocumentEvidenceResponse(BaseModel):
    id: int
    document_type: DocumentType
    mime_type: str
    sha256: str
    size_bytes: int
    parse_status: str
    forensics_metadata: dict[str, Any] | None = None
    created_at: datetime


class ClaimEvidenceResponse(BaseModel):
    images: list[ImageEvidenceResponse]
    documents: list[DocumentEvidenceResponse]

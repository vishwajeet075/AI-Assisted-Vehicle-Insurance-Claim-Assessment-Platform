from app.core.config import get_settings
from app.evidence.storage import LocalEvidenceStorage


def get_evidence_storage() -> LocalEvidenceStorage:
    return LocalEvidenceStorage(get_settings().evidence_storage_path)

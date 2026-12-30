from app.core.config import get_settings
from app.db.session import get_session_factory
from app.evidence.storage import DatabaseEvidenceStorage, LocalEvidenceStorage


def get_evidence_storage() -> DatabaseEvidenceStorage | LocalEvidenceStorage:
    settings = get_settings()
    local_storage = LocalEvidenceStorage(settings.evidence_storage_path)
    if settings.database_url is None:
        return local_storage
    return DatabaseEvidenceStorage(get_session_factory(), fallback_local=local_storage)

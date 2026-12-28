import pytest

from app.core.config import get_settings


@pytest.fixture(autouse=True)
def isolate_insurer_env(monkeypatch: pytest.MonkeyPatch):
    """Keep existing unit tests isolated from local .env insurer gateway settings."""
    monkeypatch.setenv("APP_STRICT_POLICY_VERIFICATION", "false")
    monkeypatch.setenv("APP_INSURER_API_BASE_URL", "")
    monkeypatch.delenv("APP_INSURER_API_KEY", raising=False)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()

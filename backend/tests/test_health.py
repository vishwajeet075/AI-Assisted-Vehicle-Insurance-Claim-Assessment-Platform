import asyncio

import httpx

from app.main import create_app


def test_health_endpoint_returns_ok() -> None:
    async def get_health() -> httpx.Response:
        transport = httpx.ASGITransport(app=create_app())
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://test",
        ) as client:
            return await client.get("/health")

    response = asyncio.run(get_health())

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_readiness_requires_database_configuration(monkeypatch) -> None:
    from app.core.config import Settings

    monkeypatch.delenv("APP_DATABASE_URL", raising=False)
    monkeypatch.setattr("app.api.health.get_settings", lambda: Settings(_env_file=None))

    async def get_readiness() -> httpx.Response:
        transport = httpx.ASGITransport(app=create_app())
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://test",
        ) as client:
            return await client.get("/health/ready")

    response = asyncio.run(get_readiness())

    assert response.status_code == 503
    assert response.json()["detail"] == "Database is not configured."

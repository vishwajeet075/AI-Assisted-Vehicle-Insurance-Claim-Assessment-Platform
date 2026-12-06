import asyncio

import httpx

from app.core.config import get_settings
from app.main import create_app


def test_cors_preflight_allows_configured_angular_origin(monkeypatch) -> None:
    monkeypatch.setenv("APP_CORS_ALLOWED_ORIGINS", "http://localhost:4200")
    get_settings.cache_clear()

    async def exercise() -> None:
        application = create_app()
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=application),
            base_url="http://test",
        ) as client:
            response = await client.options(
                "/claims/1/images",
                headers={
                    "Origin": "http://localhost:4200",
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "authorization,content-type",
                },
            )
            dynamic_localhost_port = await client.options(
                "/claims/1/images",
                headers={
                    "Origin": "http://localhost:55111",
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "authorization,content-type",
                },
            )
            rejected = await client.options(
                "/claims/1/images",
                headers={
                    "Origin": "https://untrusted.example",
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "authorization,content-type",
                },
            )
        assert response.status_code == 200
        assert response.headers["access-control-allow-origin"] == "http://localhost:4200"
        assert response.headers["access-control-allow-credentials"] == "true"
        assert dynamic_localhost_port.status_code == 200
        assert (
            dynamic_localhost_port.headers["access-control-allow-origin"]
            == "http://localhost:55111"
        )
        assert rejected.status_code == 400
        assert "access-control-allow-origin" not in rejected.headers

    try:
        asyncio.run(exercise())
    finally:
        get_settings.cache_clear()

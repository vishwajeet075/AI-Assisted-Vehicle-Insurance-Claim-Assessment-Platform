import ssl
from collections.abc import AsyncIterator
from functools import lru_cache
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import Settings, get_settings


def build_mysql_ssl_context(
    *,
    ssl_enabled: bool,
    ssl_ca: str | None = None,
) -> ssl.SSLContext | None:
    """Build an SSLContext for managed MySQL providers (e.g. Aiven) when SSL is enabled."""
    if not ssl_enabled and not ssl_ca:
        return None
    if ssl_ca and ssl_ca.strip():
        ca_value = ssl_ca.strip()
        if "-----BEGIN CERTIFICATE-----" in ca_value:
            return ssl.create_default_context(cadata=ca_value.replace("\\n", "\n"))
        return ssl.create_default_context(cafile=ca_value)
    # Matches MySQL ssl-mode=REQUIRED: encrypts transport without requiring a local CA bundle.
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def prepare_mysql_connection(
    database_url: str,
    settings: Settings | None = None,
) -> tuple[str, ssl.SSLContext | None]:
    """Strip unsupported ssl-mode query params and return (clean_url, ssl_context)."""
    cfg = settings or get_settings()
    parts = urlsplit(database_url)
    query_pairs = parse_qsl(parts.query, keep_blank_values=True)
    ssl_mode_requested = False
    filtered_pairs: list[tuple[str, str]] = []
    for key, value in query_pairs:
        if key.lower() in {"ssl-mode", "ssl_mode"}:
            ssl_mode_requested = value.strip().upper() not in {"", "DISABLED", "OFF", "FALSE"}
            continue
        filtered_pairs.append((key, value))
    clean_url = urlunsplit(parts._replace(query=urlencode(filtered_pairs)))
    ssl_context = build_mysql_ssl_context(
        ssl_enabled=cfg.database_ssl or ssl_mode_requested,
        ssl_ca=cfg.database_ssl_ca,
    )
    return clean_url, ssl_context


def get_database_url() -> str:
    settings = get_settings()
    if settings.database_url is None:
        raise RuntimeError(
            "APP_DATABASE_URL is not configured. Copy .env.example to .env and set the local "
            "MySQL connection URL."
        )
    return settings.database_url.get_secret_value()


@lru_cache
def get_engine() -> AsyncEngine:
    clean_url, ssl_context = prepare_mysql_connection(get_database_url())
    connect_args = {"ssl": ssl_context} if ssl_context is not None else {}
    return create_async_engine(clean_url, pool_pre_ping=True, connect_args=connect_args)


@lru_cache
def get_session_factory() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(get_engine(), expire_on_commit=False)


async def get_db_session() -> AsyncIterator[AsyncSession]:
    try:
        session_factory = get_session_factory()
    except RuntimeError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is not configured.",
        ) from error

    async with session_factory() as session:
        yield session


async def dispose_database_engine() -> None:
    if get_engine.cache_info().currsize:
        await get_engine().dispose()
    get_session_factory.cache_clear()
    get_engine.cache_clear()

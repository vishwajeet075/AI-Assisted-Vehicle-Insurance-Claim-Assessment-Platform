from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from asyncmy import connect
from langgraph.checkpoint.mysql.asyncmy import AsyncMySaver
from sqlalchemy.engine import make_url

from app.db.session import prepare_mysql_connection


@asynccontextmanager
async def open_mysql_checkpointer(database_url: str) -> AsyncIterator[AsyncMySaver]:
    clean_url, ssl_context = prepare_mysql_connection(database_url)
    url = make_url(clean_url)
    if url.drivername != "mysql+asyncmy":
        raise ValueError("The LangGraph checkpointer requires a mysql+asyncmy database URL.")
    if url.database is None:
        raise ValueError("The LangGraph checkpointer database name is missing.")

    connect_kwargs: dict[str, object] = {
        "host": url.host or "localhost",
        "port": url.port or 3306,
        "user": url.username,
        "password": url.password or "",
        "db": url.database,
        "charset": "utf8mb4",
        "autocommit": True,
    }
    if ssl_context is not None:
        connect_kwargs["ssl"] = ssl_context

    async with connect(**connect_kwargs) as connection:
        checkpointer = AsyncMySaver(connection)
        await checkpointer.setup()
        yield checkpointer

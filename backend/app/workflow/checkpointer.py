from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from asyncmy import connect
from langgraph.checkpoint.mysql.asyncmy import AsyncMySaver
from sqlalchemy.engine import make_url


@asynccontextmanager
async def open_mysql_checkpointer(database_url: str) -> AsyncIterator[AsyncMySaver]:
    url = make_url(database_url)
    if url.drivername != "mysql+asyncmy":
        raise ValueError("The LangGraph checkpointer requires a mysql+asyncmy database URL.")
    if url.database is None:
        raise ValueError("The LangGraph checkpointer database name is missing.")

    async with connect(
        host=url.host or "localhost",
        port=url.port or 3306,
        user=url.username,
        password=url.password or "",
        db=url.database,
        charset="utf8mb4",
        autocommit=True,
    ) as connection:
        checkpointer = AsyncMySaver(connection)
        await checkpointer.setup()
        yield checkpointer

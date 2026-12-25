"""Open the database for one program run: tables plus the LangGraph checkpointer.

- One DATABASE_URL gives both URL forms: SQLAlchemy uses postgresql+psycopg://,
  LangGraph's psycopg pool uses postgresql://. The URL is never printed.
- Neon sleeps when idle and drops connections. The pool checks each connection
  before use and reconnects; SQLAlchemy uses pool_pre_ping (see db.py).
- Windows: async psycopg can't use the default Proactor event loop, so
  run_async() uses the selector loop there.
- No DATABASE_URL: an in-memory store and saver, so the run works but can't
  be resumed after the program stops.
"""

from __future__ import annotations

import asyncio
import logging
import sys
from collections.abc import AsyncIterator, Coroutine
from contextlib import asynccontextmanager
from typing import Any, TypeVar

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver

from resolute.db import DatabaseError, Store, database_urls

T = TypeVar("T")

# psycopg_pool logs connection failures, and libpq messages can name the host. Keep them quiet.
logging.getLogger("psycopg.pool").setLevel(logging.CRITICAL)


def run_async(coro: Coroutine[Any, Any, T]) -> T:
    if sys.platform == "win32":
        return asyncio.run(coro, loop_factory=asyncio.SelectorEventLoop)
    return asyncio.run(coro)


@asynccontextmanager
async def open_persistence(database_url: str, *, application_name: str = "resolute",
                           ) -> AsyncIterator[tuple[Store, BaseCheckpointSaver, bool]]:
    """Yield (store, checkpointer, saved). `saved` is False when runs live in memory only."""
    if not database_url.strip():
        store = Store.in_memory()
        try:
            yield store, InMemorySaver(), False
        finally:
            store.close()
        return

    from psycopg.rows import dict_row
    from psycopg_pool import AsyncConnectionPool
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

    sqlalchemy_url, conninfo = database_urls(database_url)
    store = Store.connect(sqlalchemy_url, application_name=application_name)
    pool = AsyncConnectionPool(
        conninfo, open=False, min_size=1, max_size=4, name="resolute-checkpoints",
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row,
                "connect_timeout": 15, "application_name": application_name},
        check=AsyncConnectionPool.check_connection,  # reconnect if Neon dropped it while asleep
        max_idle=240, reconnect_timeout=60,
    )
    try:
        await pool.open(wait=True, timeout=30)
        saver = AsyncPostgresSaver(pool)
        await saver.setup()
    except Exception as exc:  # never show the driver's message: it can name the host
        await pool.close()
        store.close()
        raise DatabaseError(f"Can't open the checkpoint database ({type(exc).__name__}). Check "
                            "DATABASE_URL and that the database is awake. The URL is not shown.") from None
    try:
        yield store, saver, True
    finally:
        await pool.close()
        store.close()

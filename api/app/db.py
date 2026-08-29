"""Database engine and session wiring.

One async engine per process, created lazily so that importing this module does
not require a reachable database. Sessions are handed to request handlers through
a FastAPI dependency and are closed when the request ends.
"""

from collections.abc import AsyncIterator
from functools import lru_cache

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.config import get_settings


@lru_cache
def get_engine() -> AsyncEngine:
    settings = get_settings()
    return create_async_engine(
        str(settings.database_url),
        # Modest pool: the API is I/O bound on GitHub, not on Postgres, and a
        # student laptop running Postgres alongside everything else should not be
        # asked for a large connection budget.
        pool_size=5,
        max_overflow=5,
        pool_pre_ping=True,
        echo=False,
    )


@lru_cache
def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(get_engine(), expire_on_commit=False)


async def get_session() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency yielding a session scoped to one request."""
    async with get_sessionmaker()() as session:
        yield session


async def dispose_engine() -> None:
    """Close pooled connections and drop the cached engine.

    Tests change DATABASE_URL between cases; without this they would keep talking
    to whichever database the first test happened to open. Disposal has to be
    awaited rather than merely dropping the cache reference — an async engine
    garbage-collected with live connections leaves psycopg to close them from a
    deallocator, which surfaces as an unraisable exception at interpreter exit.

    Also registered as the application's shutdown hook.
    """
    if get_engine.cache_info().currsize:
        await get_engine().dispose()
    get_engine.cache_clear()
    get_sessionmaker.cache_clear()

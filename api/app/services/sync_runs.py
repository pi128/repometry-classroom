"""Bookkeeping for a sync, and the lock that stops two of them overlapping.

The lock is a **session-level** Postgres advisory lock held on its own
connection, not a transaction-level one. A sync commits as it goes -- so that a
run interrupted halfway leaves the rows it already wrote -- and a transaction
lock would be released at the first of those commits, which is precisely when it
is still needed.

The lock key is two integers rather than one. This database is shared with other
projects on the same machine, and advisory locks live in a single per-database
namespace with no ownership: a bare `repository_id` would collide with any other
application that happened to lock the same number.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy import desc, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.models import Repository, SyncRun

log = structlog.get_logger(__name__)

#: Namespace for this application's advisory locks. Arbitrary but ours.
LOCK_NAMESPACE = 2926


@asynccontextmanager
async def repository_lock(engine: AsyncEngine, repository_id: int) -> AsyncIterator[bool]:
    """Hold an exclusive lock on one repository's sync, or report it is taken.

    Yields False rather than waiting. A scheduled run arriving while a manual one
    is in progress should step aside and try again on its next tick, not queue up
    behind it and then do redundant work.
    """
    async with engine.connect() as connection:
        acquired = await connection.scalar(
            text("SELECT pg_try_advisory_lock(:ns, :id)"),
            {"ns": LOCK_NAMESPACE, "id": repository_id},
        )
        try:
            yield bool(acquired)
        finally:
            if acquired:
                await connection.execute(
                    text("SELECT pg_advisory_unlock(:ns, :id)"),
                    {"ns": LOCK_NAMESPACE, "id": repository_id},
                )


async def start_run(session: AsyncSession, *, repository_id: int, trigger: str) -> SyncRun:
    run = SyncRun(repository_id=repository_id, trigger=trigger, status="running")
    session.add(run)
    await session.flush()
    return run


async def finish_run(
    session: AsyncSession,
    run: SyncRun,
    *,
    status: str,
    stats: dict[str, Any] | None = None,
    error: str | None = None,
) -> None:
    """Close out a run, and advance the repository's freshness only on success.

    `repositories.last_synced_at` is what the dashboard shows as "last synced".
    Setting it after a failed run would present a partial read as current data,
    which is the one thing a staleness indicator must never do.
    """
    run.status = status
    run.finished_at = datetime.now(UTC)
    run.stats_json = stats or {}
    run.error = error

    if status == "succeeded":
        repository = await session.get(Repository, run.repository_id)
        if repository is not None:
            repository.last_synced_at = run.finished_at

    await session.flush()


async def recent_runs(
    session: AsyncSession, repository_id: int, *, limit: int = 10
) -> list[SyncRun]:
    """Most recent first, with the row id breaking ties.

    `started_at` alone is not enough. It defaults to Postgres `now()`, which is
    the *transaction* start time rather than the statement's -- so two runs
    recorded inside one transaction carry the identical timestamp and "the latest
    run" becomes whichever the planner happened to return. The id is monotonic
    and settles it.
    """
    result = await session.scalars(
        select(SyncRun)
        .where(SyncRun.repository_id == repository_id)
        .order_by(desc(SyncRun.started_at), desc(SyncRun.id))
        .limit(limit)
    )
    return list(result)

"""Periodic sync.

APScheduler in-process, which is the reason `docs/architecture.md` pins the API
to a single worker: two workers would each start a scheduler and run the same
sync concurrently. The advisory lock in `services/sync_runs.py` makes that
survivable rather than corrupting, but it would still be two processes doing one
job's work. The upgrade path is Celery, and it is documented rather than built.

The job function is deliberately separate from the scheduler that calls it, so it
can be tested by calling it.
"""

from datetime import UTC, datetime

import structlog
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.auth.revocation import NoUsableTokenError, resolve_token, revoke_local_access
from app.config import Settings, get_settings
from app.github.budget import REST
from app.github.deps import get_budget_registry
from app.github.errors import GithubError, TokenRevokedError
from app.models import Repository, User
from app.services.sync import SyncSkippedError, run_sync

log = structlog.get_logger(__name__)


async def sync_due_repositories(
    *,
    sessionmaker: async_sessionmaker[AsyncSession],
    engine: AsyncEngine,
    http: object,
    trigger: str = "scheduled",
    settings: Settings | None = None,
) -> int:
    """Sync every repository that has someone to sync it as. Returns how many ran.

    Each repository is attempted independently. One failing -- a revoked token, a
    repository gone private, GitHub having a bad minute -- must not stop the rest,
    because the alternative is that a single broken entry silently freezes
    everyone else's data.
    """
    settings = settings or get_settings()
    ran = 0
    async with sessionmaker() as session:
        repositories = list(
            await session.scalars(
                select(Repository).where(Repository.added_by_user_id.is_not(None))
            )
        )

    for repository in repositories:
        if await sync_one_repository(
            repository.id,
            sessionmaker=sessionmaker,
            engine=engine,
            http=http,
            trigger=trigger,
            settings=settings,
        ):
            ran += 1

    return ran


async def sync_one_repository(
    repository_id: int,
    *,
    sessionmaker: async_sessionmaker[AsyncSession],
    engine: AsyncEngine,
    http: object,
    trigger: str,
    settings: Settings | None = None,
) -> bool:
    """Sync one repository as whoever added it, in a session of its own.

    Shared by the scheduled job and by adding a repository, which syncs it at
    once so nobody has to press a button to see data. Returns True if a sync
    ran. Never raises for GitHub trouble: a run that fails is recorded as
    failed, and the next scheduled tick tries again.
    """
    settings = settings or get_settings()
    async with sessionmaker() as session:
        fresh = await session.get(Repository, repository_id)
        if fresh is None or fresh.added_by_user_id is None:
            return False

        user = await session.get(User, fresh.added_by_user_id)
        if user is None:
            return False

        try:
            token = await resolve_token(session, user, settings=settings)
        except NoUsableTokenError as exc:
            log.info(
                "sync_skipped_no_token",
                repository=f"{fresh.owner}/{fresh.name}",
                user_id=user.id,
                reason=str(exc),
            )
            await session.commit()
            return False

        budget = get_budget_registry().for_user(user.id)
        if not budget.may_spend(REST, interactive=False):
            # Checked before starting so that a run blocked by the floor is
            # not recorded as a failure. It is not one: the budget refills,
            # and the next tick picks it up.
            log.info(
                "sync_skipped_budget",
                repository=f"{fresh.owner}/{fresh.name}",
                pause_seconds=round(budget.pause_seconds(REST)),
            )
            return False

        try:
            await run_sync(
                session=session,
                engine=engine,
                http=http,  # type: ignore[arg-type]
                token=token,
                budget=budget,
                repository=fresh,
                trigger=trigger,
                max_pages=settings.sync_max_pages,
            )
        except SyncSkippedError:
            return False
        except TokenRevokedError:
            # GitHub withdrew the authorization: end this user's sessions so the
            # next page load asks them to sign in, instead of failing every hour.
            await revoke_local_access(session, user, reason="github_401")
            return False
        except GithubError as exc:
            log.warning(
                "scheduled_sync_failed",
                repository=f"{fresh.owner}/{fresh.name}",
                trigger=trigger,
                error=str(exc),
            )
            return False
        except Exception:
            # One repository crashing must not stop the others. Cancellation
            # inherits BaseException and still reaches the scheduler. Keep the
            # label from before the rollback, which may expire `fresh`.
            label = f"{fresh.owner}/{fresh.name}"
            await session.rollback()
            log.exception("scheduled_sync_crashed", repository=label, trigger=trigger)
            return False
        return True


def build_scheduler(
    *,
    settings: Settings,
    sessionmaker: async_sessionmaker[AsyncSession],
    engine: AsyncEngine,
    http: object,
) -> AsyncIOScheduler:
    scheduler = AsyncIOScheduler(timezone="UTC")
    scheduler.add_job(
        sync_due_repositories,
        "interval",
        minutes=settings.sync_interval_minutes,
        kwargs={
            "sessionmaker": sessionmaker,
            "engine": engine,
            "http": http,
            "settings": settings,
        },
        id="sync_due_repositories",
        # First run at startup, not one interval later. Otherwise every restart
        # leaves the data an hour stale before anything refreshes it.
        next_run_time=datetime.now(UTC),
        # If a run overruns the interval, skip the missed tick rather than
        # stacking. The advisory lock would refuse the duplicate anyway; not
        # queueing it means no pile-up to work through afterwards.
        coalesce=True,
        max_instances=1,
        misfire_grace_time=None,
    )
    return scheduler

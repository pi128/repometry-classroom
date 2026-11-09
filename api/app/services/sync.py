"""Running a sync.

One resource is synced today -- the repository's own metadata -- and it is a real
one rather than a stand-in: it refreshes the default branch and visibility through
a conditional request, so the second run of an unchanged repository costs nothing
and says so. Pull requests, issues, and commits are added to the same pipeline as
further resources, and so are the repository snapshot resources (languages and
contributors), which are replaced wholesale rather than synced by cursor. They
inherit the lock, the run row, the cursor handling, and the statistics without
changing any of it.

Every run is bracketed by a lock and a `sync_runs` row, so that "what happened
last time" is a query rather than a guess, and a failure is a row with an error
in it rather than a log line somebody has to still have.
"""

from copy import deepcopy
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.github.cache import EtagStore
from app.github.errors import GithubError, RateLimitExceededError
from app.github.graphql import GraphqlClient
from app.github.rest import RestFetcher
from app.models import Repository, SyncCursor, SyncRun
from app.services.commits import sync_commits
from app.services.issues import sync_issues
from app.services.pull_requests import sync_pull_requests
from app.services.repositories import fetch_verified_metadata, parse_facts, upsert_repository
from app.services.snapshot import sync_contributors, sync_languages
from app.services.sync_runs import finish_run, repository_lock, start_run

log = structlog.get_logger(__name__)

#: How far the watermark is rewound before each incremental read.
#:
#: A pull request updated while the previous run was in flight can be written to
#: GitHub after we passed its position in the ordering but before the run
#: finished, so a watermark set to exactly where we stopped would step over it
#: and nothing would ever come back for it. Overlapping is safe because every
#: write is an upsert on the node ID: re-reading a record rewrites the same row.
WATERMARK_OVERLAP = timedelta(minutes=5)


@dataclass
class SyncStats:
    """What a run did, recorded so the claim can be checked rather than asserted."""

    requests: int = 0
    not_modified: int = 0
    resources: dict[str, Any] = field(default_factory=dict)
    truncated: list[str] = field(default_factory=list)
    continuations: dict[str, Any] = field(default_factory=dict)

    @property
    def cache_hit_rate(self) -> float:
        return self.not_modified / self.requests if self.requests else 0.0

    def as_json(self) -> dict[str, Any]:
        return {
            "requests": self.requests,
            "not_modified": self.not_modified,
            "cache_hit_rate": round(self.cache_hit_rate, 3),
            "resources": self.resources,
            "truncated": self.truncated,
            "continuations": self.continuations,
        }


class SyncSkippedError(RuntimeError):
    """Another run holds the lock. Not a failure -- there is nothing to record."""


async def sync_repository_metadata(
    session: AsyncSession,
    fetcher: RestFetcher,
    repository: Repository,
    stats: SyncStats,
) -> None:
    """Refresh the repository's own facts.

    Cheap, conditional, and the thing every other resource depends on: pull
    requests are read from the default branch this reports, so syncing them
    against a stale branch name would quietly read the wrong history.
    """
    result = await fetch_verified_metadata(session, fetcher, repository)
    stats.requests += 1

    if result.not_modified:
        stats.not_modified += 1
        stats.resources["repository"] = {"changed": False}
        return

    facts = parse_facts(result.payload)
    if facts.node_id != repository.github_node_id:
        raise GithubError("GitHub repository identity changed at the stored owner/name")
    await upsert_repository(session, facts, added_by=repository.added_by_user_id)
    stats.resources["repository"] = {"changed": True}


async def read_cursor(session: AsyncSession, repository_id: int, resource: str) -> datetime | None:
    """The last watermark for a resource, already rewound by the overlap."""
    watermark = await session.scalar(
        select(SyncCursor.watermark_at).where(
            SyncCursor.repository_id == repository_id, SyncCursor.resource == resource
        )
    )
    return watermark - WATERMARK_OVERLAP if watermark else None


async def touch_cursor(
    session: AsyncSession, repository_id: int, resource: str, watermark: datetime
) -> None:
    """Advance a resource's watermark. Only ever called by a successful run."""
    from sqlalchemy.dialects.postgresql import insert

    await session.execute(
        insert(SyncCursor)
        .values(repository_id=repository_id, resource=resource, watermark_at=watermark)
        .on_conflict_do_update(
            index_elements=[SyncCursor.repository_id, SyncCursor.resource],
            set_={"watermark_at": watermark},
        )
    )


async def run_sync(
    *,
    session: AsyncSession,
    engine: AsyncEngine,
    http: httpx.AsyncClient,
    token: str,
    budget: Any,
    repository: Repository,
    trigger: str,
    max_pages: int = 50,
) -> dict[str, Any]:
    """Sync one repository, start to finish.

    Raises SyncSkippedError when another run already holds the lock.
    """
    async with repository_lock(engine, repository.id) as acquired:
        if not acquired:
            log.info(
                "sync_skipped_locked",
                repository=f"{repository.owner}/{repository.name}",
                trigger=trigger,
            )
            raise SyncSkippedError(f"a sync of {repository.owner}/{repository.name} is running")

        previous = await session.scalar(
            select(SyncRun.stats_json)
            .where(SyncRun.repository_id == repository.id, SyncRun.status != "running")
            .order_by(SyncRun.id.desc())
            .limit(1)
        )
        progress = dict((previous or {}).get("continuations", {}))
        run = await start_run(session, repository_id=repository.id, trigger=trigger)
        await session.commit()

        fetcher = RestFetcher(
            http=http,
            token=token,
            budget=budget,
            store=EtagStore(session, repository.id),
        )
        stats = SyncStats(continuations=deepcopy(progress))

        gql = GraphqlClient(http=http, token=token, budget=budget)

        try:
            await sync_repository_metadata(session, fetcher, repository, stats)
            await touch_cursor(session, repository.id, "repository", datetime.now(UTC))

            languages = await sync_languages(session, fetcher, repository)
            stats.resources["languages"] = languages.as_json()
            stats.requests += languages.requests
            stats.not_modified += languages.not_modified

            contributors = await sync_contributors(
                session, fetcher, repository, max_pages=max_pages
            )
            stats.resources["contributors"] = contributors.as_json()
            stats.requests += contributors.requests
            stats.not_modified += contributors.not_modified
            stats.truncated.extend(contributors.truncated)

            async def frontier(resource: str) -> tuple[datetime | None, str | None]:
                pending = stats.continuations.get(resource)
                if pending:
                    return (
                        datetime.fromisoformat(pending["since"]) if pending["since"] else None,
                        pending["next"],
                    )
                return await read_cursor(session, repository.id, resource), None

            async def checkpoint(
                resource: str,
                since: datetime | None,
                next_page: str | None,
                newest: datetime | None,
            ) -> None:
                pending = stats.continuations.get(resource, {})
                high = datetime.fromisoformat(pending["high"]) if pending.get("high") else None
                high = max(high, newest) if high and newest else high or newest
                if next_page:
                    stats.continuations[resource] = {
                        "next": next_page,
                        "since": since.isoformat() if since else None,
                        "high": high.isoformat() if high else None,
                    }
                else:
                    stats.continuations.pop(resource, None)
                    if high is not None:
                        await touch_cursor(session, repository.id, resource, high)

            since, continuation = await frontier("pull_requests")
            pull_requests = await sync_pull_requests(
                session,
                gql,
                repository,
                since=since,
                max_pages=max_pages,
                continuation=continuation,
            )
            stats.resources["pull_requests"] = pull_requests.as_json()
            stats.truncated.extend(pull_requests.truncated)
            await checkpoint(
                "pull_requests", since, pull_requests.continuation, pull_requests.newest_updated_at
            )

            since, continuation = await frontier("issues")
            issues = await sync_issues(
                session,
                fetcher,
                repository,
                since=since,
                continuation=continuation,
                max_pages=max_pages,
            )
            stats.resources["issues"] = issues.as_json()
            stats.requests += issues.requests
            stats.not_modified += issues.not_modified
            stats.truncated.extend(issues.truncated)
            await checkpoint("issues", since, issues.continuation, issues.newest_updated_at)

            since, continuation = await frontier("commits")
            commits = await sync_commits(
                session,
                fetcher,
                repository,
                since=since,
                continuation=continuation,
                max_pages=max_pages,
            )
            stats.resources["commits"] = commits.as_json()
            stats.requests += commits.requests
            stats.not_modified += commits.not_modified
            stats.truncated.extend(commits.truncated)
            await checkpoint("commits", since, commits.continuation, commits.newest_committed_at)
        except (GithubError, RateLimitExceededError) as exc:
            # The cursor is deliberately not advanced. A failed run that moved
            # the watermark would skip everything between the last success and
            # the failure, and nothing would ever go back for it.
            await finish_run(session, run, status="failed", stats=stats.as_json(), error=str(exc))
            await session.commit()
            log.warning(
                "sync_failed",
                repository=f"{repository.owner}/{repository.name}",
                error=str(exc),
            )
            raise
        except Exception as exc:
            # Anything else -- a database error, a bug -- still has to end the
            # run. Uncaught, it left the row `running` for good, and the page
            # showed a sync that never finished. The session may be unusable
            # after a database error, so roll it back before recording.
            label = f"{repository.owner}/{repository.name}"
            await session.rollback()
            stats.continuations = progress
            # Rollback expires every loaded row; reload the run explicitly, since
            # an implicit lazy load is not allowed under asyncio.
            await session.refresh(run)
            await finish_run(
                session,
                run,
                status="failed",
                stats=stats.as_json(),
                error=f"Unexpected error: {exc.__class__.__name__}: {exc}",
            )
            await session.commit()
            log.exception("sync_crashed", repository=label)
            raise

        await finish_run(session, run, status="succeeded", stats=stats.as_json())
        await session.commit()

        log.info(
            "sync_succeeded",
            repository=f"{repository.owner}/{repository.name}",
            trigger=trigger,
            **stats.as_json(),
        )
        return stats.as_json()

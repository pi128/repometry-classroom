"""Languages and contributors: snapshots of the repository as a whole.

Neither endpoint has an "updated since", so neither can be synced by watermark.
Each is replaced whole, and `repository_snapshot_status` records the answer --
including the two ways there can be no data (findings §11): an empty repository
(204) and one GitHub refuses to list (403 "too large").

The contributor list is paged and each page carries its own ETag. A 304 on page
one says nothing about the last page, which is where a new one-commit contributor
lands, so only *every page* 304 means unchanged. When some page changed, the
pages that answered 304 have no body to rebuild from (the cache holds ETags, not
payloads), so the list is read again from the start, unconditionally.

Both reads run inside a savepoint. A sync that fails still commits its run row,
and ETags stored by the pages that did answer would otherwise survive the failure
-- leaving every later sync an all-304 answer and a stale list.
"""

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import delete, func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.github.errors import ResourceTooLargeError
from app.github.pagination import paginate
from app.github.rest import RestFetcher
from app.models import (
    Repository,
    RepositoryContributor,
    RepositoryLanguage,
    RepositorySnapshotStatus,
)
from app.services.actors import upsert_actors
from app.services.issues import parse_rest_actor

PER_PAGE = 100
LANGUAGES = "languages"
CONTRIBUTORS = "contributors"


@dataclass
class SnapshotStats:
    requests: int = 0
    not_modified: int = 0
    changed: bool = False
    count: int | None = None
    unavailable: str | None = None
    truncated: list[str] = field(default_factory=list)

    def as_json(self) -> dict[str, Any]:
        return {
            "requests": self.requests,
            "not_modified": self.not_modified,
            "changed": self.changed,
            "count": self.count,
            "unavailable": self.unavailable,
        }


async def _set_status(
    session: AsyncSession, repository_id: int, resource: str, reason: str | None
) -> None:
    await session.execute(
        insert(RepositorySnapshotStatus)
        .values(repository_id=repository_id, resource=resource, unavailable_reason=reason)
        .on_conflict_do_update(
            index_elements=[
                RepositorySnapshotStatus.repository_id,
                RepositorySnapshotStatus.resource,
            ],
            set_={"unavailable_reason": reason, "fetched_at": func.now()},
        )
    )


async def sync_languages(
    session: AsyncSession, fetcher: RestFetcher, repository: Repository
) -> SnapshotStats:
    stats = SnapshotStats()
    result = await fetcher.get(f"/repos/{repository.owner}/{repository.name}/languages")
    stats.requests += 1
    if result.not_modified:
        stats.not_modified += 1
        return stats

    payload = result.payload if isinstance(result.payload, dict) else {}
    rows = [
        {"repository_id": repository.id, "language": str(language), "bytes": count}
        for language, count in payload.items()
        if isinstance(count, int) and count > 0
    ]
    await session.execute(
        delete(RepositoryLanguage).where(RepositoryLanguage.repository_id == repository.id)
    )
    if rows:
        await session.execute(insert(RepositoryLanguage).values(rows))
    stats.changed = True
    stats.count = len(rows)
    stats.unavailable = None if rows else "none_detected"
    await _set_status(session, repository.id, LANGUAGES, stats.unavailable)
    return stats


class _TruncatedError(Exception):
    """Raised inside the savepoint so a capped read rolls its ETags back."""


@dataclass
class _Read:
    entries: list[dict[str, Any]] = field(default_factory=list)
    pages: int = 0
    not_modified_pages: int = 0
    truncated: bool = False


async def _read_contributors(
    fetcher: RestFetcher, repository: Repository, *, max_pages: int, conditional: bool
) -> _Read:
    read = _Read()
    async for page in paginate(
        fetcher,
        f"/repos/{repository.owner}/{repository.name}/contributors",
        params={"anon": "1", "per_page": PER_PAGE},
        max_pages=max_pages,
        conditional=conditional,
    ):
        read.pages += 1
        if page.not_modified:
            read.not_modified_pages += 1
        read.entries.extend(e for e in page.items if isinstance(e, dict))
        read.truncated = read.truncated or page.truncated
    return read


async def _replace_contributors(
    session: AsyncSession, repository: Repository, entries: list[dict[str, Any]]
) -> None:
    linked = [
        a for a in (parse_rest_actor(e) for e in entries if e.get("type") != "Anonymous") if a
    ]
    actor_ids = await upsert_actors(session, linked)

    rows = []
    for position, entry in enumerate(entries, start=1):
        contributions = entry.get("contributions")
        row: dict[str, Any] = {
            "repository_id": repository.id,
            "position": position,
            "actor_id": None,
            "anonymous_name": None,
            "anonymous_email": None,
            "contributions": contributions if isinstance(contributions, int) else 0,
        }
        if entry.get("type") == "Anonymous":
            row["anonymous_name"] = entry.get("name") or None
            row["anonymous_email"] = entry.get("email") or None
        else:
            actor = parse_rest_actor(entry)
            row["actor_id"] = actor_ids.get(actor.node_id) if actor else None
        rows.append(row)

    await session.execute(
        delete(RepositoryContributor).where(RepositoryContributor.repository_id == repository.id)
    )
    if rows:
        await session.execute(insert(RepositoryContributor).values(rows))


async def sync_contributors(
    session: AsyncSession, fetcher: RestFetcher, repository: Repository, *, max_pages: int
) -> SnapshotStats:
    stats = SnapshotStats()
    try:
        async with session.begin_nested():
            read = await _read_contributors(
                fetcher, repository, max_pages=max_pages, conditional=True
            )
            stats.requests += read.pages
            stats.not_modified += read.not_modified_pages

            if read.pages and read.not_modified_pages == read.pages:
                return stats  # every page confirmed: unchanged
            if read.not_modified_pages:
                read = await _read_contributors(
                    fetcher, repository, max_pages=max_pages, conditional=False
                )
                stats.requests += read.pages
            if read.truncated:
                # Half a ranking presented as the ranking is worse than the last whole
                # one. Roll back: kept ETags would make the next capped run all-304 and
                # hide the truncation for good.
                raise _TruncatedError

            await _replace_contributors(session, repository, read.entries)
            stats.changed = True
            stats.count = len(read.entries)
            stats.unavailable = None if read.entries else "empty_repository"
            await _set_status(session, repository.id, CONTRIBUTORS, stats.unavailable)
    except _TruncatedError:
        stats.truncated.append(f"contributors page cap of {max_pages} reached")
    except ResourceTooLargeError:
        # It can never be refreshed again, so keeping the old list would be
        # keeping a list that is silently and permanently stale.
        await session.execute(
            delete(RepositoryContributor).where(
                RepositoryContributor.repository_id == repository.id
            )
        )
        await _set_status(session, repository.id, CONTRIBUTORS, "too_large")
        stats.changed = True
        stats.count = 0
        stats.unavailable = "too_large"
    return stats

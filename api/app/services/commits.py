"""Ingesting commits on the default branch.

REST, with `since` and conditional requests, both of which work here.

Two things this deliberately does not do. It does not fetch per-commit diff
statistics: the list endpoint omits them, so additions and deletions would cost
one request per commit, and the metric that needs diff size reads it from the
pull request instead. And it does not try to resolve an unmatched author email to
a GitHub account -- the email and name are stored as GitHub reported them, and
identity resolution is a metrics-layer decision that can be revised without
re-syncing.

Merge commits are flagged rather than dropped. They are excluded from commit
frequency, which measures work done rather than how a branch was integrated, but
that exclusion belongs to the metric and not to ingestion: throwing them away
here would make the choice unrevisable.
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import structlog
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.github.pagination import paginate
from app.github.rest import RestFetcher
from app.models import Commit, Repository
from app.services.actors import upsert_actors
from app.services.issues import parse_rest_actor

log = structlog.get_logger(__name__)

PER_PAGE = 100


@dataclass
class CommitStats:
    pages: int = 0
    commits: int = 0
    merges: int = 0
    unlinked_authors: int = 0
    requests: int = 0
    not_modified: int = 0
    truncated: list[str] = field(default_factory=list)
    newest_committed_at: datetime | None = None

    continuation: str | None = None

    def as_json(self) -> dict[str, Any]:
        return {
            "pages": self.pages,
            "commits": self.commits,
            "merges": self.merges,
            "unlinked_authors": self.unlinked_authors,
            "requests": self.requests,
            "not_modified": self.not_modified,
            "truncated": self.truncated,
        }


async def sync_commits(
    session: AsyncSession,
    fetcher: RestFetcher,
    repository: Repository,
    *,
    since: datetime | None,
    max_pages: int,
    continuation: str | None = None,
) -> CommitStats:
    stats = CommitStats()
    params: dict[str, Any] = {"sha": repository.default_branch, "per_page": PER_PAGE}
    if since is not None:
        params["since"] = since.isoformat()

    async for page in paginate(
        fetcher,
        continuation or f"/repos/{repository.owner}/{repository.name}/commits",
        params=None if continuation else params,
        conditional=continuation is None and since is not None,
        max_pages=max_pages,
    ):
        stats.pages += 1
        stats.requests += 1
        if page.not_modified:
            stats.not_modified += 1
            continue
        if page.truncated:
            stats.truncated.append(f"commits page cap of {max_pages} reached")
            stats.continuation = page.next_url

        items = [c for c in page.items if isinstance(c, dict)]
        if not items:
            continue

        actors = [a for a in (parse_rest_actor(c.get("author")) for c in items) if a]
        actor_ids = await upsert_actors(session, actors)

        rows = []
        for item in items:
            detail = item.get("commit") or {}
            author_block = detail.get("author") or {}
            committer_block = detail.get("committer") or {}
            linked = parse_rest_actor(item.get("author"))
            if linked is None:
                stats.unlinked_authors += 1

            authored = _moment(author_block.get("date"))
            committed = _moment(committer_block.get("date")) or authored
            if authored is None or committed is None:
                # A commit with no timestamps is unusable for anything we
                # measure. Skipping it beats storing a row that every date
                # filter silently drops.
                continue

            is_merge = len(item.get("parents") or []) > 1
            if is_merge:
                stats.merges += 1

            rows.append(
                {
                    "repository_id": repository.id,
                    "sha": str(item["sha"]),
                    "author_id": actor_ids.get(linked.node_id) if linked else None,
                    "author_email": author_block.get("email"),
                    "author_name": author_block.get("name"),
                    "authored_at": authored,
                    "committed_at": committed,
                    "is_merge": is_merge,
                }
            )
            stats.newest_committed_at = (
                max(stats.newest_committed_at, committed)
                if stats.newest_committed_at
                else committed
            )

        if not rows:
            continue

        statement = insert(Commit).values(rows)
        await session.execute(
            statement.on_conflict_do_update(
                index_elements=[Commit.repository_id, Commit.sha],
                set_={
                    column: statement.excluded[column]
                    for column in ("author_id", "author_email", "author_name", "is_merge")
                },
            )
        )
        stats.commits += len(rows)

    return stats


def _moment(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None

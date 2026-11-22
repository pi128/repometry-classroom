"""Ingesting issues.

REST rather than GraphQL, because `/issues` genuinely honours `since` -- measured,
`docs/github-api-findings.md` section 5 -- and conditional requests apply, so an
unchanged page costs nothing.

The one trap: **every pull request is also an issue** in GitHub's data model, and
this endpoint returns both. Filtering them out is not tidiness; without it, issue
lead time silently becomes a blend of two different things and reads far better
than reality, because pull requests close faster than issues.
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import structlog
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.github.pagination import paginate
from app.github.rest import RestFetcher
from app.models import Issue, Repository
from app.services.actors import ActorFacts, upsert_actors

log = structlog.get_logger(__name__)

PER_PAGE = 100


@dataclass
class IssueStats:
    pages: int = 0
    issues: int = 0
    pull_requests_skipped: int = 0
    requests: int = 0
    not_modified: int = 0
    truncated: list[str] = field(default_factory=list)
    newest_updated_at: datetime | None = None

    continuation: str | None = None

    def as_json(self) -> dict[str, Any]:
        return {
            "pages": self.pages,
            "issues": self.issues,
            "pull_requests_skipped": self.pull_requests_skipped,
            "requests": self.requests,
            "not_modified": self.not_modified,
            "truncated": self.truncated,
        }


def parse_rest_actor(payload: dict[str, Any] | None) -> ActorFacts | None:
    """Read a REST `user` object. Null is a real answer -- a deleted account."""
    if not payload or not payload.get("node_id") or not payload.get("login"):
        return None
    return ActorFacts(
        node_id=str(payload["node_id"]),
        login=str(payload["login"]),
        avatar_url=payload.get("avatar_url"),
        is_bot=payload.get("type") == "Bot",
    )


def is_pull_request(item: dict[str, Any]) -> bool:
    return "pull_request" in item


async def sync_issues(
    session: AsyncSession,
    fetcher: RestFetcher,
    repository: Repository,
    *,
    since: datetime | None,
    max_pages: int,
    continuation: str | None = None,
) -> IssueStats:
    stats = IssueStats()
    params: dict[str, Any] = {
        "state": "all",
        "per_page": PER_PAGE,
        "sort": "updated",
        "direction": "desc",
    }
    if since is not None:
        params["since"] = since.isoformat()

    async for page in paginate(
        fetcher,
        continuation or f"/repos/{repository.owner}/{repository.name}/issues",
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
            stats.truncated.append(f"issues page cap of {max_pages} reached")
            stats.continuation = page.next_url

        items = [i for i in page.items if isinstance(i, dict)]
        pulls = [i for i in items if is_pull_request(i)]
        issues = [i for i in items if not is_pull_request(i)]
        stats.pull_requests_skipped += len(pulls)

        if not issues:
            continue

        actors = [a for a in (parse_rest_actor(i.get("user")) for i in issues) if a]
        actor_ids = await upsert_actors(session, actors)

        rows = []
        for item in issues:
            author = parse_rest_actor(item.get("user"))
            updated = datetime.fromisoformat(item["updated_at"])
            rows.append(
                {
                    "github_node_id": str(item["node_id"]),
                    "repository_id": repository.id,
                    "number": int(item["number"]),
                    "author_id": actor_ids.get(author.node_id) if author else None,
                    "state": str(item["state"]).upper(),
                    "created_at": datetime.fromisoformat(item["created_at"]),
                    "closed_at": (
                        datetime.fromisoformat(item["closed_at"]) if item.get("closed_at") else None
                    ),
                    "closed_reason": item.get("state_reason"),
                    "github_updated_at": updated,
                }
            )
            stats.newest_updated_at = (
                max(stats.newest_updated_at, updated) if stats.newest_updated_at else updated
            )

        statement = insert(Issue).values(rows)
        await session.execute(
            statement.on_conflict_do_update(
                index_elements=[Issue.github_node_id],
                set_={
                    column: statement.excluded[column]
                    for column in (
                        "state",
                        "closed_at",
                        "closed_reason",
                        "github_updated_at",
                        "author_id",
                    )
                },
            )
        )
        stats.issues += len(rows)

    return stats

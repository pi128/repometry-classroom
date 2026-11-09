"""Ingesting pull requests, reviews, and review requests.

Incremental by watermark rather than by a `since` parameter, because `/pulls`
silently ignores one -- measured, `docs/github-api-findings.md` section 5. Pages
arrive ordered by UPDATED_AT descending, and the walk stops at the first record
older than the last successful run.

Everything is upserted on GitHub's node ID, so a second run over the same window
rewrites the same rows rather than adding more. That is what makes an overlap
window safe, and the overlap is deliberate: the watermark is rewound by a small
margin so a pull request updated during the previous run cannot fall into the gap
between "read" and "recorded".
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import structlog
from sqlalchemy import or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.github.graphql import GraphqlClient
from app.github.queries import PULL_REQUESTS
from app.models import PullRequest, Repository, Review, ReviewRequest
from app.services.actors import ActorFacts, parse_actor, upsert_actors

log = structlog.get_logger(__name__)

PAGE_SIZE = 50
#: Per pull request. Beyond this the connection is truncated and the run says so.
REVIEWS_PER_PR = 50
TIMELINE_PER_PR = 50


@dataclass
class PullRequestStats:
    pages: int = 0
    pull_requests: int = 0
    reviews: int = 0
    review_requests: int = 0
    points_spent: int = 0
    stopped_early: bool = False
    truncated: list[str] = field(default_factory=list)
    #: The newest updatedAt actually written. Becomes the next watermark, and
    #: only when the run as a whole succeeds.
    newest_updated_at: datetime | None = None

    continuation: str | None = None

    def as_json(self) -> dict[str, Any]:
        return {
            "pages": self.pages,
            "pull_requests": self.pull_requests,
            "reviews": self.reviews,
            "review_requests": self.review_requests,
            "points_spent": self.points_spent,
            "stopped_early": self.stopped_early,
            "truncated": self.truncated,
        }


def _moment(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def _has_more(connection: dict[str, Any] | None) -> bool:
    return bool((connection or {}).get("pageInfo", {}).get("hasNextPage"))


def _required_moment(value: str) -> datetime:
    return datetime.fromisoformat(value)


@dataclass(frozen=True)
class ParsedPullRequest:
    node_id: str
    number: int
    state: str
    is_draft: bool
    created_at: datetime
    updated_at: datetime
    merged_at: datetime | None
    closed_at: datetime | None
    ready_for_review_at: datetime | None
    additions: int | None
    deletions: int | None
    changed_files: int | None
    author: ActorFacts | None
    reviews: list[dict[str, Any]]
    requests: list[dict[str, Any]]
    removals: list[dict[str, Any]]
    truncated: bool


def parse_pull_request(node: dict[str, Any]) -> ParsedPullRequest:
    """Turn one GraphQL node into the rows it implies.

    Timeline events are read in chronological order, which is how a request and
    its later withdrawal can be paired. Ready-for-review takes the *earliest*
    event: a pull request can be flipped back to draft and readied again, and the
    first time it became reviewable is the moment the clock should start from.
    That approximation is recorded in docs/metrics.md rather than hidden here.
    """
    reviews = [r for r in (node.get("reviews") or {}).get("nodes") or [] if r]
    timeline = [t for t in (node.get("timelineItems") or {}).get("nodes") or [] if t]
    timeline.sort(key=lambda item: item.get("createdAt") or "")

    ready = [t for t in timeline if t["__typename"] == "ReadyForReviewEvent"]
    requests = [t for t in timeline if t["__typename"] == "ReviewRequestedEvent"]
    removals = [t for t in timeline if t["__typename"] == "ReviewRequestRemovedEvent"]

    # Each connection's own hasNextPage, not totalCount. On a filtered
    # timelineItems connection totalCount counts every event on the pull request
    # rather than the requested itemTypes, so comparing it to the nodes returned
    # flags almost everything as truncated.
    truncated = _has_more(node.get("reviews")) or _has_more(node.get("timelineItems"))

    return ParsedPullRequest(
        node_id=str(node["id"]),
        number=int(node["number"]),
        state=str(node["state"]),
        is_draft=bool(node.get("isDraft")),
        created_at=_required_moment(node["createdAt"]),
        updated_at=_required_moment(node["updatedAt"]),
        merged_at=_moment(node.get("mergedAt")),
        closed_at=_moment(node.get("closedAt")),
        ready_for_review_at=_moment(ready[0]["createdAt"]) if ready else None,
        additions=node.get("additions"),
        deletions=node.get("deletions"),
        changed_files=node.get("changedFiles"),
        author=parse_actor(node.get("author")),
        reviews=reviews,
        requests=requests,
        removals=removals,
        truncated=truncated,
    )


def actors_in(parsed: Iterable[ParsedPullRequest]) -> list[ActorFacts]:
    """Every identity mentioned anywhere on a page, for one batched upsert."""
    found: list[ActorFacts] = []
    for pr in parsed:
        if pr.author:
            found.append(pr.author)
        for review in pr.reviews:
            actor = parse_actor(review.get("author"))
            if actor:
                found.append(actor)
        for event in (*pr.requests, *pr.removals):
            actor = parse_actor(event.get("requestedReviewer"))
            if actor:
                found.append(actor)
    return found


async def _write_pull_requests(
    session: AsyncSession,
    repository_id: int,
    parsed: list[ParsedPullRequest],
    actor_ids: dict[str, int],
) -> dict[str, int]:
    rows = [
        {
            "github_node_id": pr.node_id,
            "repository_id": repository_id,
            "number": pr.number,
            "author_id": actor_ids.get(pr.author.node_id) if pr.author else None,
            "state": pr.state,
            "is_draft": pr.is_draft,
            "created_at": pr.created_at,
            "ready_for_review_at": pr.ready_for_review_at,
            "merged_at": pr.merged_at,
            "closed_at": pr.closed_at,
            "github_updated_at": pr.updated_at,
            "additions": pr.additions,
            "deletions": pr.deletions,
            "changed_files": pr.changed_files,
        }
        for pr in parsed
    ]
    if not rows:
        return {}

    statement = insert(PullRequest).values(rows)
    await session.execute(
        statement.on_conflict_do_update(
            index_elements=[PullRequest.github_node_id],
            set_={
                column: statement.excluded[column]
                for column in (
                    "state",
                    "is_draft",
                    "ready_for_review_at",
                    "merged_at",
                    "closed_at",
                    "github_updated_at",
                    "additions",
                    "deletions",
                    "changed_files",
                    "author_id",
                )
            },
        )
    )

    found = await session.execute(
        select(PullRequest.github_node_id, PullRequest.id).where(
            PullRequest.github_node_id.in_([pr.node_id for pr in parsed])
        )
    )
    return dict(found.all())  # type: ignore[arg-type]


async def _write_reviews(
    session: AsyncSession,
    parsed: list[ParsedPullRequest],
    pr_ids: dict[str, int],
    actor_ids: dict[str, int],
) -> int:
    rows = []
    for pr in parsed:
        pull_request_id = pr_ids.get(pr.node_id)
        if pull_request_id is None:
            continue
        for review in pr.reviews:
            reviewer = parse_actor(review.get("author"))
            rows.append(
                {
                    "github_node_id": str(review["id"]),
                    "pull_request_id": pull_request_id,
                    "reviewer_id": actor_ids.get(reviewer.node_id) if reviewer else None,
                    "state": str(review.get("state") or "COMMENTED"),
                    "submitted_at": _moment(review.get("submittedAt")),
                }
            )
    if not rows:
        return 0

    statement = insert(Review).values(rows)
    await session.execute(
        statement.on_conflict_do_update(
            index_elements=[Review.github_node_id],
            set_={
                "state": statement.excluded.state,
                "submitted_at": statement.excluded.submitted_at,
                "reviewer_id": statement.excluded.reviewer_id,
            },
        )
    )
    return len(rows)


async def _write_review_requests(
    session: AsyncSession,
    parsed: list[ParsedPullRequest],
    pr_ids: dict[str, int],
    actor_ids: dict[str, int],
) -> int:
    rows = []
    for pr in parsed:
        pull_request_id = pr_ids.get(pr.node_id)
        if pull_request_id is None:
            continue
        for event in pr.requests:
            reviewer = parse_actor(event.get("requestedReviewer"))
            rows.append(
                {
                    "github_node_id": str(event["id"]),
                    "pull_request_id": pull_request_id,
                    "reviewer_id": actor_ids.get(reviewer.node_id) if reviewer else None,
                    "requested_at": _required_moment(event["createdAt"]),
                }
            )

    if rows:
        statement = insert(ReviewRequest).values(rows)
        await session.execute(
            statement.on_conflict_do_update(
                index_elements=[ReviewRequest.github_node_id],
                set_={"reviewer_id": statement.excluded.reviewer_id},
            )
        )

    # Withdrawals are matched to the request they cancel: same pull request, same
    # reviewer, the most recent one still outstanding at the time of removal. A
    # reviewer asked twice and removed once must keep the other request.
    for pr in parsed:
        pull_request_id = pr_ids.get(pr.node_id)
        if pull_request_id is None:
            continue
        claimed: set[int] = set()
        for removal in sorted(pr.removals, key=lambda event: (event["createdAt"], event["id"])):
            reviewer = parse_actor(removal.get("requestedReviewer"))
            removed_at = _required_moment(removal["createdAt"])
            target = await session.scalar(
                select(ReviewRequest.id)
                .where(
                    ReviewRequest.pull_request_id == pull_request_id,
                    ReviewRequest.reviewer_id
                    == (actor_ids.get(reviewer.node_id) if reviewer else None),
                    or_(
                        ReviewRequest.removed_at.is_(None),
                        ReviewRequest.removed_at == removed_at,
                    ),
                    ReviewRequest.id.not_in(claimed),
                    ReviewRequest.requested_at <= removed_at,
                )
                .order_by(ReviewRequest.requested_at.desc(), ReviewRequest.github_node_id.desc())
                .limit(1)
            )
            if target is not None:
                claimed.add(target)
                await session.execute(
                    update(ReviewRequest)
                    .where(ReviewRequest.id == target)
                    .values(removed_at=removed_at)
                )

    return len(rows)


async def sync_pull_requests(
    session: AsyncSession,
    gql: GraphqlClient,
    repository: Repository,
    *,
    since: datetime | None,
    max_pages: int,
    continuation: str | None = None,
) -> PullRequestStats:
    """Read pull requests newer than `since`, newest first, and stop.

    `since` is the previous watermark already rewound by its safety margin; this
    function simply trusts it.
    """
    stats = PullRequestStats()
    cursor: str | None = continuation
    newest: datetime | None = None

    while stats.pages < max_pages:
        result = await gql.execute(
            PULL_REQUESTS,
            {
                "owner": repository.owner,
                "name": repository.name,
                "first": PAGE_SIZE,
                "after": cursor,
                "reviews": REVIEWS_PER_PR,
                "timeline": TIMELINE_PER_PR,
            },
        )
        stats.pages += 1
        stats.points_spent += result.cost or 0

        repo_data = result.data.get("repository")
        if not repo_data:
            # No errors array, but no repository either. Treat as nothing to do
            # rather than crashing on a None subscript.
            break

        connection = repo_data["pullRequests"]
        nodes = [n for n in connection.get("nodes") or [] if n]
        if not nodes:
            break

        parsed_all = [parse_pull_request(node) for node in nodes]

        # Ordered newest-first, so everything from the first record older than
        # the watermark onward has already been seen.
        fresh: list[ParsedPullRequest] = []
        for pr in parsed_all:
            if since is not None and pr.updated_at <= since:
                stats.stopped_early = True
                break
            fresh.append(pr)

        if fresh:
            actor_ids = await upsert_actors(session, actors_in(fresh))
            pr_ids = await _write_pull_requests(session, repository.id, fresh, actor_ids)
            stats.reviews += await _write_reviews(session, fresh, pr_ids, actor_ids)
            stats.review_requests += await _write_review_requests(session, fresh, pr_ids, actor_ids)
            stats.pull_requests += len(fresh)

            for pr in fresh:
                if pr.truncated:
                    stats.truncated.append(f"pull_request #{pr.number}")
                newest = max(newest, pr.updated_at) if newest else pr.updated_at

        if stats.stopped_early or not connection["pageInfo"]["hasNextPage"]:
            break
        cursor = connection["pageInfo"]["endCursor"]
        if stats.pages >= max_pages:
            stats.continuation = cursor
            stats.truncated.append(f"page cap of {max_pages} reached")

    stats.newest_updated_at = newest
    return stats

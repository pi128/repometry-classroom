"""Tiny builders for hand-made metric datasets.

Each test states the rows that matter and nothing else. Node IDs are generated,
because uniqueness on them is ingestion's concern, not the metric's.
"""

import itertools
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Commit,
    GithubActor,
    Issue,
    PullRequest,
    Repository,
    RepositoryContributor,
    RepositorySnapshotStatus,
    Review,
    ReviewRequest,
)

#: A fixed clock for hand-made data. Windows in tests are built around it.
T0 = datetime(2026, 8, 3, 9, 0, tzinfo=UTC)  # a Monday

_ids = itertools.count(1)


def _node(prefix: str) -> str:
    return f"{prefix}_{next(_ids)}"


class Builder:
    def __init__(self, session: AsyncSession) -> None:
        self.s = session

    async def _add[T](self, row: T) -> T:
        self.s.add(row)
        await self.s.flush()
        return row

    async def repo(self, name: str = "demo") -> Repository:
        return await self._add(
            Repository(github_node_id=_node("R"), owner="acme", name=name, default_branch="main")
        )

    async def actor(self, login: str, *, bot: bool = False) -> GithubActor:
        return await self._add(GithubActor(github_node_id=_node("U"), login=login, is_bot=bot))

    async def pr(
        self,
        repo: Repository,
        number: int,
        *,
        author: GithubActor | None,
        created: datetime = T0,
        ready: datetime | None = None,
        merged: datetime | None = None,
        closed: datetime | None = None,
        state: str | None = None,
        draft: bool = False,
        additions: int | None = None,
        deletions: int | None = None,
    ) -> PullRequest:
        if state is None:
            state = "MERGED" if merged else ("CLOSED" if closed else "OPEN")
        return await self._add(
            PullRequest(
                github_node_id=_node("PR"),
                repository_id=repo.id,
                number=number,
                author_id=author.id if author else None,
                state=state,
                is_draft=draft,
                created_at=created,
                ready_for_review_at=ready,
                merged_at=merged,
                closed_at=closed or merged,
                github_updated_at=merged or closed or created,
                additions=additions,
                deletions=deletions,
            )
        )

    async def review(
        self,
        pr: PullRequest,
        reviewer: GithubActor | None,
        submitted: datetime | None,
        *,
        state: str = "APPROVED",
    ) -> Review:
        return await self._add(
            Review(
                github_node_id=_node("PRR"),
                pull_request_id=pr.id,
                reviewer_id=reviewer.id if reviewer else None,
                state=state,
                submitted_at=submitted,
            )
        )

    async def request(
        self,
        pr: PullRequest,
        reviewer: GithubActor | None,
        requested: datetime,
        *,
        removed: datetime | None = None,
    ) -> ReviewRequest:
        return await self._add(
            ReviewRequest(
                github_node_id=_node("RR"),
                pull_request_id=pr.id,
                reviewer_id=reviewer.id if reviewer else None,
                requested_at=requested,
                removed_at=removed,
            )
        )

    async def issue(
        self,
        repo: Repository,
        number: int,
        *,
        author: GithubActor | None = None,
        created: datetime = T0,
        closed: datetime | None = None,
        reason: str | None = None,
    ) -> Issue:
        return await self._add(
            Issue(
                github_node_id=_node("I"),
                repository_id=repo.id,
                number=number,
                author_id=author.id if author else None,
                state="closed" if closed else "open",
                created_at=created,
                closed_at=closed,
                closed_reason=reason,
                github_updated_at=closed or created,
            )
        )

    async def commit(
        self,
        repo: Repository,
        authored: datetime,
        *,
        author: GithubActor | None = None,
        email: str | None = None,
        name: str | None = None,
        merge: bool = False,
    ) -> Commit:
        sha = f"{next(_ids):040x}"
        return await self._add(
            Commit(
                repository_id=repo.id,
                sha=sha,
                author_id=author.id if author else None,
                author_email=email,
                author_name=name,
                authored_at=authored,
                committed_at=authored,
                is_merge=merge,
            )
        )

    async def contributor(
        self,
        repo: Repository,
        position: int,
        contributions: int,
        *,
        actor: GithubActor | None = None,
        name: str | None = None,
        email: str | None = None,
    ) -> RepositoryContributor:
        return await self._add(
            RepositoryContributor(
                repository_id=repo.id,
                position=position,
                actor_id=actor.id if actor else None,
                anonymous_name=name,
                anonymous_email=email,
                contributions=contributions,
            )
        )

    async def snapshot_status(
        self, repo: Repository, resource: str, reason: str | None = None
    ) -> RepositorySnapshotStatus:
        return await self._add(
            RepositorySnapshotStatus(
                repository_id=repo.id, resource=resource, unavailable_reason=reason
            )
        )

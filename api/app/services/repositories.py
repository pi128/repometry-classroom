"""Adding repositories and checking who may see them."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.github.errors import ResourceNotFoundError
from app.github.rest import RestFetcher
from app.models import Repository, RepositoryAccess, User

log = structlog.get_logger(__name__)

#: How long a positive access answer is trusted. Short, because the thing it
#: guards against -- a repository going private or being deleted after we synced
#: it -- is exactly the kind of change nobody tells us about.
ACCESS_TTL = timedelta(minutes=15)


class RepositoryIsPrivateError(RuntimeError):
    """v1 syncs public repositories only. See ADR 0003 for why."""


@dataclass(frozen=True)
class RepositoryFacts:
    node_id: str
    owner: str
    name: str
    default_branch: str
    is_private: bool
    description: str | None = None
    homepage: str | None = None
    stars: int | None = None
    forks: int | None = None
    watchers: int | None = None
    open_issues_and_prs: int | None = None
    license_spdx: str | None = None
    topics: tuple[str, ...] = ()
    archived: bool | None = None
    primary_language: str | None = None
    github_created_at: datetime | None = None
    pushed_at: datetime | None = None


def _int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _moment(value: Any) -> datetime | None:
    return datetime.fromisoformat(value) if isinstance(value, str) and value else None


def parse_facts(payload: dict[str, Any]) -> RepositoryFacts:
    license_block = payload.get("license") or {}
    spdx = license_block.get("spdx_id") if isinstance(license_block, dict) else None
    archived = payload.get("archived")
    return RepositoryFacts(
        node_id=payload["node_id"],
        owner=payload["owner"]["login"],
        name=payload["name"],
        default_branch=payload.get("default_branch") or "main",
        is_private=bool(payload.get("private")),
        description=payload.get("description") or None,
        # GitHub sends "" for "no homepage set".
        homepage=payload.get("homepage") or None,
        stars=_int(payload.get("stargazers_count")),
        forks=_int(payload.get("forks_count")),
        # subscribers_count: `watchers_count` is a legacy alias for stars.
        watchers=_int(payload.get("subscribers_count")),
        open_issues_and_prs=_int(payload.get("open_issues_count")),
        # NOASSERTION is GitHub's "a license file exists but we could not tell which".
        license_spdx=spdx if spdx and spdx != "NOASSERTION" else None,
        topics=tuple(str(t) for t in payload.get("topics") or ()),
        archived=archived if isinstance(archived, bool) else None,
        primary_language=payload.get("language") or None,
        github_created_at=_moment(payload.get("created_at")),
        pushed_at=_moment(payload.get("pushed_at")),
    )


async def upsert_repository(
    session: AsyncSession, facts: RepositoryFacts, *, added_by: int | None
) -> Repository:
    """Insert or refresh a repository, keyed on node ID.

    Owner and name are updated rather than matched on, so a repository renamed or
    transferred between syncs keeps its rows instead of arriving as a second
    repository with the same history.
    """
    summary = {
        "description": facts.description,
        "homepage": facts.homepage,
        "stars": facts.stars,
        "forks": facts.forks,
        "watchers": facts.watchers,
        "open_issues_and_prs": facts.open_issues_and_prs,
        "license_spdx": facts.license_spdx,
        "topics": list(facts.topics),
        "archived": facts.archived,
        "primary_language": facts.primary_language,
        "github_created_at": facts.github_created_at,
        "pushed_at": facts.pushed_at,
    }
    statement = (
        insert(Repository)
        .values(
            github_node_id=facts.node_id,
            owner=facts.owner,
            name=facts.name,
            default_branch=facts.default_branch,
            is_private=facts.is_private,
            added_by_user_id=added_by,
            **summary,
        )
        .on_conflict_do_update(
            index_elements=[Repository.github_node_id],
            set_={
                "owner": facts.owner,
                "name": facts.name,
                "default_branch": facts.default_branch,
                "is_private": facts.is_private,
                **summary,
            },
        )
        .returning(Repository.id)
    )
    repository_id = await session.scalar(statement)
    repository = await session.get(Repository, repository_id, populate_existing=True)
    if repository is None:  # pragma: no cover - written a statement ago
        raise RuntimeError(f"upserted repository {repository_id} could not be read back")
    return repository


async def record_access(
    session: AsyncSession, *, user_id: int, repository_id: int, has_access: bool
) -> None:
    await session.execute(
        insert(RepositoryAccess)
        .values(user_id=user_id, repository_id=repository_id, has_access=has_access)
        .on_conflict_do_update(
            index_elements=[RepositoryAccess.user_id, RepositoryAccess.repository_id],
            set_={"has_access": has_access, "verified_at": datetime.now(UTC)},
        )
    )


async def check_access(
    session: AsyncSession,
    fetcher: RestFetcher,
    *,
    user: User,
    repository: Repository,
    now: datetime | None = None,
) -> bool:
    """Whether this user may see this repository, cached for ACCESS_TTL.

    Almost always yes while v1 is public-only, which makes this look close to
    pointless. It is not: a repository deleted or turned private after we synced
    it starts answering no, and the dashboard stops serving rows the requester can
    no longer see on GitHub. Its larger purpose is to exist before private
    repositories do, so that adding them is a scope change rather than an audit of
    every endpoint that reads repository data.
    """
    now = now or datetime.now(UTC)

    cached = await session.scalar(
        select(RepositoryAccess).where(
            RepositoryAccess.user_id == user.id,
            RepositoryAccess.repository_id == repository.id,
        )
    )
    if cached is not None and now - cached.verified_at < ACCESS_TTL:
        return cached.has_access

    try:
        result = await fetcher.get(f"/repos/{repository.owner}/{repository.name}", interactive=True)
        allowed = True
    except ResourceNotFoundError:
        # 404 is GitHub's answer for both "gone" and "not yours". Either way this
        # token may not read it.
        allowed = False
        result = None

    # The fetch shares the repository's ETag store with the sync. Discarding a
    # 200 here would leave the next sync a 304 and the page the stale facts.
    if result is not None and not result.not_modified and isinstance(result.payload, dict):
        await upsert_repository(
            session, parse_facts(result.payload), added_by=repository.added_by_user_id
        )

    await record_access(session, user_id=user.id, repository_id=repository.id, has_access=allowed)
    if not allowed:
        log.info(
            "repository_access_denied",
            user_id=user.id,
            repository=f"{repository.owner}/{repository.name}",
        )
    return allowed


async def visible_to(session: AsyncSession, user: User) -> list[Repository]:
    """Repositories this user has added and may still see."""
    result = await session.scalars(
        select(Repository)
        .join(
            RepositoryAccess,
            RepositoryAccess.repository_id == Repository.id,
        )
        .where(
            RepositoryAccess.user_id == user.id,
            RepositoryAccess.has_access.is_(True),
        )
        .order_by(Repository.owner, Repository.name)
    )
    return list(result)

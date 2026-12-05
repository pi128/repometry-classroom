"""Choosing which repository to analyse.

Two ways in, because the scope we ask for limits what we can offer. `read:user`
lets us read a user's **public** repositories through `/users/{login}/repos`,
which needs no repository scope at all. Listing everything they can reach --
organisation repositories, ones they collaborate on -- would need `repo`, which is
read *and write* across every repository they can see, and ADR 0003 says no.

So suggestions cover what we can offer for free, and the owner/name form covers
everything else: any public repository on GitHub, whether or not the user owns it.
"""

from typing import Annotated

import httpx
import structlog
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import RequiredSession
from app.auth.revocation import (
    NoUsableTokenError,
    TokenRefreshFailedError,
    resolve_token,
    revoke_local_access,
    signed_out,
)
from app.config import get_settings
from app.db import get_engine, get_session, get_sessionmaker
from app.github.cache import EtagStore, NullEtagStore
from app.github.deps import get_budget_registry, get_http, retry_policy
from app.github.errors import GithubError, ResourceNotFoundError, TokenRevokedError
from app.github.rest import RestFetcher
from app.models import Repository, SyncRun
from app.routers.me import _signed_out
from app.scheduler import sync_one_repository
from app.services.repositories import (
    check_access,
    parse_facts,
    record_access,
    upsert_repository,
    visible_to,
)
from app.services.sync import SyncSkippedError, run_sync
from app.services.sync_runs import recent_runs

log = structlog.get_logger(__name__)

router = APIRouter(prefix="/api/repositories", tags=["repositories"])


class SyncRunOut(BaseModel):
    id: int
    trigger: str
    status: str
    started_at: str
    finished_at: str | None
    error: str | None
    stats: dict[str, object]


class RepositoryOut(BaseModel):
    id: int
    owner: str
    name: str
    default_branch: str
    last_synced_at: str | None = None
    latest_sync: SyncRunOut | None = None

    @classmethod
    def of(cls, repository: Repository) -> RepositoryOut:
        return cls(
            id=repository.id,
            owner=repository.owner,
            name=repository.name,
            default_branch=repository.default_branch,
            last_synced_at=(
                repository.last_synced_at.isoformat() if repository.last_synced_at else None
            ),
        )


class AddRepositoryIn(BaseModel):
    owner: str = Field(min_length=1, max_length=39, pattern=r"^[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*$")
    name: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_.-]+$")

    @field_validator("name")
    @classmethod
    def reject_dot_segments(cls, value: str) -> str:
        if value in {".", ".."}:
            raise ValueError("Repository name must not be a dot segment")
        return value


class SuggestionOut(BaseModel):
    owner: str
    name: str
    description: str | None
    pushed_at: str | None


def _fetcher(
    http: httpx.AsyncClient,
    token: str,
    session: AsyncSession,
    *,
    user_id: int,
    repository_id: int,
) -> RestFetcher:
    """A fetcher for one user against one repository.

    The budget is keyed on the **user**, because GitHub's limits are per token.
    The ETag cache is keyed on the **repository**, because a 304 stands in for
    rows belonging to it. Getting those two the same way round is easy and wrong.
    """
    return RestFetcher(
        http=http,
        token=token,
        budget=get_budget_registry().for_user(user_id),
        store=EtagStore(session, repository_id),
        policy=retry_policy(),
    )


def _unscoped_fetcher(http: httpx.AsyncClient, token: str, *, user_id: int) -> RestFetcher:
    """For lookups with no repository to cache against."""
    return RestFetcher(
        http=http,
        token=token,
        budget=get_budget_registry().for_user(user_id),
        store=NullEtagStore(),
        policy=retry_policy(),
    )


async def _token_or_401(session: AsyncSession, user_session: RequiredSession) -> str:
    try:
        return await resolve_token(session, user_session.user)
    except TokenRefreshFailedError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="GitHub could not be reached to renew your sign-in. Try again shortly.",
        ) from exc
    except NoUsableTokenError as exc:
        raise signed_out() from exc


async def visible_repositories(
    db: AsyncSession, user_session: RequiredSession, http: httpx.AsyncClient
) -> list[Repository]:
    """Shared hub/list boundary for visibility revalidation and token failures."""
    try:
        token = await resolve_token(db, user_session.user)
        repositories = await visible_to(
            db,
            user_session.user,
            fetcher_for=lambda repository: _fetcher(
                http, token, db, user_id=user_session.user.id, repository_id=repository.id
            ),
        )
    except TokenRefreshFailedError as exc:
        # GitHub was unreachable while renewing the token. That is not a
        # revocation, so nobody is signed out; the next request tries again.
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="GitHub could not be reached to renew your sign-in. Try again shortly.",
        ) from exc
    except TokenRevokedError, NoUsableTokenError:
        await revoke_local_access(db, user_session.user, reason="github_token_unusable")
        raise _signed_out(Response(), get_settings()) from None
    except GithubError as exc:
        await db.commit()  # preserve any earlier successful checks in this batch
        raise HTTPException(
            status_code=502,
            detail="GitHub visibility could not be verified. Please retry.",
        ) from exc
    await db.commit()
    return repositories


@router.get("", response_model=list[RepositoryOut])
async def list_repositories(
    user_session: RequiredSession,
    db: Annotated[AsyncSession, Depends(get_session)],
    http: Annotated[httpx.AsyncClient, Depends(get_http)],
) -> list[RepositoryOut]:
    """Repositories still visible, with persisted latest sync state."""
    repositories = await visible_repositories(db, user_session, http)
    result = []
    for repository in repositories:
        item = RepositoryOut.of(repository)
        runs = await recent_runs(db, repository.id, limit=1)
        item.latest_sync = _run_out(runs[0]) if runs else None
        result.append(item)
    return result


async def add_public_repository(
    db: AsyncSession,
    http: httpx.AsyncClient,
    user_session: RequiredSession,
    token: str,
    owner: str,
    name: str,
) -> Repository:
    """Look a repository up on GitHub, store it, and record that this user sees it.

    Raises HTTPException with the message a person should read. Shared by adding
    one repository and by importing a class list, so both refuse the same things
    for the same reasons.
    """
    user = user_session.user

    # No repository row exists yet, so there is nothing to scope an ETag cache
    # to. This one lookup is unconditional; every later request for it is not.
    probe = _unscoped_fetcher(http, token, user_id=user.id)

    try:
        result = await probe.get(f"/repos/{owner}/{name}", interactive=True)
    except ResourceNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"{owner}/{name} does not exist, or is not visible to you.",
        ) from exc
    except TokenRevokedError:
        await revoke_local_access(db, user_session.user, reason="github_401")
        raise signed_out() from None
    except GithubError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="GitHub could not be reached. Please try again.",
        ) from exc

    facts = parse_facts(result.payload)
    if facts.is_private:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "This version analyses public repositories only. Private "
                "repositories would require write-capable access we deliberately "
                "do not ask for."
            ),
        )

    repository = await upsert_repository(db, facts, added_by=user.id)
    await record_access(db, user_id=user.id, repository_id=repository.id, has_access=True)
    await db.commit()

    log.info("repository_added", repository=f"{facts.owner}/{facts.name}", user_id=user.id)
    return repository


async def sync_in_order(repository_ids: list[int], *, http: httpx.AsyncClient) -> None:
    """Sync several repositories one after another, never concurrently.

    One at a time because they share the importing user's rate limit; the
    budget floor in `sync_one_repository` stops the run early if it runs low,
    and the periodic sync picks up whatever is left.
    """
    settings = get_settings()
    for repository_id in repository_ids:
        await sync_one_repository(
            repository_id,
            sessionmaker=get_sessionmaker(),
            engine=get_engine(),
            http=http,
            trigger="initial",
            settings=settings,
        )


@router.post("", response_model=RepositoryOut, status_code=status.HTTP_201_CREATED)
async def add_repository(
    body: AddRepositoryIn,
    user_session: RequiredSession,
    db: Annotated[AsyncSession, Depends(get_session)],
    http: Annotated[httpx.AsyncClient, Depends(get_http)],
    background: BackgroundTasks,
) -> RepositoryOut:
    token = await _token_or_401(db, user_session)
    repository = await add_public_repository(db, http, user_session, token, body.owner, body.name)

    # Sync it straight away, after the response is sent, so the page shows data
    # without anyone pressing "Sync now". Off wherever the scheduler is off
    # (tests), for the same reason: it would reach GitHub.
    settings = get_settings()
    if settings.sync_enabled:
        background.add_task(
            sync_one_repository,
            repository.id,
            sessionmaker=get_sessionmaker(),
            engine=get_engine(),
            http=http,
            trigger="initial",
            settings=settings,
        )
    return RepositoryOut.of(repository)


@router.get("/suggestions", response_model=list[SuggestionOut])
async def suggestions(
    user_session: RequiredSession,
    db: Annotated[AsyncSession, Depends(get_session)],
    http: Annotated[httpx.AsyncClient, Depends(get_http)],
) -> list[SuggestionOut]:
    """The signed-in user's own public repositories, most recently pushed first."""
    token = await _token_or_401(db, user_session)
    login = user_session.user.actor.login

    fetcher = _unscoped_fetcher(http, token, user_id=user_session.user.id)
    try:
        result = await fetcher.get(
            f"/users/{login}/repos",
            params={"type": "owner", "sort": "pushed", "per_page": 30},
            interactive=True,
        )
    except TokenRevokedError:
        await revoke_local_access(db, user_session.user, reason="github_401")
        raise signed_out() from None
    except GithubError:
        # Suggestions are a convenience. Failing them should not stop someone
        # typing an owner/name in, so this reports nothing rather than an error.
        log.warning("repository_suggestions_failed", login=login)
        return []

    if result.not_modified or not isinstance(result.payload, list):
        return []

    return [
        SuggestionOut(
            owner=item["owner"]["login"],
            name=item["name"],
            description=item.get("description"),
            pushed_at=item.get("pushed_at"),
        )
        for item in result.payload
        if not item.get("private")
    ]


@router.get("/{repository_id}", response_model=RepositoryOut)
async def get_repository(
    repository_id: int,
    user_session: RequiredSession,
    db: Annotated[AsyncSession, Depends(get_session)],
    http: Annotated[httpx.AsyncClient, Depends(get_http)],
) -> RepositoryOut:
    """One repository, with the access check that every data endpoint will use."""
    repository = await db.get(Repository, repository_id)
    if repository is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown repository")

    token = await _token_or_401(db, user_session)
    fetcher = _fetcher(http, token, db, user_id=user_session.user.id, repository_id=repository.id)

    try:
        allowed = await check_access(db, fetcher, user=user_session.user, repository=repository)
    except TokenRevokedError:
        await revoke_local_access(db, user_session.user, reason="github_401")
        raise signed_out() from None
    await db.commit()
    if not allowed:
        # 404, not 403: telling someone a repository exists but is not theirs is
        # itself a disclosure when the repository is private.
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown repository")

    return RepositoryOut.of(repository)


async def authorized_repository(
    repository_id: int,
    user_session: RequiredSession,
    db: AsyncSession,
    http: httpx.AsyncClient,
) -> tuple[Repository, str]:
    """Load a repository the caller may see, with a usable token. Or 404.

    Every endpoint that reads repository data goes through here, which is the
    point of having it: an authorization check that each handler remembers to
    call is one that a future handler forgets.
    """
    repository = await db.get(Repository, repository_id)
    if repository is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown repository")

    token = await _token_or_401(db, user_session)
    fetcher = _fetcher(http, token, db, user_id=user_session.user.id, repository_id=repository.id)
    try:
        allowed = await check_access(db, fetcher, user=user_session.user, repository=repository)
    except TokenRevokedError:
        await revoke_local_access(db, user_session.user, reason="github_401")
        raise signed_out() from None
    await db.commit()
    if not allowed:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown repository")

    return repository, token


@router.post("/{repository_id}/sync", response_model=SyncRunOut)
async def trigger_sync(
    repository_id: int,
    user_session: RequiredSession,
    db: Annotated[AsyncSession, Depends(get_session)],
    http: Annotated[httpx.AsyncClient, Depends(get_http)],
) -> SyncRunOut:
    """Sync this repository now.

    Runs inline rather than queued. The work is one conditional request today,
    and a background queue for it would be machinery with nothing in it -- the
    scheduler already covers unattended runs. This becomes a queued job when
    pull request ingestion makes it long enough to outlast a request.
    """
    repository, token = await authorized_repository(repository_id, user_session, db, http)

    try:
        await run_sync(
            session=db,
            engine=get_engine(),
            http=http,
            token=token,
            budget=get_budget_registry().for_user(user_session.user.id),
            repository=repository,
            trigger="manual",
            max_pages=get_settings().sync_max_pages,
        )
    except SyncSkippedError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A sync of this repository is already running.",
        ) from exc
    except TokenRevokedError:
        await revoke_local_access(db, user_session.user, reason="github_401")
        raise signed_out() from None
    except GithubError:
        # The run is already recorded as failed with its reason; returning it is
        # more useful than a bare 502, because the client can show what happened.
        pass

    runs = await recent_runs(db, repository.id, limit=1)
    return _run_out(runs[0])


@router.get("/{repository_id}/syncs", response_model=list[SyncRunOut])
async def list_syncs(
    repository_id: int,
    user_session: RequiredSession,
    db: Annotated[AsyncSession, Depends(get_session)],
    http: Annotated[httpx.AsyncClient, Depends(get_http)],
) -> list[SyncRunOut]:
    repository, _ = await authorized_repository(repository_id, user_session, db, http)
    return [_run_out(run) for run in await recent_runs(db, repository.id)]


def _run_out(run: SyncRun) -> SyncRunOut:
    return SyncRunOut(
        id=run.id,
        trigger=run.trigger,
        status=run.status,
        started_at=run.started_at.isoformat(),
        finished_at=run.finished_at.isoformat() if run.finished_at else None,
        error=run.error,
        stats=run.stats_json or {},
    )

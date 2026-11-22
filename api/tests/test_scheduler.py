"""The scheduled sync job.

Tested by calling it, not by starting a scheduler and waiting. What matters is
what the job does with a mixed bag of repositories -- one healthy, one whose owner
revoked access, one whose budget is spent -- and the answer must be that the
healthy one still syncs. A single broken entry freezing everyone else's data is
the failure mode worth designing against.
"""

from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import get_settings
from app.crypto import encrypt_token
from app.db import get_engine
from app.github.budget import REST
from app.github.deps import get_budget_registry
from app.models import GithubActor, Repository, User
from app.scheduler import build_scheduler, sync_due_repositories, sync_one_repository
from tests.github_mocks import mock_quiet_resources

TOKEN = "gho_16C7e42F292c6912E7710c838347Ae178B4a"


def limits(remaining: int = 4900) -> dict[str, str]:
    reset = datetime.now(UTC) + timedelta(minutes=30)
    return {
        "x-ratelimit-limit": "5000",
        "x-ratelimit-remaining": str(remaining),
        "x-ratelimit-used": str(5000 - remaining),
        "x-ratelimit-reset": str(int(reset.timestamp())),
    }


def repo_payload(owner: str, name: str, node: str) -> dict[str, object]:
    return {
        "node_id": node,
        "name": name,
        "owner": {"login": owner},
        "default_branch": "main",
        "private": False,
    }


async def make_user(session: AsyncSession, login: str, *, with_token: bool = True) -> User:
    actor = GithubActor(github_node_id=f"U_{login}", login=login)
    session.add(actor)
    await session.flush()
    user = User(
        github_actor_id=actor.id,
        access_token_encrypted=encrypt_token(TOKEN) if with_token else None,
    )
    session.add(user)
    await session.flush()
    return user


async def make_repo(
    session: AsyncSession, owner: str, name: str, node: str, user: User | None
) -> Repository:
    repository = Repository(
        github_node_id=node,
        owner=owner,
        name=name,
        added_by_user_id=user.id if user else None,
    )
    session.add(repository)
    await session.flush()
    return repository


@respx.mock
async def test_it_syncs_repositories_that_have_someone_to_sync_them_as(
    db_session: AsyncSession, db_sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    mock_quiet_resources()
    mock_quiet_resources("a", "broken")
    mock_quiet_resources("a", "stale")
    user = await make_user(db_session, "octocat")
    await make_repo(db_session, "encode", "httpx", "R_1", user)
    await db_session.commit()

    respx.get("https://api.github.com/repos/encode/httpx").mock(
        return_value=httpx.Response(
            200, json=repo_payload("encode", "httpx", "R_1"), headers=limits()
        )
    )

    async with httpx.AsyncClient() as http:
        ran = await sync_due_repositories(
            sessionmaker=db_sessionmaker, engine=get_engine(), http=http
        )

    assert ran == 1
    assert await db_session.scalar(text("SELECT count(*) FROM sync_runs")) == 1
    assert await db_session.scalar(text("SELECT trigger FROM sync_runs")) == "scheduled"


@respx.mock
async def test_a_repository_nobody_added_is_left_alone(
    db_session: AsyncSession, db_sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    """There is no token to act with, so there is nothing to do."""
    mock_quiet_resources()
    mock_quiet_resources("a", "broken")
    mock_quiet_resources("a", "stale")
    await make_repo(db_session, "encode", "orphan", "R_orphan", None)
    await db_session.commit()

    async with httpx.AsyncClient() as http:
        ran = await sync_due_repositories(
            sessionmaker=db_sessionmaker, engine=get_engine(), http=http
        )

    assert ran == 0
    assert respx.calls.call_count == 0


@respx.mock
async def test_a_revoked_owner_does_not_stop_the_other_repositories(
    db_session: AsyncSession, db_sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    """The failure mode worth designing against: one broken entry freezing everyone."""
    mock_quiet_resources()
    mock_quiet_resources("a", "broken")
    mock_quiet_resources("a", "stale")
    revoked = await make_user(db_session, "gone", with_token=False)
    healthy = await make_user(db_session, "octocat")
    await make_repo(db_session, "a", "stale", "R_stale", revoked)
    await make_repo(db_session, "encode", "httpx", "R_ok", healthy)
    await db_session.commit()

    respx.get("https://api.github.com/repos/encode/httpx").mock(
        return_value=httpx.Response(
            200, json=repo_payload("encode", "httpx", "R_ok"), headers=limits()
        )
    )

    async with httpx.AsyncClient() as http:
        ran = await sync_due_repositories(
            sessionmaker=db_sessionmaker, engine=get_engine(), http=http
        )

    assert ran == 1
    synced = await db_session.scalar(
        text("SELECT r.name FROM sync_runs s JOIN repositories r ON r.id = s.repository_id")
    )
    assert synced == "httpx"


@respx.mock
async def test_one_repository_failing_does_not_stop_the_next(
    db_session: AsyncSession, db_sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    mock_quiet_resources()
    mock_quiet_resources("a", "broken")
    mock_quiet_resources("a", "stale")
    user = await make_user(db_session, "octocat")
    await make_repo(db_session, "a", "broken", "R_broken", user)
    await make_repo(db_session, "encode", "httpx", "R_ok", user)
    await db_session.commit()

    respx.get("https://api.github.com/repos/a/broken").mock(
        return_value=httpx.Response(403, json={"message": "no"}, headers=limits())
    )
    respx.get("https://api.github.com/repos/encode/httpx").mock(
        return_value=httpx.Response(
            200, json=repo_payload("encode", "httpx", "R_ok"), headers=limits()
        )
    )

    async with httpx.AsyncClient() as http:
        await sync_due_repositories(sessionmaker=db_sessionmaker, engine=get_engine(), http=http)

    statuses = sorted(
        row[0] for row in await db_session.execute(text("SELECT status FROM sync_runs"))
    )
    assert statuses == ["failed", "succeeded"]


@respx.mock
async def test_a_spent_budget_skips_without_recording_a_failure(
    db_session: AsyncSession, db_sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    """Being out of budget is not a failure.

    Recording it as one would fill the run history with red rows for a condition
    that clears by itself, and train everyone to ignore the colour.
    """
    mock_quiet_resources()
    mock_quiet_resources("a", "broken")
    mock_quiet_resources("a", "stale")
    user = await make_user(db_session, "octocat")
    await make_repo(db_session, "encode", "httpx", "R_1", user)
    await db_session.commit()

    get_budget_registry().for_user(user.id).observe_rest(httpx.Headers(limits(10)))

    async with httpx.AsyncClient() as http:
        ran = await sync_due_repositories(
            sessionmaker=db_sessionmaker, engine=get_engine(), http=http
        )

    assert ran == 0
    assert respx.calls.call_count == 0
    assert await db_session.scalar(text("SELECT count(*) FROM sync_runs")) == 0
    assert get_budget_registry().for_user(user.id).remaining(REST) == 10


async def test_unexpected_failure_does_not_stop_next_repository(
    db_session: AsyncSession,
    db_sessionmaker: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = await make_user(db_session, "octocat")
    await make_repo(db_session, "a", "broken", "R_broken", user)
    await make_repo(db_session, "a", "healthy", "R_ok", user)
    await db_session.commit()
    attempted: list[str] = []

    async def fake_sync(**kwargs: object) -> None:
        repository = kwargs["repository"]
        assert isinstance(repository, Repository)
        attempted.append(repository.name)
        if len(attempted) == 1:
            raise RuntimeError("unexpected repository failure")

    monkeypatch.setattr("app.scheduler.run_sync", fake_sync)
    assert (
        await sync_due_repositories(
            sessionmaker=db_sessionmaker, engine=get_engine(), http=object()
        )
        == 1
    )
    assert len(attempted) == 2


@respx.mock
async def test_exhausted_timeout_still_syncs_next_repository(
    db_session: AsyncSession, db_sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    mock_quiet_resources()
    user = await make_user(db_session, "octocat")
    await make_repo(db_session, "a", "broken", "R_broken", user)
    await make_repo(db_session, "encode", "httpx", "R_ok", user)
    await db_session.commit()
    broken = respx.get("https://api.github.com/repos/a/broken").mock(
        side_effect=httpx.ReadTimeout("network timeout")
    )
    healthy = respx.get("https://api.github.com/repos/encode/httpx").respond(
        200, json=repo_payload("encode", "httpx", "R_ok"), headers=limits()
    )
    async with httpx.AsyncClient() as http:
        assert (
            await sync_due_repositories(
                sessionmaker=db_sessionmaker, engine=get_engine(), http=http
            )
            == 1
        )
    assert broken.call_count == 5
    assert healthy.call_count == 1
    assert sorted(await db_session.scalars(text("SELECT status FROM sync_runs"))) == [
        "failed",
        "succeeded",
    ]


async def test_scheduler_cancellation_propagates(
    db_session: AsyncSession,
    db_sessionmaker: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    user = await make_user(db_session, "octocat")
    await make_repo(db_session, "a", "cancelled", "R_cancelled", user)
    await db_session.commit()

    async def cancelled(**kwargs: object) -> None:
        raise asyncio.CancelledError

    monkeypatch.setattr("app.scheduler.run_sync", cancelled)
    with pytest.raises(asyncio.CancelledError):
        await sync_due_repositories(
            sessionmaker=db_sessionmaker, engine=get_engine(), http=object()
        )


@respx.mock
async def test_one_repository_can_be_synced_on_its_own(
    db_session: AsyncSession, db_sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    """What adding a repository uses, so its first sync needs no button."""
    mock_quiet_resources()
    user = await make_user(db_session, "octocat")
    repository = await make_repo(db_session, "encode", "httpx", "R_1", user)
    await make_repo(db_session, "encode", "other", "R_2", user)
    await db_session.commit()
    respx.get("https://api.github.com/repos/encode/httpx").mock(
        return_value=httpx.Response(
            200, json=repo_payload("encode", "httpx", "R_1"), headers=limits()
        )
    )

    async with httpx.AsyncClient() as http:
        ran = await sync_one_repository(
            repository.id,
            sessionmaker=db_sessionmaker,
            engine=get_engine(),
            http=http,
            trigger="initial",
        )

    assert ran is True
    rows = (await db_session.execute(text("SELECT repository_id, trigger FROM sync_runs"))).all()
    assert [tuple(r) for r in rows] == [(repository.id, "initial")]


async def test_a_missing_repository_is_not_an_error(
    db_sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    async with httpx.AsyncClient() as http:
        ran = await sync_one_repository(
            999_999,
            sessionmaker=db_sessionmaker,
            engine=get_engine(),
            http=http,
            trigger="initial",
        )
    assert ran is False


async def test_the_first_scheduled_sync_runs_at_startup_not_an_interval_later(
    db_sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    scheduler = build_scheduler(
        settings=get_settings(), sessionmaker=db_sessionmaker, engine=get_engine(), http=None
    )
    scheduler.start(paused=True)
    try:
        job = scheduler.get_job("sync_due_repositories")
        assert job is not None
        assert job.next_run_time <= datetime.now(UTC) + timedelta(seconds=5)
    finally:
        scheduler.shutdown(wait=False)

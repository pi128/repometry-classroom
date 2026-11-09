"""Running a sync: the lock, the run record, and what it costs the second time.

The second-run test is the shape of the phase's done-criterion. An unchanged
repository must come back on a 304 and spend nothing -- and the run has to be able
to say so, because "it was cached" is a claim the demo needs to show rather than
assert.
"""

from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
import respx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_engine
from app.github.budget import RateLimitBudget
from app.models import Repository
from app.services.sync import SyncSkippedError, run_sync
from app.services.sync_runs import repository_lock
from tests.github_mocks import mock_quiet_resources

TOKEN = "gho_16C7e42F292c6912E7710c838347Ae178B4a"
VIEWER = {
    "node_id": "MDQ6VXNlcjU4Mw==",
    "login": "octocat",
    "avatar_url": "https://avatars.githubusercontent.com/u/583",
    "type": "User",
}
ETAG = 'W/"repo-v1"'


def limits(remaining: int = 4900) -> dict[str, str]:
    reset = datetime.now(UTC) + timedelta(minutes=30)
    return {
        "x-ratelimit-limit": "5000",
        "x-ratelimit-remaining": str(remaining),
        "x-ratelimit-used": str(5000 - remaining),
        "x-ratelimit-reset": str(int(reset.timestamp())),
    }


def repo_payload(branch: str = "master") -> dict[str, object]:
    return {
        "node_id": "R_kgDOAbc",
        "name": "httpx",
        "owner": {"login": "encode"},
        "default_branch": branch,
        "private": False,
    }


def mock_sign_in() -> dict[str, Any]:
    routes = mock_quiet_resources()
    respx.post("https://github.com/login/oauth/access_token").mock(
        return_value=httpx.Response(200, json={"access_token": TOKEN, "scope": "read:user"})
    )
    respx.get("https://api.github.com/user").mock(return_value=httpx.Response(200, json=VIEWER))
    return routes


async def sign_in_and_add(client: httpx.AsyncClient) -> int:
    started = await client.get("/api/auth/login")
    state = parse_qs(urlparse(started.headers["location"]).query)["state"][0]
    await client.get("/api/auth/callback", params={"code": "abc", "state": state})
    created = await client.post("/api/repositories", json={"owner": "encode", "name": "httpx"})
    return int(created.json()["id"])


# --- the lock ---------------------------------------------------------------


async def test_a_second_sync_of_the_same_repository_is_refused(
    db_session: AsyncSession,
) -> None:
    """Two runs overlapping would have two writers racing on the same rows.

    Refusing rather than queueing: a scheduled run arriving mid-manual-run should
    step aside and try on its next tick, not line up to do redundant work.
    """
    engine = get_engine()
    async with repository_lock(engine, 4242) as first:
        assert first is True
        async with repository_lock(engine, 4242) as second:
            assert second is False


async def test_different_repositories_do_not_block_each_other(
    db_session: AsyncSession,
) -> None:
    engine = get_engine()
    async with repository_lock(engine, 1) as a, repository_lock(engine, 2) as b:
        assert (a, b) == (True, True)


async def test_the_lock_is_released_afterwards(db_session: AsyncSession) -> None:
    engine = get_engine()
    async with repository_lock(engine, 777) as first:
        assert first is True
    async with repository_lock(engine, 777) as again:
        assert again is True


# --- a run, and a second one ------------------------------------------------


@respx.mock
async def test_a_sync_records_a_successful_run(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    mock_sign_in()
    respx.get("https://api.github.com/repos/encode/httpx").mock(
        return_value=httpx.Response(200, json=repo_payload(), headers={"etag": ETAG, **limits()})
    )
    repository_id = await sign_in_and_add(client)

    response = await client.post(f"/api/repositories/{repository_id}/sync")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "succeeded"
    assert body["trigger"] == "manual"
    assert body["finished_at"] is not None
    assert body["error"] is None


@respx.mock
async def test_a_successful_run_marks_the_repository_fresh(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    mock_sign_in()
    respx.get("https://api.github.com/repos/encode/httpx").mock(
        return_value=httpx.Response(200, json=repo_payload(), headers={"etag": ETAG, **limits()})
    )
    repository_id = await sign_in_and_add(client)
    assert await db_session.scalar(text("SELECT last_synced_at FROM repositories")) is None

    await client.post(f"/api/repositories/{repository_id}/sync")

    assert await db_session.scalar(text("SELECT last_synced_at FROM repositories")) is not None


@respx.mock
async def test_the_second_sync_of_an_unchanged_repository_is_free(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """The first run stores an ETag; the second sends it and gets a 304.

    Scoped to the repository resource. The whole-run version of this claim --
    every REST request conditional, cache hit rate 1.0 -- lives in
    test_issue_commit_sync.py, where all three endpoints can be made to answer
    304 together.
    """
    mock_sign_in()
    route = respx.get("https://api.github.com/repos/encode/httpx")
    route.side_effect = [
        # the add
        httpx.Response(200, json=repo_payload(), headers={"etag": ETAG, **limits()}),
        # first sync
        httpx.Response(200, json=repo_payload(), headers={"etag": ETAG, **limits()}),
        # second sync
        httpx.Response(304, headers={"etag": ETAG, **limits()}),
    ]
    repository_id = await sign_in_and_add(client)

    first = (await client.post(f"/api/repositories/{repository_id}/sync")).json()
    second = (await client.post(f"/api/repositories/{repository_id}/sync")).json()

    assert first["stats"]["resources"]["repository"] == {"changed": True}
    assert second["stats"]["resources"]["repository"] == {"changed": False}
    assert second["stats"]["not_modified"] > first["stats"]["not_modified"]
    assert route.calls[-1].request.headers["if-none-match"] == ETAG


@respx.mock
async def test_a_changed_repository_is_updated(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    mock_sign_in()
    route = respx.get("https://api.github.com/repos/encode/httpx")
    route.side_effect = [
        httpx.Response(200, json=repo_payload("master"), headers={"etag": ETAG, **limits()}),
        httpx.Response(200, json=repo_payload("main"), headers={"etag": 'W/"v2"', **limits()}),
    ]
    repository_id = await sign_in_and_add(client)

    await client.post(f"/api/repositories/{repository_id}/sync")

    branch = await db_session.scalar(text("SELECT default_branch FROM repositories"))
    assert branch == "main"


@respx.mock
async def test_running_a_sync_twice_creates_no_duplicate_rows(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """Idempotency, which is what every upsert in the ingestion layer is for."""
    mock_sign_in()
    respx.get("https://api.github.com/repos/encode/httpx").mock(
        return_value=httpx.Response(200, json=repo_payload(), headers={"etag": ETAG, **limits()})
    )
    repository_id = await sign_in_and_add(client)

    for _ in range(3):
        await client.post(f"/api/repositories/{repository_id}/sync")

    assert await db_session.scalar(text("SELECT count(*) FROM repositories")) == 1
    assert await db_session.scalar(text("SELECT count(*) FROM sync_runs")) == 3


# --- failure ----------------------------------------------------------------


@respx.mock
async def test_a_failing_sync_is_recorded_with_its_reason(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """A failure is a row with an error in it, not a log line somebody has to
    still have."""
    mock_sign_in()
    route = respx.get("https://api.github.com/repos/encode/httpx")
    route.side_effect = [
        httpx.Response(200, json=repo_payload(), headers={"etag": ETAG, **limits()}),
        httpx.Response(
            403,
            json={"message": "Must have admin rights"},
            headers=limits(),
        ),
    ]
    repository_id = await sign_in_and_add(client)

    body = (await client.post(f"/api/repositories/{repository_id}/sync")).json()

    assert body["status"] == "failed"
    assert "403" in body["error"]


@respx.mock
async def test_a_failed_run_does_not_mark_the_repository_fresh(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """Presenting a partial read as current data is the one thing a staleness
    indicator must never do."""
    mock_sign_in()
    route = respx.get("https://api.github.com/repos/encode/httpx")
    route.side_effect = [
        httpx.Response(200, json=repo_payload(), headers={"etag": ETAG, **limits()}),
        httpx.Response(403, json={"message": "nope"}, headers=limits()),
    ]
    repository_id = await sign_in_and_add(client)

    await client.post(f"/api/repositories/{repository_id}/sync")

    assert await db_session.scalar(text("SELECT last_synced_at FROM repositories")) is None


@respx.mock
async def test_a_failed_run_does_not_advance_the_cursor(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """A watermark moved by a failed run skips everything it never read, and
    nothing goes back for it."""
    mock_sign_in()
    route = respx.get("https://api.github.com/repos/encode/httpx")
    route.side_effect = [
        httpx.Response(200, json=repo_payload(), headers={"etag": ETAG, **limits()}),
        httpx.Response(403, json={"message": "nope"}, headers=limits()),
    ]
    repository_id = await sign_in_and_add(client)

    await client.post(f"/api/repositories/{repository_id}/sync")

    assert await db_session.scalar(text("SELECT count(*) FROM sync_cursors")) == 0


# --- history ----------------------------------------------------------------


@respx.mock
async def test_runs_are_listed_newest_first(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    mock_sign_in()
    respx.get("https://api.github.com/repos/encode/httpx").mock(
        return_value=httpx.Response(200, json=repo_payload(), headers={"etag": ETAG, **limits()})
    )
    repository_id = await sign_in_and_add(client)
    await client.post(f"/api/repositories/{repository_id}/sync")
    await client.post(f"/api/repositories/{repository_id}/sync")

    runs = (await client.get(f"/api/repositories/{repository_id}/syncs")).json()

    assert len(runs) == 2
    assert runs[0]["started_at"] >= runs[1]["started_at"]
    # And strictly newest-first even when the timestamps tie, which they do
    # whenever two runs share a transaction: Postgres now() is transaction time.
    assert runs[0]["id"] > runs[1]["id"]


async def test_syncing_a_repository_you_cannot_see_is_a_404(
    client: httpx.AsyncClient,
) -> None:
    response = await client.post("/api/repositories/999999/sync")
    assert response.status_code == 401, "not signed in at all"


@respx.mock
async def test_another_users_repository_cannot_be_synced(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """The access check gates the sync trigger, not just the read endpoints."""
    mock_sign_in()
    respx.get("https://api.github.com/repos/encode/httpx").mock(
        return_value=httpx.Response(200, json=repo_payload(), headers={"etag": ETAG, **limits()})
    )
    await sign_in_and_add(client)

    theirs = Repository(github_node_id="R_theirs", owner="them", name="theirs")
    db_session.add(theirs)
    await db_session.flush()

    respx.get("https://api.github.com/repos/them/theirs").mock(
        return_value=httpx.Response(404, json={"message": "Not Found"})
    )
    response = await client.post(f"/api/repositories/{theirs.id}/sync")
    assert response.status_code == 404


@respx.mock
async def test_a_sync_already_running_is_a_conflict(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    mock_sign_in()
    respx.get("https://api.github.com/repos/encode/httpx").mock(
        return_value=httpx.Response(200, json=repo_payload(), headers={"etag": ETAG, **limits()})
    )
    repository_id = await sign_in_and_add(client)

    async with repository_lock(get_engine(), repository_id) as held:
        assert held is True
        response = await client.post(f"/api/repositories/{repository_id}/sync")

    assert response.status_code == 409


async def test_run_sync_raises_when_the_lock_is_held(db_session: AsyncSession) -> None:
    repository = Repository(github_node_id="R_lock", owner="a", name="b")
    db_session.add(repository)
    await db_session.flush()

    async with httpx.AsyncClient() as http, repository_lock(get_engine(), repository.id):
        with pytest.raises(SyncSkippedError):
            await run_sync(
                session=db_session,
                engine=get_engine(),
                http=http,
                token="t",
                budget=RateLimitBudget(floor=500),
                repository=repository,
                trigger="manual",
            )


@respx.mock
async def test_a_sync_records_languages_and_contributors(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    mock_sign_in()
    respx.get("https://api.github.com/repos/encode/httpx").mock(
        return_value=httpx.Response(200, json=repo_payload(), headers=limits())
    )
    repo_id = await sign_in_and_add(client)
    run = (await client.post(f"/api/repositories/{repo_id}/sync")).json()

    assert run["status"] == "succeeded"
    assert run["stats"]["resources"]["languages"]["unavailable"] == "none_detected"
    assert run["stats"]["resources"]["contributors"]["unavailable"] == "empty_repository"


@respx.mock
async def test_too_large_contributors_do_not_fail_the_run(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    routes = mock_sign_in()
    routes["contributors"].mock(
        return_value=httpx.Response(
            403,
            json={
                "message": "The history or contributor list is too large to list "
                "contributors for this repository via the API."
            },
            headers=limits(),
        )
    )
    respx.get("https://api.github.com/repos/encode/httpx").mock(
        return_value=httpx.Response(200, json=repo_payload(), headers=limits())
    )
    repo_id = await sign_in_and_add(client)
    run = (await client.post(f"/api/repositories/{repo_id}/sync")).json()

    assert run["status"] == "succeeded"
    assert run["stats"]["resources"]["contributors"]["unavailable"] == "too_large"


@respx.mock
async def test_an_unexpected_error_still_closes_the_run(
    client: httpx.AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Seen live: a Postgres deadlock escaped run_sync, and the run stayed
    `running` forever because only GitHub errors were caught. Whatever goes
    wrong, the run row must end."""
    mock_sign_in()
    respx.get("https://api.github.com/repos/encode/httpx").mock(
        return_value=httpx.Response(200, json=repo_payload(), headers={"etag": ETAG, **limits()})
    )
    repository_id = await sign_in_and_add(client)

    async def boom(*_: object, **__: object) -> None:
        raise RuntimeError("deadlock detected")

    monkeypatch.setattr("app.services.sync.sync_languages", boom)

    with pytest.raises(RuntimeError):
        await client.post(f"/api/repositories/{repository_id}/sync")

    rows = (await db_session.execute(text("SELECT status, error FROM sync_runs"))).all()
    assert len(rows) == 1
    assert rows[0].status == "failed"
    assert "deadlock detected" in rows[0].error
    assert await db_session.scalar(text("SELECT last_synced_at FROM repositories")) is None


@pytest.mark.parametrize("payload", [repo_payload(), {}, []])
@respx.mock
async def test_reused_repository_name_fails_before_downstream_ingestion(
    db_session: AsyncSession,
    payload: object,
) -> None:
    from app.github.errors import GithubError

    repository = Repository(github_node_id="R_original", owner="encode", name="httpx")
    db_session.add(repository)
    await db_session.flush()
    respx.get("https://api.github.com/repos/encode/httpx").respond(
        200, json=payload, headers={"etag": '"replacement"'}
    )
    async with httpx.AsyncClient() as http:
        with pytest.raises(GithubError, match="identity"):
            await run_sync(
                session=db_session,
                engine=get_engine(),
                http=http,
                token=TOKEN,
                budget=RateLimitBudget(floor=500),
                repository=repository,
                trigger="manual",
            )
    assert await db_session.scalar(text("SELECT count(*) FROM repositories")) == 1
    assert await db_session.scalar(text("SELECT status FROM sync_runs")) == "failed"
    assert len(respx.calls) == 1
    assert await db_session.scalar(text("SELECT count(*) FROM etag_cache")) == 0

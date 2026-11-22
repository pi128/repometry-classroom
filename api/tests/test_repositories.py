"""Adding a repository, and who is allowed to see it afterwards.

The authorization tests carry the weight here. While v1 is public-only the check
almost always says yes, which makes it easy to build something that only looks
like a check. The negative cases below are the ones that prove it is real: a
repository that stops being visible stops being served, and the cached answer is
not trusted forever.
"""

from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.crypto import encrypt_token
from app.models import GithubActor, Repository, RepositoryAccess, User
from app.services.repositories import ACCESS_TTL

TOKEN = "gho_16C7e42F292c6912E7710c838347Ae178B4a"
VIEWER = {
    "node_id": "MDQ6VXNlcjU4Mw==",
    "login": "octocat",
    "avatar_url": "https://avatars.githubusercontent.com/u/583",
    "type": "User",
}


def repo_payload(*, private: bool = False, name: str = "httpx") -> dict[str, object]:
    return {
        "node_id": "R_kgDOAbc",
        "name": name,
        "owner": {"login": "encode"},
        "default_branch": "master",
        "private": private,
        "description": "A next generation HTTP client.",
    }


def limits() -> dict[str, str]:
    reset = datetime.now(UTC) + timedelta(minutes=30)
    return {
        "x-ratelimit-limit": "5000",
        "x-ratelimit-remaining": "4900",
        "x-ratelimit-used": "100",
        "x-ratelimit-reset": str(int(reset.timestamp())),
    }


def mock_sign_in() -> None:
    respx.post("https://github.com/login/oauth/access_token").mock(
        return_value=httpx.Response(200, json={"access_token": TOKEN, "scope": "read:user"})
    )
    respx.get("https://api.github.com/user").mock(return_value=httpx.Response(200, json=VIEWER))


async def sign_in(client: httpx.AsyncClient) -> None:
    from urllib.parse import parse_qs, urlparse

    started = await client.get("/api/auth/login")
    state = parse_qs(urlparse(started.headers["location"]).query)["state"][0]
    await client.get("/api/auth/callback", params={"code": "abc", "state": state})


# --- adding ------------------------------------------------------------------


@respx.mock
async def test_adding_a_repository_records_it_and_grants_access(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    mock_sign_in()
    await sign_in(client)
    respx.get("https://api.github.com/repos/encode/httpx").mock(
        return_value=httpx.Response(200, json=repo_payload(), headers=limits())
    )

    response = await client.post("/api/repositories", json={"owner": "encode", "name": "httpx"})

    assert response.status_code == 201
    assert response.json()["owner"] == "encode"
    assert response.json()["default_branch"] == "master"
    assert await db_session.scalar(text("SELECT count(*) FROM repositories")) == 1
    assert await db_session.scalar(text("SELECT has_access FROM repository_access")) is True


@respx.mock
async def test_adding_a_repository_starts_its_first_sync(
    client: httpx.AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nobody should have to press "Sync now" to see a repository they just added."""
    from app.config import get_settings
    from app.routers import repositories as router

    calls: list[tuple[int, str]] = []

    async def record(repository_id: int, *, trigger: str, **_: object) -> bool:
        calls.append((repository_id, trigger))
        return True

    monkeypatch.setattr(router, "sync_one_repository", record)
    monkeypatch.setenv("SYNC_ENABLED", "true")
    get_settings.cache_clear()
    mock_sign_in()
    await sign_in(client)
    respx.get("https://api.github.com/repos/encode/httpx").mock(
        return_value=httpx.Response(200, json=repo_payload(), headers=limits())
    )

    response = await client.post("/api/repositories", json={"owner": "encode", "name": "httpx"})

    assert response.status_code == 201
    assert calls == [(response.json()["id"], "initial")]


@respx.mock
async def test_adding_a_repository_does_not_sync_when_syncing_is_off(
    client: httpx.AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.routers import repositories as router

    calls: list[int] = []

    async def record(repository_id: int, **_: object) -> bool:
        calls.append(repository_id)
        return True

    monkeypatch.setattr(router, "sync_one_repository", record)
    mock_sign_in()
    await sign_in(client)
    respx.get("https://api.github.com/repos/encode/httpx").mock(
        return_value=httpx.Response(200, json=repo_payload(), headers=limits())
    )

    response = await client.post("/api/repositories", json={"owner": "encode", "name": "httpx"})

    assert response.status_code == 201
    assert calls == []


@respx.mock
async def test_adding_the_same_repository_twice_does_not_duplicate_it(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    mock_sign_in()
    await sign_in(client)
    respx.get("https://api.github.com/repos/encode/httpx").mock(
        return_value=httpx.Response(200, json=repo_payload(), headers=limits())
    )

    for _ in range(2):
        response = await client.post("/api/repositories", json={"owner": "encode", "name": "httpx"})
        assert response.status_code == 201

    assert await db_session.scalar(text("SELECT count(*) FROM repositories")) == 1


@respx.mock
async def test_a_rename_updates_the_repository_rather_than_adding_one(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """The node ID is what identifies a repository; owner and name are labels."""
    mock_sign_in()
    await sign_in(client)
    respx.get("https://api.github.com/repos/encode/httpx").mock(
        return_value=httpx.Response(200, json=repo_payload(), headers=limits())
    )
    await client.post("/api/repositories", json={"owner": "encode", "name": "httpx"})

    respx.get("https://api.github.com/repos/encode/httpx2").mock(
        return_value=httpx.Response(200, json=repo_payload(name="httpx2"), headers=limits())
    )
    await client.post("/api/repositories", json={"owner": "encode", "name": "httpx2"})

    rows = list(await db_session.execute(text("SELECT name FROM repositories")))
    assert rows == [("httpx2",)]


@respx.mock
async def test_a_repository_that_does_not_exist_is_a_404(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    mock_sign_in()
    await sign_in(client)
    respx.get("https://api.github.com/repos/encode/nope").mock(
        return_value=httpx.Response(404, json={"message": "Not Found"})
    )

    response = await client.post("/api/repositories", json={"owner": "encode", "name": "nope"})

    assert response.status_code == 404
    assert "does not exist" in response.json()["detail"]
    assert await db_session.scalar(text("SELECT count(*) FROM repositories")) == 0


@respx.mock
async def test_a_private_repository_is_refused_with_the_reason(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """ADR 0003: supporting these needs a write-capable scope we do not ask for."""
    mock_sign_in()
    await sign_in(client)
    respx.get("https://api.github.com/repos/encode/secret").mock(
        return_value=httpx.Response(200, json=repo_payload(private=True), headers=limits())
    )

    response = await client.post("/api/repositories", json={"owner": "encode", "name": "secret"})

    assert response.status_code == 400
    assert "public repositories only" in response.json()["detail"]
    assert await db_session.scalar(text("SELECT count(*) FROM repositories")) == 0


@respx.mock
async def test_github_being_down_is_a_502_not_a_404(client: httpx.AsyncClient) -> None:
    """A repository is not missing just because we could not ask about it."""
    mock_sign_in()
    await sign_in(client)
    respx.get("https://api.github.com/repos/encode/httpx").mock(
        return_value=httpx.Response(
            403, json={"message": "Forbidden"}, headers={"x-ratelimit-remaining": "4900"}
        )
    )

    response = await client.post("/api/repositories", json={"owner": "encode", "name": "httpx"})
    assert response.status_code == 502


async def test_adding_requires_a_session(client: httpx.AsyncClient) -> None:
    response = await client.post("/api/repositories", json={"owner": "a", "name": "b"})
    assert response.status_code == 401


# --- listing -----------------------------------------------------------------


@respx.mock
async def test_the_list_shows_only_repositories_this_user_added(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """The negative case the brief asks for.

    Another user's repository exists in the same table and must not appear.
    """
    mock_sign_in()
    await sign_in(client)
    respx.get("https://api.github.com/repos/encode/httpx").mock(
        return_value=httpx.Response(200, json=repo_payload(), headers=limits())
    )
    await client.post("/api/repositories", json={"owner": "encode", "name": "httpx"})

    other_actor = GithubActor(github_node_id="U_other", login="someone-else")
    db_session.add(other_actor)
    await db_session.flush()
    other_user = User(github_actor_id=other_actor.id, access_token_encrypted=encrypt_token(TOKEN))
    theirs = Repository(github_node_id="R_theirs", owner="them", name="private-ish")
    db_session.add_all([other_user, theirs])
    await db_session.flush()
    db_session.add(
        RepositoryAccess(user_id=other_user.id, repository_id=theirs.id, has_access=True)
    )
    await db_session.flush()

    listed = (await client.get("/api/repositories")).json()
    assert [r["name"] for r in listed] == ["httpx"]


@respx.mock
async def test_listing_does_not_call_github(client: httpx.AsyncClient) -> None:
    """Rendering a list of five repositories must not cost five requests."""
    mock_sign_in()
    await sign_in(client)
    respx.get("https://api.github.com/repos/encode/httpx").mock(
        return_value=httpx.Response(200, json=repo_payload(), headers=limits())
    )
    await client.post("/api/repositories", json={"owner": "encode", "name": "httpx"})

    before = respx.calls.call_count
    await client.get("/api/repositories")
    await client.get("/api/repositories")
    assert respx.calls.call_count == before


# --- the access check --------------------------------------------------------


@respx.mock
async def test_a_recent_access_answer_is_not_re_asked(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    mock_sign_in()
    await sign_in(client)
    route = respx.get("https://api.github.com/repos/encode/httpx").mock(
        return_value=httpx.Response(200, json=repo_payload(), headers=limits())
    )
    created = (
        await client.post("/api/repositories", json={"owner": "encode", "name": "httpx"})
    ).json()
    calls_after_add = route.call_count

    await client.get(f"/api/repositories/{created['id']}")
    assert route.call_count == calls_after_add, "the cached answer should be reused"


@respx.mock
async def test_a_stale_access_answer_is_re_verified(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    mock_sign_in()
    await sign_in(client)
    route = respx.get("https://api.github.com/repos/encode/httpx").mock(
        return_value=httpx.Response(200, json=repo_payload(), headers=limits())
    )
    created = (
        await client.post("/api/repositories", json={"owner": "encode", "name": "httpx"})
    ).json()

    await db_session.execute(
        text("UPDATE repository_access SET verified_at = :t"),
        {"t": datetime.now(UTC) - ACCESS_TTL - timedelta(minutes=1)},
    )
    calls_after_add = route.call_count

    await client.get(f"/api/repositories/{created['id']}")
    assert route.call_count == calls_after_add + 1


@respx.mock
async def test_a_repository_that_stops_being_visible_stops_being_served(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """The case that makes this check more than decoration.

    A repository deleted, or turned private, after we synced it must stop
    answering -- and 404 rather than 403, because confirming that a repository
    exists but is not yours is itself a disclosure.
    """
    mock_sign_in()
    await sign_in(client)
    respx.get("https://api.github.com/repos/encode/httpx").mock(
        return_value=httpx.Response(200, json=repo_payload(), headers=limits())
    )
    created = (
        await client.post("/api/repositories", json={"owner": "encode", "name": "httpx"})
    ).json()

    await db_session.execute(
        text("UPDATE repository_access SET verified_at = :t"),
        {"t": datetime.now(UTC) - ACCESS_TTL - timedelta(minutes=1)},
    )
    respx.get("https://api.github.com/repos/encode/httpx").mock(
        return_value=httpx.Response(404, json={"message": "Not Found"})
    )

    response = await client.get(f"/api/repositories/{created['id']}")
    assert response.status_code == 404

    stored = await db_session.scalar(text("SELECT has_access FROM repository_access"))
    assert stored is False
    assert (await client.get("/api/repositories")).json() == []


# --- suggestions -------------------------------------------------------------


@respx.mock
async def test_suggestions_list_the_users_public_repositories(
    client: httpx.AsyncClient,
) -> None:
    mock_sign_in()
    await sign_in(client)
    respx.get("https://api.github.com/users/octocat/repos").mock(
        return_value=httpx.Response(
            200,
            json=[
                {
                    **repo_payload(name="hello-world"),
                    "owner": {"login": "octocat"},
                    "pushed_at": "2026-08-01T00:00:00Z",
                },
                {**repo_payload(name="secret"), "owner": {"login": "octocat"}, "private": True},
            ],
            headers=limits(),
        )
    )

    listed = (await client.get("/api/repositories/suggestions")).json()

    assert [r["name"] for r in listed] == ["hello-world"], "private ones are filtered out"


@respx.mock
async def test_failing_suggestions_do_not_block_typing_a_name_in(
    client: httpx.AsyncClient,
) -> None:
    """A convenience that fails should stay a convenience."""
    mock_sign_in()
    await sign_in(client)
    respx.get("https://api.github.com/users/octocat/repos").mock(return_value=httpx.Response(500))

    response = await client.get("/api/repositories/suggestions")
    assert response.status_code == 200
    assert response.json() == []


@respx.mock
async def test_reused_name_does_not_grant_access_to_original_repository(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    mock_sign_in()
    await sign_in(client)
    route = respx.get("https://api.github.com/repos/encode/httpx").respond(200, json=repo_payload())
    created = (
        await client.post("/api/repositories", json={"owner": "encode", "name": "httpx"})
    ).json()
    await db_session.execute(
        text("UPDATE repository_access SET verified_at = :t"),
        {"t": datetime.now(UTC) - ACCESS_TTL - timedelta(minutes=1)},
    )
    replacement = {**repo_payload(), "node_id": "R_replacement"}
    route.respond(200, json=replacement, headers={"etag": '"replacement"'})
    response = await client.get(f"/api/repositories/{created['id']}")
    assert response.status_code == 404
    assert await db_session.scalar(text("SELECT count(*) FROM repositories")) == 1
    assert await db_session.scalar(text("SELECT has_access FROM repository_access")) is False
    await db_session.execute(
        text("UPDATE repository_access SET verified_at = :t"),
        {"t": datetime.now(UTC) - ACCESS_TTL - timedelta(minutes=1)},
    )

    def conditional_replacement(request: httpx.Request) -> httpx.Response:
        if request.headers.get("if-none-match") == '"replacement"':
            return httpx.Response(304)
        return httpx.Response(200, json=replacement, headers={"etag": '"replacement"'})

    route.mock(side_effect=conditional_replacement)
    assert (await client.get(f"/api/repositories/{created['id']}")).status_code == 404
    assert await db_session.scalar(text("SELECT has_access FROM repository_access")) is False

"""Staying signed in, and signing out.

The test that maps onto the phase's done-criterion is
`test_sign_in_survives_a_refresh_and_ends_on_sign_out`: it walks the whole loop
the way a browser does, carrying only cookies between steps.
"""

from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import httpx
import respx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.cookies import SESSION_COOKIE
from app.crypto import hash_secret
from tests.conftest import ClientFactory

TOKEN = "gho_16C7e42F292c6912E7710c838347Ae178B4a"
VIEWER = {
    "node_id": "MDQ6VXNlcjU4Mw==",
    "login": "octocat",
    "avatar_url": "https://avatars.githubusercontent.com/u/583",
    "type": "User",
}


def mock_github() -> None:
    respx.post("https://github.com/login/oauth/access_token").mock(
        return_value=httpx.Response(200, json={"access_token": TOKEN, "scope": "read:user"})
    )
    respx.get("https://api.github.com/user").mock(return_value=httpx.Response(200, json=VIEWER))


async def sign_in(client: httpx.AsyncClient) -> None:
    """Complete a real sign-in, leaving the session cookie on the client."""
    started = await client.get("/api/auth/login")
    state = parse_qs(urlparse(started.headers["location"]).query)["state"][0]
    await client.get("/api/auth/callback", params={"code": "abc123", "state": state})


# --- not signed in ----------------------------------------------------------


async def test_me_requires_a_session(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/me")
    assert response.status_code == 401


async def test_me_rejects_an_unknown_cookie(client: httpx.AsyncClient) -> None:
    client.cookies.set(SESSION_COOKIE, "not-a-real-session", domain=client.base_url.host)
    response = await client.get("/api/me")
    assert response.status_code == 401


# --- signed in --------------------------------------------------------------


@respx.mock
async def test_me_returns_the_signed_in_identity(client: httpx.AsyncClient) -> None:
    mock_github()
    await sign_in(client)

    response = await client.get("/api/me")
    assert response.status_code == 200
    assert response.json() == {
        "login": "octocat",
        "avatar_url": "https://avatars.githubusercontent.com/u/583",
        "scopes": "read:user",
    }


@respx.mock
async def test_me_does_not_call_github(client: httpx.AsyncClient) -> None:
    """Identity is served from our database.

    Calling /user on every page load would spend rate-limit budget re-fetching a
    login we already stored, and would tie the dashboard's responsiveness to
    GitHub's.
    """
    mock_github()
    await sign_in(client)
    calls_after_sign_in = respx.calls.call_count

    await client.get("/api/me")
    await client.get("/api/me")

    assert respx.calls.call_count == calls_after_sign_in


@respx.mock
async def test_me_records_when_the_session_was_last_used(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    mock_github()
    await sign_in(client)
    assert await db_session.scalar(text("SELECT last_seen_at FROM sessions")) is None

    await client.get("/api/me")
    assert await db_session.scalar(text("SELECT last_seen_at FROM sessions")) is not None


@respx.mock
async def test_an_expired_session_is_not_accepted(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """Expiry is absolute, so a session stops working at a time we can state."""
    mock_github()
    await sign_in(client)
    assert (await client.get("/api/me")).status_code == 200

    await db_session.execute(
        text("UPDATE sessions SET expires_at = :t"),
        {"t": datetime.now(UTC) - timedelta(seconds=1)},
    )
    assert (await client.get("/api/me")).status_code == 401


@respx.mock
async def test_session_cookie_is_httponly_and_scoped_to_the_whole_api(
    client: httpx.AsyncClient,
) -> None:
    mock_github()
    started = await client.get("/api/auth/login")
    state = parse_qs(urlparse(started.headers["location"]).query)["state"][0]
    response = await client.get("/api/auth/callback", params={"code": "abc123", "state": state})
    raw = next(c for c in response.headers.get_list("set-cookie") if c.startswith(SESSION_COOKIE))
    assert "HttpOnly" in raw
    assert "Path=/" in raw
    assert "SameSite=lax" in raw.replace("samesite", "SameSite")


# --- signing out ------------------------------------------------------------


@respx.mock
async def test_logout_deletes_the_session_row(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """Signing out must not depend on a cookie quietly expiring later."""
    mock_github()
    await sign_in(client)
    assert await db_session.scalar(text("SELECT count(*) FROM sessions")) == 1

    response = await client.post("/api/auth/logout")
    assert response.status_code == 204
    assert await db_session.scalar(text("SELECT count(*) FROM sessions")) == 0


@respx.mock
async def test_logout_clears_the_cookie(client: httpx.AsyncClient) -> None:
    mock_github()
    await sign_in(client)
    response = await client.post("/api/auth/logout")
    raw = next(c for c in response.headers.get_list("set-cookie") if c.startswith(SESSION_COOKIE))
    assert "Max-Age=0" in raw or "expires=Thu, 01 Jan 1970" in raw


async def test_logout_without_a_session_still_succeeds(
    client: httpx.AsyncClient,
) -> None:
    """A browser holding an unknown cookie must still be able to get rid of it.

    Returning 401 here would leave it stuck with a cookie it cannot clear.
    """
    assert (await client.post("/api/auth/logout")).status_code == 204
    assert (await client.post("/api/auth/logout")).status_code == 204


@respx.mock
async def test_logout_only_ends_the_session_that_asked(
    client: httpx.AsyncClient, client_factory: ClientFactory, db_session: AsyncSession
) -> None:
    """One browser signing out must not sign the user's other browsers out.

    That is what revocation does, and the two are different events.
    """
    mock_github()
    await sign_in(client)
    async with client_factory() as other:
        await sign_in(other)
        assert await db_session.scalar(text("SELECT count(*) FROM sessions")) == 2

        await client.post("/api/auth/logout")
        assert await db_session.scalar(text("SELECT count(*) FROM sessions")) == 1
        assert (await other.get("/api/me")).status_code == 200


# --- the whole loop ---------------------------------------------------------


@respx.mock
async def test_sign_in_survives_a_refresh_and_ends_on_sign_out(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """The phase's done-criterion, walked the way a browser walks it."""
    mock_github()

    assert (await client.get("/api/me")).status_code == 401

    await sign_in(client)
    first = await client.get("/api/me")
    assert first.status_code == 200
    assert first.json()["login"] == "octocat"

    # "Refresh the page": same cookie jar, a fresh request, no re-auth.
    refreshed = await client.get("/api/me")
    assert refreshed.status_code == 200

    cookie = client.cookies[SESSION_COOKIE]
    stored = await db_session.scalar(text("SELECT session_token_hash FROM sessions"))
    assert stored == hash_secret(cookie)

    assert (await client.post("/api/auth/logout")).status_code == 204
    assert (await client.get("/api/me")).status_code == 401

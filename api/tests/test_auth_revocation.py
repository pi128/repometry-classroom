"""What happens when a stored token stops working.

Revocation is not sign-out. Signing out ends one browser's session; revocation
means the user told GitHub to stop trusting this application, so every session
they hold must end. Two tests below assert exactly that difference.
"""

from urllib.parse import parse_qs, urlparse

import httpx
import pytest
import respx
from cryptography.fernet import Fernet
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.cookies import SESSION_COOKIE
from tests.conftest import ClientFactory

TOKEN = "gho_16C7e42F292c6912E7710c838347Ae178B4a"
VIEWER = {
    "node_id": "MDQ6VXNlcjU4Mw==",
    "login": "octocat",
    "avatar_url": "https://avatars.githubusercontent.com/u/583",
    "type": "User",
}


def mock_sign_in() -> None:
    respx.post("https://github.com/login/oauth/access_token").mock(
        return_value=httpx.Response(200, json={"access_token": TOKEN, "scope": "read:user"})
    )
    respx.get("https://api.github.com/user").mock(return_value=httpx.Response(200, json=VIEWER))


async def sign_in(client: httpx.AsyncClient) -> None:
    started = await client.get("/api/auth/login")
    state = parse_qs(urlparse(started.headers["location"]).query)["state"][0]
    await client.get("/api/auth/callback", params={"code": "abc123", "state": state})


@respx.mock
async def test_refresh_updates_the_profile(client: httpx.AsyncClient) -> None:
    mock_sign_in()
    await sign_in(client)

    respx.get("https://api.github.com/user").mock(
        return_value=httpx.Response(200, json={**VIEWER, "login": "the-octocat"})
    )
    response = await client.post("/api/me/refresh")
    assert response.status_code == 200
    assert response.json()["login"] == "the-octocat"
    assert (await client.get("/api/me")).json()["login"] == "the-octocat"


@respx.mock
async def test_a_401_from_github_clears_the_stored_token(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    mock_sign_in()
    await sign_in(client)

    respx.get("https://api.github.com/user").mock(return_value=httpx.Response(401))
    response = await client.post("/api/me/refresh")

    assert response.status_code == 401
    stored = await db_session.scalar(text("SELECT access_token_encrypted FROM users"))
    assert stored is None
    assert await db_session.scalar(text("SELECT token_scopes FROM users")) is None


@respx.mock
async def test_revocation_keeps_the_user_row(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """Identity survives so signing in again resumes rather than restarts."""
    mock_sign_in()
    await sign_in(client)
    respx.get("https://api.github.com/user").mock(return_value=httpx.Response(401))
    await client.post("/api/me/refresh")

    assert await db_session.scalar(text("SELECT count(*) FROM users")) == 1
    assert await db_session.scalar(text("SELECT count(*) FROM github_actors")) == 1


@respx.mock
async def test_revocation_ends_every_session_not_just_this_one(
    client: httpx.AsyncClient, client_factory: ClientFactory, db_session: AsyncSession
) -> None:
    """The contrast with sign-out.

    The user told GitHub to stop trusting this application. Honouring that in
    only the tab that happened to notice would be a strange reading of it.
    """
    mock_sign_in()
    await sign_in(client)
    async with client_factory() as other:
        await sign_in(other)
        assert await db_session.scalar(text("SELECT count(*) FROM sessions")) == 2

        respx.get("https://api.github.com/user").mock(return_value=httpx.Response(401))
        await client.post("/api/me/refresh")

        assert await db_session.scalar(text("SELECT count(*) FROM sessions")) == 0
        assert (await other.get("/api/me")).status_code == 401


@respx.mock
async def test_the_browser_is_told_to_drop_its_cookie(
    client: httpx.AsyncClient,
) -> None:
    mock_sign_in()
    await sign_in(client)
    respx.get("https://api.github.com/user").mock(return_value=httpx.Response(401))

    response = await client.post("/api/me/refresh")
    raw = response.headers.get("set-cookie", "")
    assert SESSION_COOKIE in raw
    assert "Max-Age=0" in raw or "expires=Thu, 01 Jan 1970" in raw


@respx.mock
async def test_after_revocation_the_session_is_gone(client: httpx.AsyncClient) -> None:
    mock_sign_in()
    await sign_in(client)
    respx.get("https://api.github.com/user").mock(return_value=httpx.Response(401))
    await client.post("/api/me/refresh")
    assert (await client.get("/api/me")).status_code == 401


@respx.mock
async def test_an_undecryptable_token_is_treated_the_same_way(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A rotated TOKEN_ENCRYPTION_KEY leaves ciphertext nobody can read.

    Our problem rather than the user's, but the remedy is the same: the token is
    unusable, so drop it and ask them to sign in again. GitHub is never called.
    """
    mock_sign_in()
    await sign_in(client)

    from app.config import get_settings
    from app.crypto import reset_fernet_cache

    monkeypatch.setenv("TOKEN_ENCRYPTION_KEY", Fernet.generate_key().decode())
    get_settings.cache_clear()
    reset_fernet_cache()

    calls_before = respx.calls.call_count
    response = await client.post("/api/me/refresh")

    assert response.status_code == 401
    assert respx.calls.call_count == calls_before, "GitHub must not be called"
    assert await db_session.scalar(text("SELECT access_token_encrypted FROM users")) is None


@respx.mock
async def test_github_being_unreachable_does_not_sign_the_user_out(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """A 500 from GitHub is not evidence the token is bad.

    Clearing a good token because GitHub had a bad minute would sign everyone out
    during an outage and force a re-auth none of them needed.
    """
    mock_sign_in()
    await sign_in(client)

    respx.get("https://api.github.com/user").mock(return_value=httpx.Response(503))
    response = await client.post("/api/me/refresh")

    assert response.status_code == 502
    assert await db_session.scalar(text("SELECT access_token_encrypted FROM users")) is not None
    assert (await client.get("/api/me")).status_code == 200, "still signed in"


async def test_refresh_requires_a_session(client: httpx.AsyncClient) -> None:
    assert (await client.post("/api/me/refresh")).status_code == 401

"""Completing the OAuth flow.

The four rejection tests are the ones the phase is graded on: a callback that did
not come from a sign-in this browser started must not produce a session. Each
covers a different way an attacker might have half of what they need.
"""

from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import httpx
import respx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.cookies import SESSION_COOKIE, TXN_COOKIE, TXN_COOKIE_PATH
from app.crypto import decrypt_token, hash_secret

TOKEN = "gho_16C7e42F292c6912E7710c838347Ae178B4a"

VIEWER = {
    "node_id": "MDQ6VXNlcjU4Mw==",
    "login": "octocat",
    "avatar_url": "https://avatars.githubusercontent.com/u/583",
    "type": "User",
}


def mock_github(token: str = TOKEN, scope: str = "read:user") -> None:
    respx.post("https://github.com/login/oauth/access_token").mock(
        return_value=httpx.Response(
            200, json={"access_token": token, "scope": scope, "token_type": "bearer"}
        )
    )
    respx.get("https://api.github.com/user").mock(return_value=httpx.Response(200, json=VIEWER))


async def begin(client: httpx.AsyncClient, **params: str) -> tuple[str, str]:
    """Start a real sign-in and return its (state, txn)."""
    response = await client.get("/api/auth/login", params=params)
    state = parse_qs(urlparse(response.headers["location"]).query)["state"][0]
    return state, response.cookies[TXN_COOKIE]


def send_txn(client: httpx.AsyncClient, txn: str | None) -> None:
    """Put exactly one txn cookie (or none) on the client.

    httpx deprecates per-request cookies because their persistence is ambiguous,
    so the jar is set explicitly instead -- which also means a test asking for
    "no cookie" really sends none, rather than one left over from the login call.
    """
    client.cookies.clear()
    if txn is not None:
        client.cookies.set(TXN_COOKIE, txn, domain=client.base_url.host, path=TXN_COOKIE_PATH)


async def finish(
    client: httpx.AsyncClient, state: str, txn: str | None, code: str = "abc123"
) -> httpx.Response:
    send_txn(client, txn)
    return await client.get("/api/auth/callback", params={"code": code, "state": state})


# --- the happy path ---------------------------------------------------------


@respx.mock
async def test_successful_sign_in_creates_actor_user_and_session(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    mock_github()
    state, txn = await begin(client)
    response = await finish(client, state, txn)

    assert response.status_code == 302
    assert response.headers["location"] == "http://localhost:5173"

    counts = (
        await db_session.execute(
            text(
                "SELECT (SELECT count(*) FROM github_actors), "
                "(SELECT count(*) FROM users), (SELECT count(*) FROM sessions)"
            )
        )
    ).one()
    assert counts == (1, 1, 1)


@respx.mock
async def test_session_cookie_matches_the_stored_hash(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    mock_github()
    state, txn = await begin(client)
    response = await finish(client, state, txn)

    cookie = response.cookies[SESSION_COOKIE]
    stored = await db_session.scalar(text("SELECT session_token_hash FROM sessions"))
    assert stored == hash_secret(cookie)
    assert cookie not in (stored or ""), "the raw token must not be in the database"


@respx.mock
async def test_stored_token_is_encrypted(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    mock_github()
    state, txn = await begin(client)
    await finish(client, state, txn)

    raw = await db_session.scalar(text("SELECT access_token_encrypted FROM users"))
    assert raw is not None
    assert TOKEN.encode() not in bytes(raw)
    assert decrypt_token(bytes(raw)) == TOKEN


@respx.mock
async def test_txn_cookie_is_cleared_after_use(client: httpx.AsyncClient) -> None:
    """The single-use cookie must not linger in the browser."""
    mock_github()
    state, txn = await begin(client)
    response = await finish(client, state, txn)
    set_cookies = response.headers.get_list("set-cookie")
    cleared = [c for c in set_cookies if c.startswith(f"{TXN_COOKIE}=")]
    assert cleared and ("Max-Age=0" in cleared[0] or "expires=Thu, 01 Jan 1970" in cleared[0])


@respx.mock
async def test_redirect_target_is_honoured(client: httpx.AsyncClient) -> None:
    mock_github()
    state, txn = await begin(client, redirect_to="/repos/octocat/hello")
    response = await finish(client, state, txn)
    assert response.headers["location"] == "http://localhost:5173/repos/octocat/hello"


# --- the rejections ---------------------------------------------------------


@respx.mock
async def test_forged_state_is_rejected(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """An attacker who invents a state has nothing we ever issued."""
    mock_github()
    _, txn = await begin(client)
    response = await finish(client, "a-state-we-never-issued", txn)
    assert response.status_code == 400
    assert await db_session.scalar(text("SELECT count(*) FROM sessions")) == 0


@respx.mock
async def test_state_without_the_browser_cookie_is_rejected(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """The login-CSRF case.

    An attacker starts their own sign-in, obtains a real state, and feeds it to a
    victim. Without the txn cookie -- which they cannot set on the victim's
    browser -- the callback must refuse, or the victim silently ends up signed
    into the attacker's account.
    """
    mock_github()
    state, _ = await begin(client)
    response = await finish(client, state, txn=None)
    assert response.status_code == 400
    assert await db_session.scalar(text("SELECT count(*) FROM sessions")) == 0


@respx.mock
async def test_state_with_the_wrong_cookie_is_rejected(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    mock_github()
    state, _ = await begin(client)
    _, other_txn = await begin(client)
    response = await finish(client, state, other_txn)
    assert response.status_code == 400
    assert await db_session.scalar(text("SELECT count(*) FROM sessions")) == 0


@respx.mock
async def test_state_cannot_be_replayed(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    mock_github()
    state, txn = await begin(client)
    assert (await finish(client, state, txn)).status_code == 302
    assert (await finish(client, state, txn)).status_code == 400
    assert await db_session.scalar(text("SELECT count(*) FROM sessions")) == 1


@respx.mock
async def test_expired_state_is_rejected(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    mock_github()
    state, txn = await begin(client)
    await db_session.execute(
        text("UPDATE oauth_states SET expires_at = :t"),
        {"t": datetime.now(UTC) - timedelta(seconds=1)},
    )
    response = await finish(client, state, txn)
    assert response.status_code == 400
    assert await db_session.scalar(text("SELECT count(*) FROM sessions")) == 0


# --- GitHub's failure modes -------------------------------------------------


@respx.mock
async def test_user_cancelling_on_github_is_not_an_error(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    mock_github()
    state, txn = await begin(client)
    send_txn(client, txn)
    response = await client.get(
        "/api/auth/callback", params={"state": state, "error": "access_denied"}
    )
    assert response.status_code == 302
    assert response.headers["location"] == "http://localhost:5173?auth=denied"
    assert await db_session.scalar(text("SELECT count(*) FROM users")) == 0


@respx.mock
async def test_token_exchange_error_inside_a_200_is_caught(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """GitHub answers this endpoint with HTTP 200 even when it fails.

    Trusting the status code here would store the string "None" as somebody's
    access token and surface it as a mystery 401 at the first API call.
    """
    respx.post("https://github.com/login/oauth/access_token").mock(
        return_value=httpx.Response(
            200,
            json={
                "error": "bad_verification_code",
                "error_description": "The code passed is incorrect or expired.",
            },
        )
    )
    state, txn = await begin(client)
    response = await finish(client, state, txn)

    assert response.status_code == 302
    assert response.headers["location"] == "http://localhost:5173?auth=failed"
    assert await db_session.scalar(text("SELECT count(*) FROM users")) == 0


@respx.mock
async def test_a_token_rejected_during_sign_in_fails_the_sign_in_cleanly(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """A 401 on the very first call is a failed sign-in, not a revocation.

    There is no stored token to clear and no session to end -- the user has just
    this moment granted access. So it takes the same path as any other GitHub
    failure: back to the frontend with auth=failed, rather than a stack trace.

    (TokenRevokedError subclasses GithubError, which is what routes it here. The
    distinction still holds where it matters: /api/me/refresh catches
    TokenRevokedError first, because there it means clear the stored token.)
    """
    respx.post("https://github.com/login/oauth/access_token").mock(
        return_value=httpx.Response(200, json={"access_token": TOKEN, "scope": ""})
    )
    respx.get("https://api.github.com/user").mock(return_value=httpx.Response(401))

    state, txn = await begin(client)
    response = await finish(client, state, txn)

    assert response.status_code == 302
    assert response.headers["location"] == "http://localhost:5173?auth=failed"
    assert await db_session.scalar(text("SELECT count(*) FROM sessions")) == 0
    assert await db_session.scalar(text("SELECT count(*) FROM users")) == 0


# --- identity ---------------------------------------------------------------


@respx.mock
async def test_signing_in_twice_reuses_one_user(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    mock_github()
    for _ in range(2):
        state, txn = await begin(client)
        assert (await finish(client, state, txn)).status_code == 302

    users = await db_session.scalar(text("SELECT count(*) FROM users"))
    sessions = await db_session.scalar(text("SELECT count(*) FROM sessions"))
    assert users == 1, "one account per GitHub identity"
    assert sessions == 2, "but each sign-in is its own session"


@respx.mock
async def test_a_renamed_account_updates_rather_than_duplicates(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """The node ID is stable across a rename; the login is not."""
    mock_github()
    state, txn = await begin(client)
    await finish(client, state, txn)

    respx.get("https://api.github.com/user").mock(
        return_value=httpx.Response(200, json={**VIEWER, "login": "the-octocat"})
    )
    state, txn = await begin(client)
    await finish(client, state, txn)

    rows = list(await db_session.execute(text("SELECT login FROM github_actors")))
    assert rows == [("the-octocat",)]

"""Starting the OAuth flow.

The assertions that matter are about what is stored and what is handed out: the
raw secrets must not be in the database, and the cookie must be provably tied to
the row.
"""

from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.cookies import TXN_COOKIE
from app.crypto import hash_secret
from tests.conftest import ClientFactory


async def start_login(client: httpx.AsyncClient, **params: str) -> httpx.Response:
    return await client.get("/api/auth/login", params=params)


def authorize_params(response: httpx.Response) -> dict[str, list[str]]:
    return parse_qs(urlparse(response.headers["location"]).query)


async def test_redirects_to_github_authorize(client: httpx.AsyncClient) -> None:
    response = await start_login(client)
    assert response.status_code == 302
    location = response.headers["location"]
    assert location.startswith("https://github.com/login/oauth/authorize?")


async def test_requests_only_the_read_user_scope(client: httpx.AsyncClient) -> None:
    """ADR 0003: `public_repo` is a write scope and we are read-only."""
    params = authorize_params(await start_login(client))
    assert params["scope"] == ["read:user"]
    assert "repo" not in params["scope"][0]


async def test_sends_client_id_callback_and_state(client: httpx.AsyncClient) -> None:
    params = authorize_params(await start_login(client))
    assert params["client_id"] == ["test-client-id"]
    assert params["redirect_uri"] == ["http://localhost:8000/api/auth/callback"]
    assert len(params["state"][0]) >= 32
    assert params["allow_signup"] == ["false"]


async def test_sets_an_httponly_txn_cookie(client: httpx.AsyncClient) -> None:
    response = await start_login(client)
    raw = response.headers["set-cookie"]
    assert raw.startswith(f"{TXN_COOKIE}=")
    assert "HttpOnly" in raw
    assert "SameSite=lax" in raw.replace("samesite", "SameSite")
    assert "Path=/api/auth" in raw


async def test_stores_only_hashes_of_both_secrets(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """Neither the state nor the txn value may be recoverable from the table."""
    response = await start_login(client)
    state = authorize_params(response)["state"][0]
    txn = response.cookies[TXN_COOKIE]

    rows = list(await db_session.execute(text("SELECT state_hash, txn_hash FROM oauth_states")))
    assert len(rows) == 1
    state_hash, txn_hash = rows[0]

    assert state_hash == hash_secret(state)
    assert txn_hash == hash_secret(txn)
    assert state not in state_hash
    assert txn not in txn_hash


async def test_cookie_is_bound_to_the_stored_row(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """The binding is the whole point: the row knows which browser started this.

    Without it, a `state` minted by an attacker's own sign-in could be handed to
    a victim, landing the victim in the attacker's account.
    """
    response = await start_login(client)
    txn = response.cookies[TXN_COOKIE]
    stored = await db_session.scalar(text("SELECT txn_hash FROM oauth_states"))
    assert stored == hash_secret(txn)


async def test_each_attempt_gets_fresh_secrets(client: httpx.AsyncClient) -> None:
    first = await start_login(client)
    second = await start_login(client)
    assert authorize_params(first)["state"] != authorize_params(second)["state"]
    assert first.cookies[TXN_COOKIE] != second.cookies[TXN_COOKIE]


async def test_expired_attempts_are_purged(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """Abandoned sign-ins do not accumulate."""
    await db_session.execute(
        text(
            "INSERT INTO oauth_states (state_hash, txn_hash, expires_at) "
            "VALUES ('old', 'old', now() - interval '1 hour')"
        )
    )
    await start_login(client)
    remaining = await db_session.scalar(
        text("SELECT count(*) FROM oauth_states WHERE state_hash = 'old'")
    )
    assert remaining == 0


@pytest.mark.parametrize(
    ("value", "stored"),
    [
        ("/repos/octocat/hello", "/repos/octocat/hello"),
        ("https://evil.example/steal", None),
        ("//evil.example/steal", None),
        ("http://localhost:5173/ok", None),
    ],
)
async def test_redirect_target_must_be_a_local_path(
    client: httpx.AsyncClient, db_session: AsyncSession, value: str, stored: str | None
) -> None:
    """An unchecked redirect_to would make our sign-in an open redirect.

    `//evil.example` is the one that catches people out: it is a path by the
    letter of a startswith('/') check and a different origin in practice.
    """
    await start_login(client, redirect_to=value)
    actual = await db_session.scalar(text("SELECT redirect_to FROM oauth_states"))
    assert actual == stored


async def test_secure_cookie_is_off_only_in_development(
    monkeypatch: pytest.MonkeyPatch, client_factory: ClientFactory
) -> None:
    """Browsers disagree about Secure cookies over http://localhost.

    The exception is scoped to APP_ENV=dev and nothing else -- `test` and `prod`
    both get Secure, so the relaxation cannot leak into a deployed instance by
    way of an environment nobody thought about.
    """
    from app.config import get_settings

    monkeypatch.setenv("APP_ENV", "dev")
    get_settings.cache_clear()
    async with client_factory() as client:
        assert "Secure" not in (await start_login(client)).headers["set-cookie"]

    for env in ("test", "prod"):
        monkeypatch.setenv("APP_ENV", env)
        get_settings.cache_clear()
        async with client_factory() as client:
            assert "Secure" in (await start_login(client)).headers["set-cookie"], env


async def test_rate_limited_after_the_configured_number_of_attempts(
    monkeypatch: pytest.MonkeyPatch, client_factory: ClientFactory
) -> None:
    monkeypatch.setenv("AUTH_RATE_LIMIT_PER_MINUTE", "3")
    from app.config import get_settings

    get_settings.cache_clear()
    async with client_factory("10.0.0.1") as client:
        for _ in range(3):
            assert (await start_login(client)).status_code == 302
        blocked = await start_login(client)
    assert blocked.status_code == 429
    assert int(blocked.headers["retry-after"]) >= 1


async def test_rate_limit_is_per_client_address(
    monkeypatch: pytest.MonkeyPatch, client_factory: ClientFactory
) -> None:
    """One noisy address must not lock everybody else out."""
    monkeypatch.setenv("AUTH_RATE_LIMIT_PER_MINUTE", "2")
    from app.config import get_settings

    get_settings.cache_clear()
    async with client_factory("10.0.0.2") as noisy:
        for _ in range(2):
            await start_login(noisy)
        assert (await start_login(noisy)).status_code == 429
    async with client_factory("10.0.0.3") as other:
        assert (await start_login(other)).status_code == 302

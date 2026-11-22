"""Renewing an expiring GitHub token.

With expiring tokens on, GitHub's access token lasts eight hours. Before this,
the refresh token was dropped at sign-in, so eight hours after anyone signed in
every scheduled sync failed with a 401 until they signed in again.
"""

from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
import respx
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.revocation import NoUsableTokenError, TokenRefreshFailedError, resolve_token
from app.crypto import decrypt_token
from app.models import User

TOKEN_URL = "https://github.com/login/oauth/access_token"
FIRST = "ghu_first0000000000000000000000000000"
FIRST_REFRESH = "ghr_first0000000000000000000000000000000000000000000000000000000000000000000"
SECOND = "ghu_second000000000000000000000000000"
SECOND_REFRESH = "ghr_second000000000000000000000000000000000000000000000000000000000000000000"
EIGHT_HOURS = 28_800
VIEWER = {
    "node_id": "MDQ6VXNlcjU4Mw==",
    "login": "octocat",
    "avatar_url": "https://avatars.githubusercontent.com/u/583",
    "type": "User",
}


def issued(access: str, refresh: str) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "access_token": access,
            "expires_in": EIGHT_HOURS,
            "refresh_token": refresh,
            "refresh_token_expires_in": 15_897_600,
            "scope": "read:user",
            "token_type": "bearer",
        },
    )


async def sign_in(client: httpx.AsyncClient) -> None:
    respx.post(TOKEN_URL).mock(return_value=issued(FIRST, FIRST_REFRESH))
    respx.get("https://api.github.com/user").mock(return_value=httpx.Response(200, json=VIEWER))
    started = await client.get("/api/auth/login")
    state = parse_qs(urlparse(started.headers["location"]).query)["state"][0]
    await client.get("/api/auth/callback", params={"code": "abc123", "state": state})


async def the_user(db: AsyncSession) -> User:
    user = await db.scalar(select(User))
    assert user is not None
    return user


async def expire(db: AsyncSession, user: User, *, ago: timedelta = timedelta(minutes=1)) -> None:
    user.access_token_expires_at = datetime.now(UTC) - ago
    await db.commit()


@respx.mock
async def test_sign_in_keeps_the_refresh_token_and_when_the_access_token_expires(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    before = datetime.now(UTC)
    await sign_in(client)
    user = await the_user(db_session)

    assert user.refresh_token_encrypted is not None
    assert FIRST_REFRESH.encode() not in user.refresh_token_encrypted
    assert decrypt_token(user.refresh_token_encrypted) == FIRST_REFRESH
    assert user.access_token_expires_at is not None
    lifetime = user.access_token_expires_at - before
    assert timedelta(hours=7, minutes=59) < lifetime <= timedelta(hours=8, seconds=5)


@respx.mock
async def test_an_expired_token_is_renewed_and_both_new_tokens_are_stored(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    await sign_in(client)
    user = await the_user(db_session)
    await expire(db_session, user)

    renew = respx.post(TOKEN_URL).mock(return_value=issued(SECOND, SECOND_REFRESH))
    token = await resolve_token(db_session, user)

    assert token == SECOND
    sent = parse_qs(renew.calls.last.request.content.decode())
    assert sent["grant_type"] == ["refresh_token"]
    assert sent["refresh_token"] == [FIRST_REFRESH]
    # Refresh tokens are single use: the new one must replace the old.
    assert decrypt_token(user.refresh_token_encrypted or b"") == SECOND_REFRESH
    assert user.access_token_expires_at is not None
    assert user.access_token_expires_at > datetime.now(UTC) + timedelta(hours=7)


@respx.mock
async def test_a_token_about_to_expire_is_renewed_before_it_does(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    await sign_in(client)
    user = await the_user(db_session)
    user.access_token_expires_at = datetime.now(UTC) + timedelta(minutes=2)
    await db_session.commit()

    respx.post(TOKEN_URL).mock(return_value=issued(SECOND, SECOND_REFRESH))
    assert await resolve_token(db_session, user) == SECOND


@respx.mock
async def test_a_fresh_token_is_used_as_is(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    await sign_in(client)
    user = await the_user(db_session)

    calls = len(respx.calls)
    assert await resolve_token(db_session, user) == FIRST
    assert len(respx.calls) == calls, "a token with hours left must not be refreshed"


@respx.mock
async def test_a_refused_refresh_token_signs_the_user_out(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    await sign_in(client)
    user = await the_user(db_session)
    await expire(db_session, user)

    respx.post(TOKEN_URL).mock(
        return_value=httpx.Response(
            200, json={"error": "bad_refresh_token", "error_description": "expired"}
        )
    )
    with pytest.raises(NoUsableTokenError) as raised:
        await resolve_token(db_session, user)

    assert not isinstance(raised.value, TokenRefreshFailedError)
    assert user.access_token_encrypted is None
    assert user.refresh_token_encrypted is None
    assert await db_session.scalar(text("SELECT count(*) FROM sessions")) == 0


@respx.mock
async def test_github_being_unreachable_during_a_refresh_signs_nobody_out(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    await sign_in(client)
    user = await the_user(db_session)
    await expire(db_session, user)

    respx.post(TOKEN_URL).mock(side_effect=httpx.ConnectTimeout("no route"))
    with pytest.raises(TokenRefreshFailedError):
        await resolve_token(db_session, user)

    user = await the_user(db_session)
    assert decrypt_token(user.refresh_token_encrypted or b"") == FIRST_REFRESH
    assert await db_session.scalar(text("SELECT count(*) FROM sessions")) == 1


@respx.mock
async def test_the_repository_list_does_not_sign_out_when_github_is_unreachable_for_a_refresh(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """The list revalidates access, which renews the token first. A network
    failure there is GitHub being down, not a revocation: answer 502, keep the
    session and the refresh token."""
    await sign_in(client)
    await expire(db_session, await the_user(db_session))

    respx.post(TOKEN_URL).mock(side_effect=httpx.ConnectTimeout("no route"))
    response = await client.get("/api/repositories")

    assert response.status_code == 502
    assert "set-cookie" not in response.headers
    assert await db_session.scalar(text("SELECT count(*) FROM sessions")) == 1
    user = await the_user(db_session)
    assert decrypt_token(user.refresh_token_encrypted or b"") == FIRST_REFRESH


@respx.mock
async def test_the_profile_refresh_renews_an_expired_token_instead_of_signing_out(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    await sign_in(client)
    await expire(db_session, await the_user(db_session))

    respx.post(TOKEN_URL).mock(return_value=issued(SECOND, SECOND_REFRESH))
    profile = respx.get("https://api.github.com/user").mock(
        return_value=httpx.Response(200, json=VIEWER)
    )
    response = await client.post("/api/me/refresh")

    assert response.status_code == 200
    assert profile.calls.last.request.headers["authorization"] == f"Bearer {SECOND}"


@respx.mock
async def test_a_token_from_an_app_without_expiry_is_never_refreshed(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    respx.post(TOKEN_URL).mock(
        return_value=httpx.Response(200, json={"access_token": FIRST, "scope": "read:user"})
    )
    respx.get("https://api.github.com/user").mock(return_value=httpx.Response(200, json=VIEWER))
    started = await client.get("/api/auth/login")
    state = parse_qs(urlparse(started.headers["location"]).query)["state"][0]
    await client.get("/api/auth/callback", params={"code": "abc123", "state": state})
    user = await the_user(db_session)

    assert user.refresh_token_encrypted is None
    assert user.access_token_expires_at is None
    calls = len(respx.calls)
    assert await resolve_token(db_session, user) == FIRST
    assert len(respx.calls) == calls


@respx.mock
async def test_a_token_renewed_elsewhere_meanwhile_is_used_not_renewed_again(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """GitHub refresh tokens are single use, so a second refresh would be refused.

    Stands in for the race: this copy of the user still says "expired", while
    the database already holds the pair another request just stored.
    """
    from app.crypto import encrypt_token

    await sign_in(client)
    user = await the_user(db_session)
    await expire(db_session, user)
    await db_session.execute(
        text(
            "UPDATE users SET access_token_encrypted = :token, "
            "access_token_expires_at = now() + interval '8 hours'"
        ),
        {"token": encrypt_token(SECOND)},
    )

    calls = len(respx.calls)
    assert await resolve_token(db_session, user) == SECOND
    assert len(respx.calls) == calls

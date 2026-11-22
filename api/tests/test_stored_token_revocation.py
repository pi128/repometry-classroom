"""Stored-token 401s clear every local session; transient failures do not."""

from typing import Any

import httpx
import pytest
import respx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.auth.cookies import SESSION_COOKIE
from app.auth.sessions import create_session
from app.config import get_settings
from app.db import get_engine
from app.github.errors import GithubError, TokenRevokedError
from app.models import User
from app.scheduler import sync_due_repositories
from tests.test_repositories import limits, mock_sign_in, repo_payload, sign_in


@pytest.mark.parametrize(
    "boundary",
    ["suggestions", "add", "detail", "metrics", "overview", "contributors", "syncs", "sync"],
)
@respx.mock
async def test_stored_token_401_revokes_every_session(
    client: httpx.AsyncClient, db_session: AsyncSession, boundary: str
) -> None:
    mock_sign_in()
    await sign_in(client)
    user = await db_session.get(User, await db_session.scalar(text("SELECT id FROM users")))
    assert user is not None
    second = await create_session(db_session, get_settings(), user)
    route = respx.get("https://api.github.com/repos/encode/httpx").respond(
        200, json=repo_payload(), headers=limits()
    )
    added = await client.post("/api/repositories", json={"owner": "encode", "name": "httpx"})
    repository_id = added.json()["id"]
    await db_session.execute(
        text("UPDATE repository_access SET verified_at = now() - interval '1 day'")
    )
    await db_session.commit()
    route.respond(401)
    respx.get("https://api.github.com/users/octocat/repos").respond(401)
    if boundary == "suggestions":
        response = await client.get("/api/repositories/suggestions")
    elif boundary == "add":
        response = await client.post("/api/repositories", json={"owner": "encode", "name": "httpx"})
    elif boundary == "sync":
        response = await client.post(f"/api/repositories/{repository_id}/sync")
    else:
        suffix = "" if boundary == "detail" else f"/{boundary}"
        response = await client.get(f"/api/repositories/{repository_id}{suffix}")
    assert response.status_code == 401
    assert any(
        c.startswith(f"{SESSION_COOKIE}=") and "Max-Age=0" in c
        for c in response.headers.get_list("set-cookie")
    )
    assert await db_session.scalar(text("SELECT count(*) FROM sessions")) == 0
    assert await db_session.scalar(text("SELECT access_token_encrypted FROM users")) is None
    client.cookies.set(SESSION_COOKIE, second)
    assert (await client.get("/api/me")).status_code == 401


@pytest.mark.parametrize("revoked", [True, False])
@respx.mock
async def test_sync_boundaries_revoke_only_for_401(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    db_sessionmaker: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
    revoked: bool,
) -> None:
    mock_sign_in()
    await sign_in(client)
    respx.get("https://api.github.com/repos/encode/httpx").respond(
        200, json=repo_payload(), headers=limits()
    )
    await client.post("/api/repositories", json={"owner": "encode", "name": "httpx"})

    async def fail_sync(**kwargs: Any) -> None:
        raise TokenRevokedError("synthetic 401") if revoked else GithubError("synthetic outage")

    monkeypatch.setattr("app.scheduler.run_sync", fail_sync)
    async with httpx.AsyncClient() as http:
        await sync_due_repositories(sessionmaker=db_sessionmaker, engine=get_engine(), http=http)
    assert (
        await db_session.scalar(text("SELECT access_token_encrypted FROM users")) is None
    ) == revoked
    assert (await client.get("/api/me")).status_code == (401 if revoked else 200)


@pytest.mark.parametrize("status", [401, 503])
@respx.mock
async def test_manual_ingestion_401_revokes_but_outage_does_not(
    client: httpx.AsyncClient, db_session: AsyncSession, status: int
) -> None:
    mock_sign_in()
    await sign_in(client)
    route = respx.get("https://api.github.com/repos/encode/httpx").respond(
        200, json=repo_payload(), headers=limits()
    )
    added = await client.post("/api/repositories", json={"owner": "encode", "name": "httpx"})
    route.respond(status)
    response = await client.post(f"/api/repositories/{added.json()['id']}/sync")
    assert response.status_code == (401 if status == 401 else 200)
    if status == 401:
        assert "Max-Age=0" in response.headers["set-cookie"]
    assert (await client.get("/api/me")).status_code == (401 if status == 401 else 200)

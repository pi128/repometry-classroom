"""Expected upstream failures end sign-in cleanly without creating a session."""

import httpx
import pytest
import respx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.cookies import SESSION_COOKIE, TXN_COOKIE
from tests.test_auth_callback import begin, finish


@pytest.mark.parametrize("endpoint", ["token", "viewer"])
@pytest.mark.parametrize("failure", ["timeout", "json", "array", "missing", "wrong_type"])
@respx.mock
async def test_upstream_failures_end_signin(
    client: httpx.AsyncClient, db_session: AsyncSession, endpoint: str, failure: str
) -> None:
    state, txn = await begin(client)
    token = respx.post("https://github.com/login/oauth/access_token").respond(
        200, json={"access_token": "synthetic-access", "scope": "read:user"}
    )
    viewer = respx.get("https://api.github.com/user").respond(
        200, json={"node_id": "synthetic-node", "login": "octocat"}
    )
    route = token if endpoint == "token" else viewer
    if failure == "timeout":
        route.mock(side_effect=httpx.ReadTimeout("synthetic timeout"))
    elif failure == "json":
        route.respond(200, text="invalid json")
    elif failure == "array":
        route.respond(200, json=[])
    elif failure == "missing":
        route.respond(200, json={})
    else:
        route.respond(200, json={"access_token": 123, "node_id": [], "login": {}})
    response = await finish(client, state, txn)
    assert response.status_code == 302
    assert response.headers["location"].endswith("?auth=failed")
    assert SESSION_COOKIE not in response.cookies
    assert any(
        c.startswith(f"{TXN_COOKIE}=") and "Max-Age=0" in c
        for c in response.headers.get_list("set-cookie")
    )
    assert await db_session.scalar(text("SELECT count(*) FROM sessions")) == 0
    assert await db_session.scalar(text("SELECT count(*) FROM oauth_states")) == 0
    assert (await finish(client, state, txn)).status_code == 400


@pytest.mark.parametrize("field,limit", [("node_id", 255), ("login", 255), ("avatar_url", 1024)])
@pytest.mark.parametrize("oversized", [False, True])
@respx.mock
async def test_viewer_fields_respect_storage_bounds(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    field: str,
    limit: int,
    oversized: bool,
) -> None:
    state, txn = await begin(client)
    viewer = {"node_id": "synthetic-node", "login": "octocat", "avatar_url": None}
    viewer[field] = "x" * (limit + int(oversized))
    respx.post("https://github.com/login/oauth/access_token").respond(
        200, json={"access_token": "synthetic-access", "scope": "read:user"}
    )
    respx.get("https://api.github.com/user").respond(200, json=viewer)
    response = await finish(client, state, txn)
    assert response.status_code == 302
    if oversized:
        assert response.headers["location"].endswith("?auth=failed")
        assert SESSION_COOKIE not in response.cookies
        assert await db_session.scalar(text("SELECT count(*) FROM sessions")) == 0
        assert await db_session.scalar(text("SELECT count(*) FROM oauth_states")) == 0
        assert (await finish(client, state, txn)).status_code == 400
    else:
        assert response.headers["location"] == "http://localhost:5173"
        assert SESSION_COOKIE in response.cookies

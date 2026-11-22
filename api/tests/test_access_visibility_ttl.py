"""Hub/list visibility revalidates expired decisions without leaking old access."""

import httpx
import pytest
import respx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from tests.test_repositories import limits, mock_sign_in, repo_payload, sign_in


@pytest.mark.parametrize("path", ["/api/repositories", "/api/hub"])
@pytest.mark.parametrize("upstream_status", [200, 404, 401, 503])
@respx.mock
async def test_aggregate_visibility_revalidates_expired_access(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    path: str,
    upstream_status: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GITHUB_MAX_ATTEMPTS", "1")
    from app.config import get_settings

    get_settings.cache_clear()
    mock_sign_in()
    await sign_in(client)
    route = respx.get("https://api.github.com/repos/encode/httpx").respond(
        200, json=repo_payload(), headers=limits()
    )
    added = await client.post("/api/repositories", json={"owner": "encode", "name": "httpx"})
    assert added.status_code == 201
    # Fresh view is cheap.
    assert (await client.get(path)).status_code == 200
    assert route.call_count == 1
    await db_session.execute(
        text("UPDATE repository_access SET verified_at = now() - interval '15 minutes'")
    )
    route.respond(
        upstream_status, json=repo_payload() if upstream_status == 200 else None, headers=limits()
    )
    response = await client.get(path)
    assert route.call_count == 2
    if upstream_status in {200, 404}:
        assert response.status_code == 200
        rows = response.json() if path == "/api/repositories" else response.json()["repositories"]
        assert len(rows) == (1 if upstream_status == 200 else 0)
        assert (await client.get(path)).status_code == 200
        assert route.call_count == 2, "positive and negative decisions are cached for the TTL"
        # A previously denied repository can return after the negative TTL too.
        await db_session.execute(
            text("UPDATE repository_access SET verified_at = now() - interval '16 minutes'")
        )
        route.respond(200, json=repo_payload(), headers=limits())
        recovered = await client.get(path)
        rows = recovered.json() if path == "/api/repositories" else recovered.json()["repositories"]
        assert len(rows) == 1
        assert route.call_count == 3
    elif upstream_status == 401:
        assert response.status_code == 401
        assert "Max-Age=0" in response.headers["set-cookie"]
        assert await db_session.scalar(text("SELECT count(*) FROM sessions")) == 0
        assert await db_session.scalar(text("SELECT access_token_encrypted FROM users")) is None
    else:
        assert response.status_code == 502
        assert "retry" in response.json()["detail"].lower()
        assert (await client.get("/api/me")).status_code == 200

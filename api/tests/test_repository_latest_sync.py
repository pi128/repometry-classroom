"""Persisted sync outcomes remain visible after the mutation has finished."""

import httpx
import respx
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import SyncRun
from tests.test_metrics_endpoint import _signed_in_with_repo


@respx.mock
async def test_repository_list_returns_latest_run_not_previous_failure(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    repo_id = await _signed_in_with_repo(client)
    assert (await client.get("/api/repositories")).json()[0]["latest_sync"] is None
    for status, stats in [("failed", {}), ("succeeded", {"truncated": ["cap"]}), ("succeeded", {})]:
        run = SyncRun(repository_id=repo_id, trigger="manual", status=status, stats_json=stats)
        db_session.add(run)
        await db_session.flush()
        body = (await client.get("/api/repositories")).json()[0]["latest_sync"]
        assert body["id"] == run.id
        assert body["status"] == status
        assert body["stats"] == stats

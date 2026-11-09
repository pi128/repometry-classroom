"""Capped history walks resume before advancing the incremental frontier."""

from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_engine
from app.github.budget import RateLimitBudget
from app.services.sync import run_sync
from tests.github_mocks import mock_quiet_resources
from tests.test_issue_commit_sync import commit, issue
from tests.test_pull_request_sync import graphql_page, pr_node
from tests.test_scheduler import make_repo, repo_payload

NOW = datetime(2026, 10, 1, tzinfo=UTC)


@pytest.mark.parametrize("resource", ["issues", "commits", "pull_requests"])
@pytest.mark.parametrize("second_cap", [1, 50])
@respx.mock
async def test_capped_history_resumes_without_stranding_older_rows(
    db_session: AsyncSession, resource: str, second_cap: int
) -> None:
    routes = mock_quiet_resources()
    repo = await make_repo(db_session, "encode", "httpx", "R_1", None)
    respx.get("https://api.github.com/repos/encode/httpx").respond(
        200, json=repo_payload("encode", "httpx", "R_1")
    )
    if resource == "pull_requests":

        def graphql(request: httpx.Request) -> httpx.Response:
            import json

            after = json.loads(request.content)["variables"]["after"]
            return (
                graphql_page([pr_node(1, updated=NOW)], has_next=True)
                if after is None
                else graphql_page([pr_node(2, updated=NOW - timedelta(days=10))])
            )

        routes["graphql"].mock(side_effect=graphql)
    else:

        def rest(request: httpx.Request) -> httpx.Response:
            older = request.url.params.get("page") == "2"
            at = NOW - timedelta(days=10) if older else NOW
            body = (
                [issue(2 if older else 1, updated=at)]
                if resource == "issues"
                else [commit(("b" if older else "a") * 40, at=at)]
            )
            # A wrongly advanced since filter excludes the old record.
            if older and request.url.params.get("since"):
                body = []
            since = request.url.params.get("since")
            suffix = "&since=" + since if since else ""
            headers = (
                {}
                if older
                else {
                    "link": (
                        f"<https://api.github.com/repos/encode/httpx/{resource}"
                        f'?page=2{suffix}>; rel="next"'
                    )
                }
            )
            return httpx.Response(200, json=body, headers=headers)

        routes[resource].mock(side_effect=rest)
    async with httpx.AsyncClient() as http:
        for cap in [1, second_cap]:
            await run_sync(
                session=db_session,
                engine=get_engine(),
                http=http,
                token="fake",
                budget=RateLimitBudget(floor=100),
                repository=repo,
                trigger="manual",
                max_pages=cap,
            )
    assert await db_session.scalar(text(f"SELECT count(*) FROM {resource}")) == 2
    assert (
        await db_session.scalar(
            text("SELECT watermark_at FROM sync_cursors WHERE resource=:r"), {"r": resource}
        )
        == NOW
    )

    # Once history is complete, the next walk starts at the head again and
    # updates a record that changed while older history was being imported.
    newer = NOW + timedelta(days=1)
    if resource == "pull_requests":
        routes["graphql"].mock(return_value=graphql_page([pr_node(1, updated=newer)]))
    elif resource == "issues":
        routes[resource].respond(200, json=[issue(1, updated=newer)])
    else:
        routes[resource].respond(200, json=[commit("c" * 40, at=newer)])
    async with httpx.AsyncClient() as http:
        await run_sync(
            session=db_session,
            engine=get_engine(),
            http=http,
            token="fake",
            budget=RateLimitBudget(floor=100),
            repository=repo,
            trigger="manual",
            max_pages=1,
        )
    assert (
        await db_session.scalar(
            text("SELECT watermark_at FROM sync_cursors WHERE resource=:r"), {"r": resource}
        )
        == newer
    )

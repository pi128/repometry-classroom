"""Ingesting issues and commits.

The test that justifies this file is the first one: GitHub's issues endpoint
returns pull requests too, and letting them through would make issue lead time a
blend of two populations that behave nothing alike -- pull requests close far
faster, so the number would look good and be meaningless.
"""

from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import respx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

TOKEN = "gho_16C7e42F292c6912E7710c838347Ae178B4a"
VIEWER = {
    "node_id": "MDQ6VXNlcjU4Mw==",
    "login": "octocat",
    "avatar_url": "https://avatars.githubusercontent.com/u/583",
    "type": "User",
}
NOW = datetime(2026, 8, 30, 12, 0, tzinfo=UTC)


def limits() -> dict[str, str]:
    reset = datetime.now(UTC) + timedelta(minutes=30)
    return {
        "x-ratelimit-limit": "5000",
        "x-ratelimit-remaining": "4900",
        "x-ratelimit-used": "100",
        "x-ratelimit-reset": str(int(reset.timestamp())),
    }


#: "the test did not say" vs "GitHub returned null" -- a None default cannot tell
#: them apart, and null is the case worth testing.
UNSET: Any = object()


def rest_user(login: str, *, bot: bool = False) -> dict[str, Any]:
    return {
        "node_id": f"U_{login}",
        "login": login,
        "avatar_url": f"https://avatars.example/{login}",
        "type": "Bot" if bot else "User",
    }


def issue(
    number: int,
    *,
    updated: datetime = NOW,
    state: str = "closed",
    reason: str | None = "completed",
    user: dict[str, Any] | None = UNSET,
    as_pull_request: bool = False,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "node_id": f"I_{number}",
        "number": number,
        "state": state,
        "state_reason": reason,
        "user": rest_user("reporter") if user is UNSET else user,
        "created_at": (updated - timedelta(days=5)).isoformat(),
        "closed_at": updated.isoformat() if state == "closed" else None,
        "updated_at": updated.isoformat(),
    }
    if as_pull_request:
        body["pull_request"] = {"url": "https://api.github.com/pulls/1"}
    return body


def commit(
    sha: str,
    *,
    at: datetime = NOW,
    parents: int = 1,
    linked: dict[str, Any] | None = None,
    email: str = "someone@example.com",
) -> dict[str, Any]:
    return {
        "sha": sha,
        "author": linked,
        "parents": [{"sha": f"p{i}"} for i in range(parents)],
        "commit": {
            "author": {"name": "Some One", "email": email, "date": at.isoformat()},
            "committer": {"name": "Some One", "email": email, "date": at.isoformat()},
        },
    }


def empty_graphql() -> None:
    respx.post("https://api.github.com/graphql").mock(
        return_value=httpx.Response(
            200,
            json={
                "data": {
                    "rateLimit": {
                        "limit": 5000,
                        "cost": 1,
                        "remaining": 4900,
                        "resetAt": (datetime.now(UTC) + timedelta(minutes=30)).isoformat(),
                        "nodeCount": 0,
                    },
                    "repository": {
                        "pullRequests": {
                            "pageInfo": {"hasNextPage": False, "endCursor": None},
                            "nodes": [],
                        }
                    },
                }
            },
        )
    )


def mock_base(
    *, issues: list[Any] | None = None, commits: list[Any] | None = None
) -> dict[str, Any]:
    """Register every route a sync touches, and hand them back.

    Returning them matters: calling respx.get() again for the same path adds a
    *second* route rather than replacing the first, and the new one answers with
    an empty body that fails to parse as JSON.
    """
    empty_graphql()
    respx.post("https://github.com/login/oauth/access_token").mock(
        return_value=httpx.Response(200, json={"access_token": TOKEN, "scope": "read:user"})
    )
    respx.get("https://api.github.com/user").mock(return_value=httpx.Response(200, json=VIEWER))
    repo_route = respx.get("https://api.github.com/repos/encode/httpx").mock(
        return_value=httpx.Response(
            200,
            json={
                "node_id": "R_kgDOAbc",
                "name": "httpx",
                "owner": {"login": "encode"},
                "default_branch": "master",
                "private": False,
            },
            headers={"etag": 'W/"r"', **limits()},
        )
    )
    issue_route = respx.get(host="api.github.com", path="/repos/encode/httpx/issues").mock(
        return_value=httpx.Response(200, json=issues or [], headers=limits())
    )
    commit_route = respx.get(host="api.github.com", path="/repos/encode/httpx/commits").mock(
        return_value=httpx.Response(200, json=commits or [], headers=limits())
    )
    language_route = respx.get(host="api.github.com", path="/repos/encode/httpx/languages").mock(
        return_value=httpx.Response(200, json={"Python": 10}, headers=limits())
    )
    contributor_route = respx.get(
        host="api.github.com", path="/repos/encode/httpx/contributors"
    ).mock(return_value=httpx.Response(204, headers=limits()))
    return {
        "repository": repo_route,
        "issues": issue_route,
        "commits": commit_route,
        "languages": language_route,
        "contributors": contributor_route,
    }


async def sign_in_and_add(client: httpx.AsyncClient) -> int:
    started = await client.get("/api/auth/login")
    state = parse_qs(urlparse(started.headers["location"]).query)["state"][0]
    await client.get("/api/auth/callback", params={"code": "abc", "state": state})
    created = await client.post("/api/repositories", json={"owner": "encode", "name": "httpx"})
    return int(created.json()["id"])


# --- issues ------------------------------------------------------------------


@respx.mock
async def test_pull_requests_returned_by_the_issues_endpoint_are_not_stored(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """Every pull request is also an issue in GitHub's data model.

    Letting them through blends two populations that behave nothing alike, and
    the resulting lead time looks better than reality.
    """
    mock_base(issues=[issue(1), issue(2, as_pull_request=True), issue(3)])
    repository_id = await sign_in_and_add(client)

    body = (await client.post(f"/api/repositories/{repository_id}/sync")).json()

    assert await db_session.scalar(text("SELECT count(*) FROM issues")) == 2
    assert body["stats"]["resources"]["issues"]["pull_requests_skipped"] == 1


@respx.mock
async def test_issues_are_stored_with_their_close_reason(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """Lead time counts completed work; abandoned work is not delivery.

    Averaging the two makes a team look faster the more it drops.
    """
    mock_base(
        issues=[
            issue(1, reason="completed"),
            issue(2, reason="not_planned"),
            issue(3, state="open", reason=None),
        ]
    )
    repository_id = await sign_in_and_add(client)
    await client.post(f"/api/repositories/{repository_id}/sync")

    result = await db_session.execute(text("SELECT number, closed_reason FROM issues"))
    rows: dict[int, str | None] = dict(result.all())  # type: ignore[arg-type]
    assert rows == {1: "completed", 2: "not_planned", 3: None}


@respx.mock
async def test_an_issue_from_a_deleted_account_is_kept(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    mock_base(issues=[issue(1, user=None)])
    repository_id = await sign_in_and_add(client)
    await client.post(f"/api/repositories/{repository_id}/sync")

    assert await db_session.scalar(text("SELECT count(*) FROM issues")) == 1
    assert await db_session.scalar(text("SELECT author_id FROM issues")) is None


@respx.mock
async def test_re_syncing_issues_creates_no_duplicates(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    mock_base(issues=[issue(1), issue(2)])
    repository_id = await sign_in_and_add(client)

    for _ in range(3):
        await client.post(f"/api/repositories/{repository_id}/sync")

    assert await db_session.scalar(text("SELECT count(*) FROM issues")) == 2


@respx.mock
async def test_the_second_issue_sync_sends_since(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """Unlike /pulls, this endpoint honours it -- so the second read is narrow."""
    route = mock_base(issues=[issue(1)])["issues"]
    repository_id = await sign_in_and_add(client)

    await client.post(f"/api/repositories/{repository_id}/sync")
    await client.post(f"/api/repositories/{repository_id}/sync")

    assert "since" not in route.calls[0].request.url.params
    assert "since" in route.calls[-1].request.url.params


# --- commits -----------------------------------------------------------------


@respx.mock
async def test_commits_are_stored_with_merges_flagged(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """Merges are flagged rather than dropped.

    Excluding them belongs to the metric, not to ingestion; discarding them here
    would make that choice unrevisable.
    """
    mock_base(
        commits=[
            commit("a" * 40, linked=rest_user("octocat")),
            commit("b" * 40, parents=2, linked=rest_user("octocat")),
        ]
    )
    repository_id = await sign_in_and_add(client)
    body = (await client.post(f"/api/repositories/{repository_id}/sync")).json()

    assert await db_session.scalar(text("SELECT count(*) FROM commits")) == 2
    assert await db_session.scalar(text("SELECT count(*) FROM commits WHERE is_merge")) == 1
    assert body["stats"]["resources"]["commits"]["merges"] == 1


@respx.mock
async def test_a_commit_with_no_linkable_account_keeps_its_email(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """A large share of commits cannot be matched to a GitHub user.

    Requiring one would mean dropping them or inventing identities, and commit
    frequency is the metric most likely to be checked by eye.
    """
    mock_base(commits=[commit("c" * 40, linked=None, email="nobody@example.com")])
    repository_id = await sign_in_and_add(client)
    body = (await client.post(f"/api/repositories/{repository_id}/sync")).json()

    row = (await db_session.execute(text("SELECT author_id, author_email FROM commits"))).one()
    assert row == (None, "nobody@example.com")
    assert body["stats"]["resources"]["commits"]["unlinked_authors"] == 1


@respx.mock
async def test_commits_are_read_from_the_default_branch(
    client: httpx.AsyncClient,
) -> None:
    route = mock_base(commits=[commit("d" * 40)])["commits"]
    repository_id = await sign_in_and_add(client)

    await client.post(f"/api/repositories/{repository_id}/sync")

    assert route.calls[0].request.url.params["sha"] == "master"


@respx.mock
async def test_re_syncing_commits_creates_no_duplicates(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    mock_base(commits=[commit("e" * 40), commit("f" * 40)])
    repository_id = await sign_in_and_add(client)

    for _ in range(3):
        await client.post(f"/api/repositories/{repository_id}/sync")

    assert await db_session.scalar(text("SELECT count(*) FROM commits")) == 2


# --- the whole run -----------------------------------------------------------


@respx.mock
async def test_an_unchanged_repository_costs_nothing_the_second_time(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """The phase's done-criterion for the REST half.

    Every REST request on the second run is conditional and comes back 304, so
    the run spends none of the hourly budget and the row says so.
    """
    routes = mock_base(issues=[issue(1)], commits=[commit("a" * 40)])
    repository_id = await sign_in_and_add(client)
    await client.post(f"/api/repositories/{repository_id}/sync")

    for route in routes.values():
        route.mock(return_value=httpx.Response(304, headers=limits()))

    body = (await client.post(f"/api/repositories/{repository_id}/sync")).json()

    assert body["status"] == "succeeded"
    assert body["stats"]["cache_hit_rate"] == 1.0
    assert body["stats"]["not_modified"] == body["stats"]["requests"]

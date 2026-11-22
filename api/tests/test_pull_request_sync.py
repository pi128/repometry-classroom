"""Ingesting pull requests, reviews, and review requests.

Three properties carry this file. Re-running writes the same rows rather than
more of them, which is the phase's done-criterion. The incremental walk stops at
the watermark instead of re-reading history, which is what makes a second sync
cheap. And nothing GitHub legitimately returns is dropped on the floor: deleted
authors, team review requests, a reviewer asked twice.
"""

from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import respx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from tests.github_mocks import mock_quiet_resources

TOKEN = "gho_16C7e42F292c6912E7710c838347Ae178B4a"
VIEWER = {
    "node_id": "MDQ6VXNlcjU4Mw==",
    "login": "octocat",
    "avatar_url": "https://avatars.githubusercontent.com/u/583",
    "type": "User",
}
NOW = datetime(2026, 8, 30, 12, 0, tzinfo=UTC)


def limits(remaining: int = 4900) -> dict[str, str]:
    reset = datetime.now(UTC) + timedelta(minutes=30)
    return {
        "x-ratelimit-limit": "5000",
        "x-ratelimit-remaining": str(remaining),
        "x-ratelimit-used": str(5000 - remaining),
        "x-ratelimit-reset": str(int(reset.timestamp())),
    }


def repo_payload() -> dict[str, object]:
    return {
        "node_id": "R_kgDOAbc",
        "name": "httpx",
        "owner": {"login": "encode"},
        "default_branch": "master",
        "private": False,
    }


def actor(login: str, *, bot: bool = False) -> dict[str, Any]:
    return {
        "__typename": "Bot" if bot else "User",
        "id": f"U_{login}",
        "login": login,
        "avatarUrl": f"https://avatars.example/{login}",
    }


#: Distinguishes "the test did not say" from "GitHub returned null", which a
#: default of None cannot -- and null is the case worth testing.
UNSET: Any = object()


def pr_node(
    number: int,
    *,
    updated: datetime,
    author: dict[str, Any] | None = UNSET,
    reviews: list[dict[str, Any]] | None = None,
    timeline: list[dict[str, Any]] | None = None,
    reviews_total: int | None = None,
    timeline_total: int | None = None,
    more_reviews: bool = False,
    more_timeline: bool = False,
    state: str = "MERGED",
) -> dict[str, Any]:
    reviews = reviews or []
    timeline = timeline or []
    return {
        "id": f"PR_{number}",
        "number": number,
        "state": state,
        "isDraft": False,
        "createdAt": (updated - timedelta(days=2)).isoformat(),
        "updatedAt": updated.isoformat(),
        "mergedAt": updated.isoformat() if state == "MERGED" else None,
        "closedAt": updated.isoformat() if state != "OPEN" else None,
        "additions": 10,
        "deletions": 2,
        "changedFiles": 3,
        "author": actor("octocat") if author is UNSET else author,
        "reviews": {
            "totalCount": reviews_total if reviews_total is not None else len(reviews),
            "pageInfo": {"hasNextPage": more_reviews},
            "nodes": reviews,
        },
        "timelineItems": {
            "totalCount": timeline_total if timeline_total is not None else len(timeline),
            "pageInfo": {"hasNextPage": more_timeline},
            "nodes": timeline,
        },
    }


def review(node: str, login: str, *, at: datetime, state: str = "APPROVED") -> dict[str, Any]:
    return {
        "id": node,
        "state": state,
        "submittedAt": at.isoformat(),
        "author": actor(login),
    }


def requested(node: str, login: str | None, *, at: datetime) -> dict[str, Any]:
    return {
        "__typename": "ReviewRequestedEvent",
        "id": node,
        "createdAt": at.isoformat(),
        "requestedReviewer": actor(login) if login else None,
    }


def removed(node: str, login: str | None, *, at: datetime) -> dict[str, Any]:
    return {
        "__typename": "ReviewRequestRemovedEvent",
        "id": node,
        "createdAt": at.isoformat(),
        "requestedReviewer": actor(login) if login else None,
    }


def ready(node: str, *, at: datetime) -> dict[str, Any]:
    return {"__typename": "ReadyForReviewEvent", "id": node, "createdAt": at.isoformat()}


def graphql_page(
    nodes: list[dict[str, Any]], *, has_next: bool = False, cursor: str = "END", cost: int = 1
) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "data": {
                "rateLimit": {
                    "limit": 5000,
                    "cost": cost,
                    "remaining": 4900,
                    "resetAt": (datetime.now(UTC) + timedelta(minutes=30)).isoformat(),
                    "nodeCount": 50,
                },
                "repository": {
                    "pullRequests": {
                        "pageInfo": {"hasNextPage": has_next, "endCursor": cursor},
                        "nodes": nodes,
                    }
                },
            }
        },
    )


def mock_sign_in() -> None:
    # This suite is about pull requests; the other resources answer with nothing
    # so that adding one does not break every test that was not about it.
    quiet = mock_quiet_resources()
    quiet.pop("graphql")
    respx.post("https://github.com/login/oauth/access_token").mock(
        return_value=httpx.Response(200, json={"access_token": TOKEN, "scope": "read:user"})
    )
    respx.get("https://api.github.com/user").mock(return_value=httpx.Response(200, json=VIEWER))
    respx.get("https://api.github.com/repos/encode/httpx").mock(
        return_value=httpx.Response(200, json=repo_payload(), headers={"etag": 'W/"r"', **limits()})
    )


async def sign_in_and_add(client: httpx.AsyncClient) -> int:
    started = await client.get("/api/auth/login")
    state = parse_qs(urlparse(started.headers["location"]).query)["state"][0]
    await client.get("/api/auth/callback", params={"code": "abc", "state": state})
    created = await client.post("/api/repositories", json={"owner": "encode", "name": "httpx"})
    return int(created.json()["id"])


# --- writing rows -----------------------------------------------------------


@respx.mock
async def test_a_sync_writes_pull_requests_reviews_and_requests(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    mock_sign_in()
    respx.post("https://api.github.com/graphql").mock(
        return_value=graphql_page(
            [
                pr_node(
                    1,
                    updated=NOW,
                    reviews=[review("RV_1", "reviewer", at=NOW)],
                    timeline=[requested("RR_1", "reviewer", at=NOW - timedelta(hours=2))],
                )
            ]
        )
    )
    repository_id = await sign_in_and_add(client)

    body = (await client.post(f"/api/repositories/{repository_id}/sync")).json()

    assert body["status"] == "succeeded"
    assert body["stats"]["resources"]["pull_requests"]["pull_requests"] == 1
    assert await db_session.scalar(text("SELECT count(*) FROM pull_requests")) == 1
    assert await db_session.scalar(text("SELECT count(*) FROM reviews")) == 1
    assert await db_session.scalar(text("SELECT count(*) FROM review_requests")) == 1


@respx.mock
async def test_running_the_same_sync_twice_creates_no_duplicates(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """The phase's done-criterion, on the resource that has the most rows."""
    mock_sign_in()
    respx.post("https://api.github.com/graphql").mock(
        return_value=graphql_page(
            [
                pr_node(
                    1,
                    updated=NOW,
                    reviews=[review("RV_1", "reviewer", at=NOW)],
                    timeline=[requested("RR_1", "reviewer", at=NOW - timedelta(hours=2))],
                )
            ]
        )
    )
    repository_id = await sign_in_and_add(client)

    for _ in range(3):
        await client.post(f"/api/repositories/{repository_id}/sync")

    assert await db_session.scalar(text("SELECT count(*) FROM pull_requests")) == 1
    assert await db_session.scalar(text("SELECT count(*) FROM reviews")) == 1
    assert await db_session.scalar(text("SELECT count(*) FROM review_requests")) == 1


@respx.mock
async def test_a_changed_pull_request_is_updated_in_place(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    mock_sign_in()
    route = respx.post("https://api.github.com/graphql")
    route.side_effect = [
        graphql_page([pr_node(1, updated=NOW, state="OPEN")]),
        graphql_page([pr_node(1, updated=NOW + timedelta(days=1), state="MERGED")]),
    ]
    repository_id = await sign_in_and_add(client)

    await client.post(f"/api/repositories/{repository_id}/sync")
    await client.post(f"/api/repositories/{repository_id}/sync")

    assert await db_session.scalar(text("SELECT count(*) FROM pull_requests")) == 1
    assert await db_session.scalar(text("SELECT state FROM pull_requests")) == "MERGED"


# --- the incremental walk ----------------------------------------------------


@respx.mock
async def test_the_second_sync_stops_at_the_watermark(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """What makes a second sync cheap.

    Ordered newest-first, so the first record older than the watermark means
    everything after it has already been seen, and the walk stops rather than
    paging through history it already has.

    It does not stop at *zero*, and that is by design rather than a shortfall.
    The watermark is rewound by a five-minute overlap, and the newest record is
    by definition inside that window -- so every incremental run re-reads it. The
    cost is one row rewritten; the alternative is a record updated mid-run
    falling into the gap between "read" and "recorded", where nothing would ever
    go back for it.
    """
    mock_sign_in()
    old = NOW - timedelta(days=30)
    route = respx.post("https://api.github.com/graphql")
    route.side_effect = [
        graphql_page([pr_node(2, updated=NOW), pr_node(1, updated=old)]),
        graphql_page([pr_node(2, updated=NOW), pr_node(1, updated=old)]),
    ]
    repository_id = await sign_in_and_add(client)

    first = (await client.post(f"/api/repositories/{repository_id}/sync")).json()
    second = (await client.post(f"/api/repositories/{repository_id}/sync")).json()

    assert first["stats"]["resources"]["pull_requests"]["pull_requests"] == 2
    assert second["stats"]["resources"]["pull_requests"]["pull_requests"] == 1, (
        "only the record inside the overlap window, not the whole history"
    )
    assert second["stats"]["resources"]["pull_requests"]["stopped_early"] is True
    assert await db_session.scalar(text("SELECT count(*) FROM pull_requests")) == 2


@respx.mock
async def test_the_watermark_is_rewound_so_nothing_falls_in_the_gap(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """A record updated during the previous run must still be picked up.

    The overlap is safe precisely because every write is an upsert: re-reading a
    record rewrites its row rather than adding one.
    """
    mock_sign_in()
    route = respx.post("https://api.github.com/graphql")
    route.side_effect = [
        graphql_page([pr_node(1, updated=NOW)]),
        # Updated a minute *before* the watermark: inside the overlap window.
        graphql_page([pr_node(1, updated=NOW - timedelta(minutes=1), state="MERGED")]),
    ]
    repository_id = await sign_in_and_add(client)

    await client.post(f"/api/repositories/{repository_id}/sync")
    second = (await client.post(f"/api/repositories/{repository_id}/sync")).json()

    assert second["stats"]["resources"]["pull_requests"]["pull_requests"] == 1
    assert await db_session.scalar(text("SELECT count(*) FROM pull_requests")) == 1


@respx.mock
async def test_a_failed_run_leaves_the_watermark_alone(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    mock_sign_in()
    route = respx.post("https://api.github.com/graphql")
    route.side_effect = [
        httpx.Response(200, json={"errors": [{"type": "NOT_FOUND", "message": "gone"}]}),
    ]
    repository_id = await sign_in_and_add(client)

    body = (await client.post(f"/api/repositories/{repository_id}/sync")).json()

    assert body["status"] == "failed"
    watermark = await db_session.scalar(
        text("SELECT watermark_at FROM sync_cursors WHERE resource = 'pull_requests'")
    )
    assert watermark is None


@respx.mock
async def test_it_pages_until_github_says_there_is_no_more(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    mock_sign_in()
    route = respx.post("https://api.github.com/graphql")
    route.side_effect = [
        graphql_page([pr_node(3, updated=NOW)], has_next=True, cursor="C1"),
        graphql_page([pr_node(2, updated=NOW - timedelta(hours=1))], has_next=True, cursor="C2"),
        graphql_page([pr_node(1, updated=NOW - timedelta(hours=2))], has_next=False),
    ]
    repository_id = await sign_in_and_add(client)

    body = (await client.post(f"/api/repositories/{repository_id}/sync")).json()

    assert body["stats"]["resources"]["pull_requests"]["pages"] == 3
    assert await db_session.scalar(text("SELECT count(*) FROM pull_requests")) == 3


# --- what GitHub legitimately returns ---------------------------------------


@respx.mock
async def test_a_pull_request_with_no_author_is_kept(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """A deleted account is still part of the repository's history."""
    mock_sign_in()
    respx.post("https://api.github.com/graphql").mock(
        return_value=graphql_page([pr_node(1, updated=NOW, author=None)])
    )
    repository_id = await sign_in_and_add(client)

    await client.post(f"/api/repositories/{repository_id}/sync")

    assert await db_session.scalar(text("SELECT count(*) FROM pull_requests")) == 1
    assert await db_session.scalar(text("SELECT author_id FROM pull_requests")) is None


@respx.mock
async def test_a_team_review_request_has_no_reviewer(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    mock_sign_in()
    respx.post("https://api.github.com/graphql").mock(
        return_value=graphql_page(
            [pr_node(1, updated=NOW, timeline=[requested("RR_team", None, at=NOW)])]
        )
    )
    repository_id = await sign_in_and_add(client)

    await client.post(f"/api/repositories/{repository_id}/sync")

    assert await db_session.scalar(text("SELECT count(*) FROM review_requests")) == 1
    assert await db_session.scalar(text("SELECT reviewer_id FROM review_requests")) is None


@respx.mock
async def test_bots_are_recorded_as_bots(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """Review participation excludes them, which needs them flagged, not dropped."""
    mock_sign_in()
    respx.post("https://api.github.com/graphql").mock(
        return_value=graphql_page([pr_node(1, updated=NOW, author=actor("dependabot", bot=True))])
    )
    repository_id = await sign_in_and_add(client)

    await client.post(f"/api/repositories/{repository_id}/sync")

    assert (
        await db_session.scalar(text("SELECT is_bot FROM github_actors WHERE login = 'dependabot'"))
        is True
    )


@respx.mock
async def test_a_withdrawn_request_is_matched_to_the_one_it_cancels(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """A reviewer asked twice and removed once keeps the other request.

    The removal cancels the most recent request still outstanding at the time --
    not all of them, and not the wrong one.
    """
    mock_sign_in()
    respx.post("https://api.github.com/graphql").mock(
        return_value=graphql_page(
            [
                pr_node(
                    1,
                    updated=NOW,
                    timeline=[
                        requested("RR_a", "reviewer", at=NOW - timedelta(hours=5)),
                        requested("RR_b", "reviewer", at=NOW - timedelta(hours=3)),
                        removed("RM_1", "reviewer", at=NOW - timedelta(hours=1)),
                    ],
                )
            ]
        )
    )
    repository_id = await sign_in_and_add(client)

    await client.post(f"/api/repositories/{repository_id}/sync")

    rows = list(
        await db_session.execute(
            text("SELECT github_node_id, removed_at FROM review_requests ORDER BY requested_at")
        )
    )
    assert [r[0] for r in rows] == ["RR_a", "RR_b"]
    assert rows[0][1] is None, "the earlier request is untouched"
    assert rows[1][1] is not None, "the later one is the cancelled one"

    # The overlap window replays this exact event on every incremental run.
    await client.post(f"/api/repositories/{repository_id}/sync")
    replay = list(
        await db_session.execute(
            text("SELECT github_node_id, removed_at FROM review_requests ORDER BY requested_at")
        )
    )
    assert replay == rows


@respx.mock
async def test_ready_for_review_is_recorded(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """Time to first review starts here for a pull request that began as a draft."""
    mock_sign_in()
    readied = NOW - timedelta(hours=6)
    respx.post("https://api.github.com/graphql").mock(
        return_value=graphql_page([pr_node(1, updated=NOW, timeline=[ready("RFR_1", at=readied)])])
    )
    repository_id = await sign_in_and_add(client)

    await client.post(f"/api/repositories/{repository_id}/sync")

    stored = await db_session.scalar(text("SELECT ready_for_review_at FROM pull_requests"))
    assert stored is not None


# --- honesty about what was not read ----------------------------------------


@respx.mock
async def test_a_truncated_review_connection_is_reported(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """A pull request with more reviews than one page holds must say so.

    Silently keeping fifty of sixty would report a smaller number as if it were
    the whole truth, and nothing downstream could tell.

    Truncation is read from the connection's own hasNextPage, not from
    totalCount. On a filtered timelineItems connection totalCount counts every
    event on the pull request rather than the requested itemTypes -- recorded
    data flagged 190 of 200 pull requests as truncated before that was fixed.
    """
    mock_sign_in()
    respx.post("https://api.github.com/graphql").mock(
        return_value=graphql_page(
            [
                pr_node(
                    1,
                    updated=NOW,
                    reviews=[review(f"RV_{i}", "reviewer", at=NOW) for i in range(3)],
                    reviews_total=60,
                    more_reviews=True,
                )
            ]
        )
    )
    repository_id = await sign_in_and_add(client)

    body = (await client.post(f"/api/repositories/{repository_id}/sync")).json()

    assert "pull_request #1" in body["stats"]["truncated"]


@respx.mock
async def test_a_high_total_count_alone_is_not_truncation(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    """The false positive that recorded data exposed.

    timelineItems is filtered by itemTypes but totalCount is not, so a busy pull
    request reports far more events than the types asked for. Reading that as
    truncation marked almost every pull request in a real repository as
    incomplete.
    """
    mock_sign_in()
    respx.post("https://api.github.com/graphql").mock(
        return_value=graphql_page(
            [pr_node(1, updated=NOW, timeline=[], timeline_total=250, more_timeline=False)]
        )
    )
    repository_id = await sign_in_and_add(client)

    body = (await client.post(f"/api/repositories/{repository_id}/sync")).json()

    assert body["stats"]["truncated"] == []


@respx.mock
async def test_the_page_cap_is_reported(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    mock_sign_in()
    respx.post("https://api.github.com/graphql").mock(
        return_value=graphql_page([pr_node(1, updated=NOW)], has_next=True, cursor="MORE")
    )
    repository_id = await sign_in_and_add(client)

    from app.config import get_settings

    settings = get_settings()
    object.__setattr__(settings, "sync_max_pages", 2)

    body = (await client.post(f"/api/repositories/{repository_id}/sync")).json()

    assert any("page cap" in entry for entry in body["stats"]["truncated"])


@respx.mock
async def test_out_of_order_simultaneous_withdrawals_replay_stably(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    mock_sign_in()
    same_time = NOW - timedelta(hours=1)
    respx.post("https://api.github.com/graphql").respond(
        200,
        json=graphql_page(
            [
                pr_node(
                    1,
                    updated=NOW,
                    timeline=[
                        removed("RM_b", "reviewer", at=same_time),
                        requested("RR_a", "reviewer", at=NOW - timedelta(hours=5)),
                        removed("RM_a", "reviewer", at=same_time),
                        requested("RR_b", "reviewer", at=NOW - timedelta(hours=3)),
                        requested("RR_c", "reviewer", at=NOW - timedelta(hours=7)),
                    ],
                )
            ]
        ).json(),
    )
    repository_id = await sign_in_and_add(client)
    await client.post(f"/api/repositories/{repository_id}/sync")
    query = text("SELECT github_node_id, removed_at FROM review_requests ORDER BY requested_at")
    rows = list(await db_session.execute(query))
    assert [r[0] for r in rows] == ["RR_c", "RR_a", "RR_b"]
    assert rows[0][1] is None
    assert rows[1][1] == rows[2][1] == same_time
    await client.post(f"/api/repositories/{repository_id}/sync")
    assert list(await db_session.execute(query)) == rows

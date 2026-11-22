"""GET /api/repositories/{id}/metrics: access, validation, and shape."""

from datetime import UTC, datetime, timedelta

import httpx
import respx
from sqlalchemy.ext.asyncio import AsyncSession

from app.crypto import encrypt_token
from app.models import GithubActor, Repository, User
from tests.metrics_factory import Builder
from tests.test_repositories import TOKEN, limits, mock_sign_in, repo_payload, sign_in


async def _signed_in_with_repo(client: httpx.AsyncClient) -> int:
    mock_sign_in()
    await sign_in(client)
    respx.get("https://api.github.com/repos/encode/httpx").mock(
        return_value=httpx.Response(200, json=repo_payload(), headers=limits())
    )
    created = await client.post("/api/repositories", json={"owner": "encode", "name": "httpx"})
    return int(created.json()["id"])


async def test_metrics_require_a_session(client: httpx.AsyncClient) -> None:
    assert (await client.get("/api/repositories/1/metrics")).status_code == 401


@respx.mock
async def test_an_unknown_repository_is_a_404(client: httpx.AsyncClient) -> None:
    await _signed_in_with_repo(client)
    assert (await client.get("/api/repositories/999999/metrics")).status_code == 404


@respx.mock
async def test_someone_elses_repository_is_a_404_not_a_403(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    await _signed_in_with_repo(client)
    other = GithubActor(github_node_id="U_other", login="someone-else")
    db_session.add(other)
    await db_session.flush()
    db_session.add(User(github_actor_id=other.id, access_token_encrypted=encrypt_token(TOKEN)))
    theirs = Repository(github_node_id="R_theirs", owner="them", name="hidden")
    db_session.add(theirs)
    await db_session.flush()
    respx.get("https://api.github.com/repos/them/hidden").mock(
        return_value=httpx.Response(404, json={"message": "Not Found"})
    )

    assert (await client.get(f"/api/repositories/{theirs.id}/metrics")).status_code == 404


@respx.mock
async def test_bad_windows_are_a_422(client: httpx.AsyncClient) -> None:
    repo_id = await _signed_in_with_repo(client)
    same = "2026-08-01T00:00:00Z"
    for params in (
        {"since": same, "until": same},
        {"since": "2026-08-02T00:00:00Z", "until": "2026-08-01T00:00:00Z"},
        {"since": "2020-01-01T00:00:00Z", "until": "2026-08-01T00:00:00Z"},
        {"since": "not-a-date"},
    ):
        response = await client.get(f"/api/repositories/{repo_id}/metrics", params=params)
        assert response.status_code == 422, params


@respx.mock
async def test_a_never_synced_repository_answers_with_seven_suppressed_metrics(
    client: httpx.AsyncClient,
) -> None:
    repo_id = await _signed_in_with_repo(client)
    body = (await client.get(f"/api/repositories/{repo_id}/metrics")).json()

    assert body["owner"] == "encode" and body["name"] == "httpx"
    assert body["last_synced_at"] is None
    assert [m["key"] for m in body["metrics"]] == [
        "cycle_time",
        "time_to_first_review",
        "review_turnaround",
        "pr_size",
        "commit_frequency",
        "issue_lead_time",
        "review_participation",
    ]
    for metric in body["metrics"]:
        assert metric["summary"] == {"n": 0, "median": None, "p75": None, "suppressed": True}
    participation = body["metrics"][-1]
    assert participation["share"] == {"n": 0, "value": None, "suppressed": True}


@respx.mock
async def test_numbers_come_back_in_seconds_with_the_window_echoed(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    repo_id = await _signed_in_with_repo(client)
    repo = await db_session.get(Repository, repo_id)
    assert repo is not None
    b = Builder(db_session)
    alice = await b.actor("alice")
    merged = datetime(2026, 8, 20, 12, tzinfo=UTC)
    for n in range(1, 6):
        await b.pr(repo, n, author=alice, created=merged - timedelta(hours=n), merged=merged)

    body = (
        await client.get(
            f"/api/repositories/{repo_id}/metrics",
            # Naive: read as UTC.
            params={"since": "2026-08-01T00:00:00", "until": "2026-08-31T00:00:00"},
        )
    ).json()

    assert body["since"] == "2026-08-01T00:00:00Z"
    cycle = body["metrics"][0]
    assert cycle["unit"] == "seconds"
    assert cycle["summary"] == {
        "n": 5,
        "median": 3 * 3600.0,
        "p75": 4 * 3600.0,
        "suppressed": False,
    }
    assert [w["week"] for w in cycle["weekly"]][:2] == ["2026-07-27", "2026-08-03"]


@respx.mock
async def test_iso_date_extremes_are_handled_at_the_http_boundary(
    client: httpx.AsyncClient,
) -> None:
    repository_id = await _signed_in_with_repo(client)
    path = f"/api/repositories/{repository_id}/metrics"
    for params in [
        {"until": "0001-01-01T00:00:00Z"},
        {"since": "0001-01-01T00:00:00+01:00", "until": "0001-01-02T00:00:00Z"},
        {"since": "9999-12-01T00:00:00Z", "until": "9999-12-31T23:00:00-02:00"},
    ]:
        assert (await client.get(path, params=params)).status_code == 422
    response = await client.get(
        path, params={"since": "9999-12-01T00:00:00Z", "until": "9999-12-31T00:00:00Z"}
    )
    assert response.status_code == 200

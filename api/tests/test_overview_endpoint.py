"""GET /overview and /contributors: access, validation, shape, and no emails."""

import httpx
import respx
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Repository, RepositoryLanguage
from tests.metrics_factory import T0, Builder
from tests.test_metrics_endpoint import _signed_in_with_repo


async def test_both_require_a_session(client: httpx.AsyncClient) -> None:
    assert (await client.get("/api/repositories/1/overview")).status_code == 401
    assert (await client.get("/api/repositories/1/contributors")).status_code == 401


@respx.mock
async def test_unknown_repositories_are_404(client: httpx.AsyncClient) -> None:
    await _signed_in_with_repo(client)
    assert (await client.get("/api/repositories/999999/overview")).status_code == 404
    assert (await client.get("/api/repositories/999999/contributors")).status_code == 404


@respx.mock
async def test_a_bad_window_is_a_422(client: httpx.AsyncClient) -> None:
    repo_id = await _signed_in_with_repo(client)
    same = "2026-08-01T00:00:00Z"
    response = await client.get(
        f"/api/repositories/{repo_id}/contributors", params={"since": same, "until": same}
    )
    assert response.status_code == 422


@respx.mock
async def test_a_never_synced_repository_says_so(client: httpx.AsyncClient) -> None:
    repo_id = await _signed_in_with_repo(client)
    overview = (await client.get(f"/api/repositories/{repo_id}/overview")).json()
    assert overview["summary"]["owner"] == "encode"
    assert overview["languages"] == {"items": [], "total_bytes": 0, "unavailable": "not_synced"}
    contributors = (await client.get(f"/api/repositories/{repo_id}/contributors")).json()
    assert contributors["all_time"]["unavailable"] == "not_synced"
    assert contributors["window"]["people"] == []


@respx.mock
async def test_languages_come_with_shares_largest_first(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    repo_id = await _signed_in_with_repo(client)
    db_session.add_all(
        [
            RepositoryLanguage(repository_id=repo_id, language="Rust", bytes=250),
            RepositoryLanguage(repository_id=repo_id, language="Python", bytes=750),
        ]
    )
    b = Builder(db_session)
    repo = await db_session.get(Repository, repo_id)
    assert repo is not None
    await b.snapshot_status(repo, "languages")

    body = (await client.get(f"/api/repositories/{repo_id}/overview")).json()
    assert body["languages"] == {
        "items": [
            {"language": "Python", "bytes": 750, "share": 0.75},
            {"language": "Rust", "bytes": 250, "share": 0.25},
        ],
        "total_bytes": 1000,
        "unavailable": None,
    }


@respx.mock
async def test_zero_byte_languages_do_not_divide_by_zero(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    repo_id = await _signed_in_with_repo(client)
    db_session.add(RepositoryLanguage(repository_id=repo_id, language="Python", bytes=0))
    b = Builder(db_session)
    repo = await db_session.get(Repository, repo_id)
    assert repo is not None
    await b.snapshot_status(repo, "languages")

    response = await client.get(f"/api/repositories/{repo_id}/overview")

    assert response.status_code == 200
    assert response.json()["languages"] == {
        "items": [{"language": "Python", "bytes": 0, "share": 0.0}],
        "total_bytes": 0,
        "unavailable": None,
    }


@respx.mock
async def test_no_email_ever_leaves_the_api(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    repo_id = await _signed_in_with_repo(client)
    repo = await db_session.get(Repository, repo_id)
    assert repo is not None
    b = Builder(db_session)
    await b.contributor(repo, 1, 4, name="Ann", email="ann@example.com")
    await b.contributor(repo, 2, 1, name="dev@example.com", email="dev@example.com")
    await b.snapshot_status(repo, "contributors")
    await b.commit(repo, T0, email="dev@example.com", name="Dev")

    response = await client.get(
        f"/api/repositories/{repo_id}/contributors",
        params={"since": "2026-08-01T00:00:00Z", "until": "2026-08-31T00:00:00Z"},
    )
    assert response.status_code == 200
    assert "@example.com" not in response.text
    body = response.json()
    assert body["all_time"]["items"][0] == {
        "position": 1,
        "login": None,
        "name": "Ann",
        "avatar_url": None,
        "anonymous": True,
        "is_bot": False,
        "contributions": 4,
    }
    assert body["window"]["people"][0]["login"] == "Dev"
    assert body["window"]["people"][0]["email_only"] is True


@respx.mock
async def test_an_empty_repository_reports_empty_not_none_detected(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    repo_id = await _signed_in_with_repo(client)
    repo = await db_session.get(Repository, repo_id)
    assert repo is not None
    b = Builder(db_session)
    await b.snapshot_status(repo, "languages", "none_detected")
    url = f"/api/repositories/{repo_id}/overview"

    # Without the contributors row, "none_detected" stays: the repository is not known empty.
    assert (await client.get(url)).json()["languages"]["unavailable"] == "none_detected"

    await b.snapshot_status(repo, "contributors", "empty_repository")
    assert (await client.get(url)).json()["languages"]["unavailable"] == "empty_repository"

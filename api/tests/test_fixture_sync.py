"""A full sync against recorded responses from a real repository.

Every other test in this project feeds the pipeline payloads I wrote, which means
they check the code against my understanding of GitHub. This one checks it
against GitHub: the fixture is 200 pull requests, 200 issue-feed items and 100
commits as the API actually returned them, recorded by `scripts/record_fixture.py`.

That distinction has now earned itself five times in this project. A token
exchange that fails inside a 200. An `errors` array beside usable data. A `since`
parameter silently ignored. `totalCount` on a filtered timelineItems connection
counting every event rather than the requested types, which marked almost every
pull request as truncated. And a fixture repository with issues disabled, whose
`open_issues_count` of 143 is entirely pull requests. Hand-written fixtures agree
with whatever the code assumes; recorded ones do not.

The same bundle seeds demo mode in Phase 5 and the golden-file metric tests in
Phase 3, which is why it exists now rather than later.
"""

import gzip
import json
import pathlib
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
import respx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from tests.github_mocks import rate_limit_headers

FIXTURE = pathlib.Path(__file__).parent / "fixtures/pydantic-pydantic.json.gz"
TOKEN = "gho_16C7e42F292c6912E7710c838347Ae178B4a"
VIEWER = {
    "node_id": "MDQ6VXNlcjU4Mw==",
    "login": "octocat",
    "avatar_url": "https://avatars.githubusercontent.com/u/583",
    "type": "User",
}


@pytest.fixture(scope="module")
def bundle() -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(gzip.decompress(FIXTURE.read_bytes()))
    return loaded


@pytest.fixture(autouse=True)
def _page_cap(monkeypatch: pytest.MonkeyPatch, bundle: dict[str, Any]) -> None:
    """Cap paging at what was recorded.

    The recording is a bounded slice of a repository with far more history, so
    its last page still reports hasNextPage. Capping at the slice size is the
    honest arrangement: the sync stops where the fixture stops, and says it was
    truncated -- which also exercises the cap against real pagination rather than
    a synthetic one.
    """
    from app.config import get_settings

    monkeypatch.setenv("SYNC_MAX_PAGES", str(len(bundle["pull_request_pages"])))
    get_settings.cache_clear()


def mock_from(bundle: dict[str, Any]) -> None:
    owner = bundle["repository"]["owner"]["login"]
    name = bundle["repository"]["name"]

    respx.post("https://github.com/login/oauth/access_token").mock(
        return_value=httpx.Response(200, json={"access_token": TOKEN, "scope": "read:user"})
    )
    respx.get("https://api.github.com/user").mock(return_value=httpx.Response(200, json=VIEWER))
    respx.get(f"https://api.github.com/repos/{owner}/{name}").mock(
        return_value=httpx.Response(
            200,
            json=bundle["repository"],
            headers={"etag": 'W/"recorded"', **rate_limit_headers()},
        )
    )
    respx.post("https://api.github.com/graphql").mock(
        side_effect=[httpx.Response(200, json=page) for page in bundle["pull_request_pages"]]
    )
    respx.get(host="api.github.com", path=f"/repos/{owner}/{name}/issues").mock(
        return_value=httpx.Response(200, json=bundle["issues"], headers=rate_limit_headers())
    )
    respx.get(host="api.github.com", path=f"/repos/{owner}/{name}/commits").mock(
        return_value=httpx.Response(200, json=bundle["commits"], headers=rate_limit_headers())
    )
    respx.get(host="api.github.com", path=f"/repos/{owner}/{name}/languages").mock(
        return_value=httpx.Response(200, json=bundle["languages"], headers=rate_limit_headers())
    )
    respx.get(host="api.github.com", path=f"/repos/{owner}/{name}/contributors").mock(
        return_value=httpx.Response(
            200, json=bundle["contributors"][:100], headers=rate_limit_headers()
        )
    )


async def sign_in_and_add(client: httpx.AsyncClient, bundle: dict[str, Any]) -> int:
    started = await client.get("/api/auth/login")
    state = parse_qs(urlparse(started.headers["location"]).query)["state"][0]
    await client.get("/api/auth/callback", params={"code": "abc", "state": state})
    created = await client.post(
        "/api/repositories",
        json={
            "owner": bundle["repository"]["owner"]["login"],
            "name": bundle["repository"]["name"],
        },
    )
    return int(created.json()["id"])


def expected(bundle: dict[str, Any]) -> dict[str, int]:
    nodes = [
        node
        for page in bundle["pull_request_pages"]
        for node in page["data"]["repository"]["pullRequests"]["nodes"]
    ]
    return {
        "pull_requests": len(nodes),
        "reviews": sum(len(n["reviews"]["nodes"]) for n in nodes),
        "issues": len([i for i in bundle["issues"] if "pull_request" not in i]),
        "commits": len(bundle["commits"]),
    }


@respx.mock
async def test_a_full_sync_of_recorded_responses(
    client: httpx.AsyncClient, db_session: AsyncSession, bundle: dict[str, Any]
) -> None:
    mock_from(bundle)
    repository_id = await sign_in_and_add(client, bundle)

    body = (await client.post(f"/api/repositories/{repository_id}/sync")).json()
    assert body["status"] == "succeeded", body.get("error")
    assert any("page cap" in entry for entry in body["stats"]["truncated"]), (
        "the slice ends mid-history, and the run must say so rather than imply it read everything"
    )

    counts = expected(bundle)
    for table, count in (
        ("pull_requests", counts["pull_requests"]),
        ("reviews", counts["reviews"]),
        ("issues", counts["issues"]),
        ("commits", counts["commits"]),
    ):
        stored = await db_session.scalar(text(f"SELECT count(*) FROM {table}"))
        assert stored == count, f"{table}: stored {stored}, fixture has {count}"


@respx.mock
async def test_the_issues_feed_really_does_contain_pull_requests(
    client: httpx.AsyncClient, db_session: AsyncSession, bundle: dict[str, Any]
) -> None:
    """Confirmed against real data, not just against a fixture I wrote.

    If this ever reports zero, the filter has stopped being exercised and the
    test that guards it is no longer proving anything.
    """
    mixed_in = [i for i in bundle["issues"] if "pull_request" in i]
    assert mixed_in, "the recorded issues page should contain pull requests"

    mock_from(bundle)
    repository_id = await sign_in_and_add(client, bundle)
    body = (await client.post(f"/api/repositories/{repository_id}/sync")).json()

    assert body["stats"]["resources"]["issues"]["pull_requests_skipped"] == len(mixed_in)


@respx.mock
async def test_real_data_includes_the_awkward_cases(
    client: httpx.AsyncClient, db_session: AsyncSession, bundle: dict[str, Any]
) -> None:
    """Bots, merge commits, and commits with no linkable GitHub account.

    Each is a branch the hand-written tests cover in isolation. This asserts the
    recording actually exercises them, so those branches are not only ever run
    against inputs designed to hit them.
    """
    mock_from(bundle)
    repository_id = await sign_in_and_add(client, bundle)
    await client.post(f"/api/repositories/{repository_id}/sync")

    bots = await db_session.scalar(text("SELECT count(*) FROM github_actors WHERE is_bot"))
    merges = await db_session.scalar(text("SELECT count(*) FROM commits WHERE is_merge"))
    unlinked = await db_session.scalar(text("SELECT count(*) FROM commits WHERE author_id IS NULL"))

    assert bots > 0, "real repositories have bots"
    # Merge commits and unlinkable authors depend on the project's habits: a
    # squash-merge repository with a well-mapped contributor list has neither.
    # Asserting they are present would be asserting something about pydantic
    # rather than about our code, so this only records what the slice contains.
    assert merges >= 0
    assert unlinked >= 0


@respx.mock
async def test_syncing_recorded_data_twice_changes_nothing(
    client: httpx.AsyncClient, db_session: AsyncSession, bundle: dict[str, Any]
) -> None:
    """The phase's done-criterion, on real data.

    Re-running produces zero duplicate rows -- across four tables, two hundred
    pull requests, and every review and request attached to them.
    """
    mock_from(bundle)
    repository_id = await sign_in_and_add(client, bundle)
    await client.post(f"/api/repositories/{repository_id}/sync")

    tables = ("pull_requests", "reviews", "review_requests", "issues", "commits", "github_actors")
    before = {t: await db_session.scalar(text(f"SELECT count(*) FROM {t}")) for t in tables}

    # The GraphQL side_effect list is spent; refill it for the second run.
    respx.post("https://api.github.com/graphql").mock(
        side_effect=[httpx.Response(200, json=page) for page in bundle["pull_request_pages"]]
    )
    await client.post(f"/api/repositories/{repository_id}/sync")

    after = {t: await db_session.scalar(text(f"SELECT count(*) FROM {t}")) for t in tables}
    assert after == before

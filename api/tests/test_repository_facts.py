"""The summary facts read from GET /repos, and every place that reads them."""

from datetime import UTC, datetime

import httpx
import respx
from sqlalchemy.ext.asyncio import AsyncSession

from app.github.budget import RateLimitBudget
from app.github.cache import EtagStore
from app.github.rest import RestFetcher
from app.models import GithubActor, Repository, User
from app.services.repositories import check_access, parse_facts, upsert_repository
from tests.github_mocks import rate_limit_headers

FULL = {
    "node_id": "R_kgDOAbc",
    "name": "pydantic",
    "owner": {"login": "pydantic"},
    "default_branch": "main",
    "private": False,
    "description": "Data validation using Python type hints",
    "homepage": "https://docs.pydantic.dev",
    "stargazers_count": 25000,
    "watchers_count": 25000,
    "subscribers_count": 140,
    "forks_count": 2200,
    "open_issues_count": 480,
    "license": {"spdx_id": "MIT"},
    "topics": ["python", "validation"],
    "archived": False,
    "language": "Python",
    "created_at": "2017-05-03T21:23:58Z",
    "pushed_at": "2026-08-30T10:00:00Z",
}


def test_every_summary_field_is_read() -> None:
    facts = parse_facts(FULL)
    assert facts.description == "Data validation using Python type hints"
    assert facts.homepage == "https://docs.pydantic.dev"
    assert facts.stars == 25000
    assert facts.watchers == 140  # subscribers, not the legacy alias for stars
    assert facts.forks == 2200
    assert facts.open_issues_and_prs == 480
    assert facts.license_spdx == "MIT"
    assert facts.topics == ("python", "validation")
    assert facts.archived is False
    assert facts.primary_language == "Python"
    assert facts.github_created_at == datetime(2017, 5, 3, 21, 23, 58, tzinfo=UTC)
    assert facts.pushed_at == datetime(2026, 8, 30, 10, tzinfo=UTC)


def test_missing_and_placeholder_values_become_null() -> None:
    minimal = {"node_id": "R_x", "name": "n", "owner": {"login": "o"}}
    facts = parse_facts(minimal)
    assert facts.stars is None and facts.license_spdx is None and facts.topics == ()
    assert facts.github_created_at is None and facts.archived is None

    odd = parse_facts({**minimal, "homepage": "", "license": {"spdx_id": "NOASSERTION"}})
    assert odd.homepage is None
    assert odd.license_spdx is None

    no_license = parse_facts({**minimal, "license": None})
    assert no_license.license_spdx is None


async def test_upsert_writes_and_refreshes_the_summary(db_session: AsyncSession) -> None:
    repo = await upsert_repository(db_session, parse_facts(FULL), added_by=None)
    assert repo.stars == 25000 and repo.topics == ["python", "validation"]

    starred = await upsert_repository(
        db_session, parse_facts({**FULL, "stargazers_count": 25001, "topics": []}), added_by=None
    )
    assert starred.id == repo.id
    assert starred.stars == 25001
    assert starred.topics == []


@respx.mock
async def test_the_access_check_keeps_what_it_read(db_session: AsyncSession) -> None:
    """It shares the repository's ETag store with the sync. A 200 it discarded
    would leave the next sync a 304 and the stale stars on the page."""
    actor = GithubActor(github_node_id="U_1", login="octocat")
    db_session.add(actor)
    await db_session.flush()
    user = User(github_actor_id=actor.id, access_token_encrypted=b"x")
    repo = Repository(github_node_id="R_kgDOAbc", owner="pydantic", name="pydantic")
    db_session.add_all([user, repo])
    await db_session.flush()
    respx.get("https://api.github.com/repos/pydantic/pydantic").mock(
        return_value=httpx.Response(
            200, json=FULL, headers={"etag": 'W/"v2"', **rate_limit_headers()}
        )
    )

    async with httpx.AsyncClient() as http:
        fetcher = RestFetcher(
            http=http,
            token="t",
            budget=RateLimitBudget(floor=500),
            store=EtagStore(db_session, repo.id),
        )
        assert await check_access(db_session, fetcher, user=user, repository=repo) is True

    refreshed = await db_session.get(Repository, repo.id, populate_existing=True)
    assert refreshed is not None and refreshed.stars == 25000

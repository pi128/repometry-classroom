"""Languages and contributors: snapshots, replaced whole.

The cases here are the ones github-api-findings §11 measured: anonymous entries
interleaved, 304 per page, 204 for an empty repository, 403 for one too large.
"""

from typing import Any

import httpx
import pytest
import respx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.github.budget import RateLimitBudget
from app.github.cache import EtagStore
from app.github.errors import GithubError
from app.github.rest import RestFetcher
from app.models import (
    EtagCache,
    GithubActor,
    Repository,
    RepositoryContributor,
    RepositoryLanguage,
    RepositorySnapshotStatus,
)
from app.services.snapshot import sync_contributors, sync_languages
from tests.github_mocks import rate_limit_headers

BASE = "https://api.github.com/repos/encode/httpx"


def user(n: int, contributions: int, *, bot: bool = False) -> dict[str, Any]:
    login = f"bot{n}[bot]" if bot else f"user{n}"
    return {
        "login": login,
        "id": n,
        "node_id": f"U_{n}",
        "avatar_url": f"https://avatars.githubusercontent.com/u/{n}",
        "type": "Bot" if bot else "User",
        "contributions": contributions,
    }


def anonymous(name: str, contributions: int) -> dict[str, Any]:
    return {
        "type": "Anonymous",
        "name": name,
        "email": f"{name.lower()}@example.com",
        "contributions": contributions,
    }


def page(items: list[Any], *, etag: str, next_page: int | None = None) -> httpx.Response:
    headers = {"etag": etag, **rate_limit_headers()}
    if next_page:
        headers["link"] = f'<{BASE}/contributors?anon=1&per_page=100&page={next_page}>; rel="next"'
    return httpx.Response(200, json=items, headers=headers)


async def make_repo(session: AsyncSession) -> Repository:
    repo = Repository(github_node_id="R_snapshot", owner="encode", name="httpx")
    session.add(repo)
    await session.flush()
    return repo


def fetcher_for(http: httpx.AsyncClient, session: AsyncSession, repo: Repository) -> RestFetcher:
    return RestFetcher(
        http=http, token="t", budget=RateLimitBudget(floor=500), store=EtagStore(session, repo.id)
    )


async def contributors_of(session: AsyncSession, repo: Repository) -> list[tuple[int, str | None]]:
    rows = await session.execute(
        select(
            RepositoryContributor.position,
            func.coalesce(GithubActor.login, RepositoryContributor.anonymous_name),
        )
        .outerjoin(GithubActor, GithubActor.id == RepositoryContributor.actor_id)
        .where(RepositoryContributor.repository_id == repo.id)
        .order_by(RepositoryContributor.position)
    )
    return [(p, who) for p, who in rows.all()]


async def status_of(
    session: AsyncSession, repo: Repository, resource: str
) -> RepositorySnapshotStatus | None:
    return await session.get(RepositorySnapshotStatus, (repo.id, resource))


# --- languages ----------------------------------------------------------------


@respx.mock
async def test_languages_are_stored_and_replaced(db_session: AsyncSession) -> None:
    repo = await make_repo(db_session)
    route = respx.get(f"{BASE}/languages").mock(
        side_effect=[
            httpx.Response(
                200,
                json={"Python": 900, "Rust": 100},
                headers={"etag": 'W/"1"', **rate_limit_headers()},
            ),
            httpx.Response(
                200, json={"Python": 950}, headers={"etag": 'W/"2"', **rate_limit_headers()}
            ),
        ]
    )
    async with httpx.AsyncClient() as http:
        first = await sync_languages(db_session, fetcher_for(http, db_session, repo), repo)
        second = await sync_languages(db_session, fetcher_for(http, db_session, repo), repo)

    assert first.changed and first.count == 2
    assert second.count == 1
    rows = (
        await db_session.scalars(
            select(RepositoryLanguage).where(RepositoryLanguage.repository_id == repo.id)
        )
    ).all()
    assert [(r.language, r.bytes) for r in rows] == [("Python", 950)]
    assert route.call_count == 2
    status = await status_of(db_session, repo, "languages")
    assert status is not None and status.unavailable_reason is None


@respx.mock
async def test_unchanged_languages_cost_nothing_and_touch_nothing(
    db_session: AsyncSession,
) -> None:
    repo = await make_repo(db_session)
    respx.get(f"{BASE}/languages").mock(
        side_effect=[
            httpx.Response(
                200, json={"Python": 900}, headers={"etag": 'W/"1"', **rate_limit_headers()}
            ),
            httpx.Response(304, headers=rate_limit_headers()),
        ]
    )
    async with httpx.AsyncClient() as http:
        await sync_languages(db_session, fetcher_for(http, db_session, repo), repo)
        again = await sync_languages(db_session, fetcher_for(http, db_session, repo), repo)
    assert again.not_modified == 1 and again.changed is False


@respx.mock
async def test_no_detected_language_is_recorded_as_such(db_session: AsyncSession) -> None:
    repo = await make_repo(db_session)
    respx.get(f"{BASE}/languages").mock(
        return_value=httpx.Response(200, json={}, headers=rate_limit_headers())
    )
    async with httpx.AsyncClient() as http:
        stats = await sync_languages(db_session, fetcher_for(http, db_session, repo), repo)
    assert stats.unavailable == "none_detected"
    status = await status_of(db_session, repo, "languages")
    assert status is not None and status.unavailable_reason == "none_detected"


# --- contributors ---------------------------------------------------------------


@respx.mock
async def test_anonymous_entries_keep_their_place_in_the_ranking(
    db_session: AsyncSession,
) -> None:
    repo = await make_repo(db_session)
    respx.get(f"{BASE}/contributors").mock(
        return_value=page(
            [user(1, 50), anonymous("Ann", 6), user(2, 6), user(3, 1, bot=True)], etag='W/"p1"'
        )
    )
    async with httpx.AsyncClient() as http:
        stats = await sync_contributors(
            db_session, fetcher_for(http, db_session, repo), repo, max_pages=10
        )

    assert stats.count == 4
    assert await contributors_of(db_session, repo) == [
        (1, "user1"),
        (2, "Ann"),
        (3, "user2"),
        (4, "bot3[bot]"),
    ]
    bot = await db_session.scalar(select(GithubActor).where(GithubActor.login == "bot3[bot]"))
    assert bot is not None and bot.is_bot is True
    anon = await db_session.scalar(
        select(RepositoryContributor).where(RepositoryContributor.position == 2)
    )
    assert anon is not None and anon.actor_id is None and anon.anonymous_email == "ann@example.com"


@respx.mock
async def test_all_pages_304_changes_nothing(db_session: AsyncSession) -> None:
    repo = await make_repo(db_session)
    respx.get(f"{BASE}/contributors", params={"page": "2"}).mock(
        side_effect=[
            page([user(2, 1)], etag='W/"p2"'),
            httpx.Response(304, headers=rate_limit_headers()),
        ]
    )
    respx.get(f"{BASE}/contributors").mock(
        side_effect=[
            page([user(1, 9)], etag='W/"p1"', next_page=2),
            httpx.Response(
                304,
                headers={
                    "link": f'<{BASE}/contributors?anon=1&per_page=100&page=2>; rel="next"',
                    **rate_limit_headers(),
                },
            ),
        ]
    )
    async with httpx.AsyncClient() as http:
        await sync_contributors(db_session, fetcher_for(http, db_session, repo), repo, max_pages=10)
        again = await sync_contributors(
            db_session, fetcher_for(http, db_session, repo), repo, max_pages=10
        )

    assert again.changed is False
    assert again.not_modified == 2
    assert await contributors_of(db_session, repo) == [(1, "user1"), (2, "user2")]


@respx.mock
async def test_a_new_contributor_on_the_last_page_is_found(db_session: AsyncSession) -> None:
    """Page one 304, last page 200: the finding-§11 case. Page one's body is not
    cached, so the whole list is read again unconditionally."""
    repo = await make_repo(db_session)
    link2 = {"link": f'<{BASE}/contributors?anon=1&per_page=100&page=2>; rel="next"'}
    page_two = respx.get(f"{BASE}/contributors", params={"page": "2"}).mock(
        side_effect=[
            page([user(2, 1)], etag='W/"p2a"'),
            page([user(2, 1), user(3, 1)], etag='W/"p2b"'),  # conditional pass
            page([user(2, 1), user(3, 1)], etag='W/"p2b"'),  # unconditional re-read
        ]
    )
    page_one = respx.get(f"{BASE}/contributors").mock(
        side_effect=[
            page([user(1, 9)], etag='W/"p1"', next_page=2),
            httpx.Response(304, headers={**link2, **rate_limit_headers()}),
            page([user(1, 9)], etag='W/"p1"', next_page=2),
        ]
    )
    async with httpx.AsyncClient() as http:
        await sync_contributors(db_session, fetcher_for(http, db_session, repo), repo, max_pages=10)
        stats = await sync_contributors(
            db_session, fetcher_for(http, db_session, repo), repo, max_pages=10
        )

    assert stats.changed is True
    assert await contributors_of(db_session, repo) == [(1, "user1"), (2, "user2"), (3, "user3")]
    assert "if-none-match" not in page_one.calls[2].request.headers
    assert page_two.call_count == 3


@respx.mock
async def test_an_empty_repository_has_no_contributors(db_session: AsyncSession) -> None:
    repo = await make_repo(db_session)
    respx.get(f"{BASE}/contributors").mock(
        return_value=httpx.Response(204, headers=rate_limit_headers())
    )
    async with httpx.AsyncClient() as http:
        stats = await sync_contributors(
            db_session, fetcher_for(http, db_session, repo), repo, max_pages=10
        )
    assert stats.unavailable == "empty_repository" and stats.count == 0
    status = await status_of(db_session, repo, "contributors")
    assert status is not None and status.unavailable_reason == "empty_repository"


@respx.mock
async def test_too_large_clears_the_old_list_and_does_not_raise(
    db_session: AsyncSession,
) -> None:
    repo = await make_repo(db_session)
    respx.get(f"{BASE}/contributors").mock(
        side_effect=[
            page([user(1, 9)], etag='W/"p1"'),
            httpx.Response(
                403,
                json={
                    "message": (
                        "The history or contributor list is too large to list "
                        "contributors for this repository via the API."
                    )
                },
                headers=rate_limit_headers(),
            ),
        ]
    )
    async with httpx.AsyncClient() as http:
        await sync_contributors(db_session, fetcher_for(http, db_session, repo), repo, max_pages=10)
        stats = await sync_contributors(
            db_session, fetcher_for(http, db_session, repo), repo, max_pages=10
        )

    assert stats.unavailable == "too_large"
    assert await contributors_of(db_session, repo) == []
    status = await status_of(db_session, repo, "contributors")
    assert status is not None and status.unavailable_reason == "too_large"


@respx.mock
async def test_a_capped_read_keeps_the_previous_list(db_session: AsyncSession) -> None:
    repo = await make_repo(db_session)
    respx.get(f"{BASE}/contributors", params={"page": "2"}).mock(
        return_value=page([user(2, 1)], etag='W/"p2"')
    )
    respx.get(f"{BASE}/contributors").mock(
        side_effect=[
            page([user(1, 9)], etag='W/"one"'),
            page([user(5, 9)], etag='W/"p1"', next_page=2),
        ]
    )
    async with httpx.AsyncClient() as http:
        await sync_contributors(db_session, fetcher_for(http, db_session, repo), repo, max_pages=10)
        stats = await sync_contributors(
            db_session, fetcher_for(http, db_session, repo), repo, max_pages=1
        )

    assert stats.truncated and stats.changed is False
    assert await contributors_of(db_session, repo) == [(1, "user1")]


@respx.mock
async def test_a_failed_read_leaves_no_etags_behind(db_session: AsyncSession) -> None:
    """A run that fails still commits (finish_run). ETags stored by the pages that
    did answer would make the next sync see all-304 and keep a stale list."""
    repo = await make_repo(db_session)
    respx.get(f"{BASE}/contributors", params={"page": "2"}).mock(
        return_value=httpx.Response(422, json={"message": "nope"}, headers=rate_limit_headers())
    )
    respx.get(f"{BASE}/contributors").mock(
        return_value=page([user(1, 9)], etag='W/"p1"', next_page=2)
    )
    async with httpx.AsyncClient() as http:
        with pytest.raises(GithubError):
            await sync_contributors(
                db_session, fetcher_for(http, db_session, repo), repo, max_pages=10
            )

    stored = await db_session.scalar(
        select(func.count()).select_from(EtagCache).where(EtagCache.repository_id == repo.id)
    )
    assert stored == 0


@respx.mock
async def test_a_capped_read_leaves_no_etags_so_truncation_is_not_hidden(
    db_session: AsyncSession,
) -> None:
    """Returning from the savepoint would commit page one's ETag; the next capped
    run would then see all-304, return early, and report a clean no-op forever."""
    repo = await make_repo(db_session)

    def answer(request: httpx.Request) -> httpx.Response:
        if "if-none-match" in request.headers:
            return httpx.Response(304, headers=rate_limit_headers())
        return page([user(1, 9)], etag='W/"p1"', next_page=2)

    respx.get(f"{BASE}/contributors").mock(side_effect=answer)
    async with httpx.AsyncClient() as http:
        first = await sync_contributors(
            db_session, fetcher_for(http, db_session, repo), repo, max_pages=1
        )
        stored = await db_session.scalar(
            select(func.count()).select_from(EtagCache).where(EtagCache.repository_id == repo.id)
        )
        second = await sync_contributors(
            db_session, fetcher_for(http, db_session, repo), repo, max_pages=1
        )

    assert first.truncated and stored == 0
    assert second.truncated and second.changed is False
    assert await status_of(db_session, repo, "contributors") is None

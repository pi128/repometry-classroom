"""Walking a paginated endpoint.

The page cap is the test that matters most. A sync that stops early and does not
say so reads as "we covered everything", and every metric computed from it is
quietly wrong in a way nothing downstream can detect.
"""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import httpx
import respx
from sqlalchemy.ext.asyncio import AsyncSession

from app.github.budget import RateLimitBudget
from app.github.cache import EtagStore, url_cache_key
from app.github.pagination import paginate, parse_link_header
from app.github.rest import RestFetcher
from app.models import Repository

RESET = datetime.now(UTC) + timedelta(minutes=30)


def limits() -> dict[str, str]:
    return {
        "x-ratelimit-limit": "5000",
        "x-ratelimit-remaining": "4900",
        "x-ratelimit-used": "100",
        "x-ratelimit-reset": str(int(RESET.timestamp())),
    }


def link(page: int) -> dict[str, str]:
    return {"link": f'<https://api.github.com/x?page={page}>; rel="next"'}


async def make_fetcher(session: AsyncSession, http: httpx.AsyncClient) -> RestFetcher:
    repo = Repository(github_node_id="R_page", owner="encode", name="httpx")
    session.add(repo)
    await session.flush()
    return RestFetcher(
        http=http, token="t", budget=RateLimitBudget(floor=500), store=EtagStore(session, repo.id)
    )


# --- the Link header --------------------------------------------------------


def test_parses_multiple_relations() -> None:
    header = (
        '<https://api.github.com/x?page=2>; rel="next", '
        '<https://api.github.com/x?page=9>; rel="last"'
    )
    assert parse_link_header(header) == {
        "next": "https://api.github.com/x?page=2",
        "last": "https://api.github.com/x?page=9",
    }


def test_no_header_means_one_page() -> None:
    assert parse_link_header(None) == {}


def test_a_last_page_has_no_next() -> None:
    """The final page still carries prev and first; only `next` decides."""
    header = (
        '<https://api.github.com/x?page=1>; rel="prev", '
        '<https://api.github.com/x?page=1>; rel="first"'
    )
    assert "next" not in parse_link_header(header)


# --- walking pages ----------------------------------------------------------


@respx.mock
async def test_a_single_page_endpoint_yields_once(db_session: AsyncSession) -> None:
    respx.get("https://api.github.com/x").mock(
        return_value=httpx.Response(200, json=[{"id": 1}], headers=limits())
    )
    async with httpx.AsyncClient() as http:
        fetcher = await make_fetcher(db_session, http)
        pages = [p async for p in paginate(fetcher, "https://api.github.com/x", max_pages=10)]

    assert len(pages) == 1
    assert pages[0].items == [{"id": 1}]
    assert pages[0].has_next is False
    assert pages[0].truncated is False


def paged(
    last: int, *, headers_for: dict[int, dict[str, str]] | None = None
) -> Callable[[httpx.Request], httpx.Response]:
    """Serve page N of a list, with a next link until `last`.

    One route dispatching on the query string, rather than a route per URL:
    respx matches a bare URL pattern against the whole URL including its query,
    so registering /x and /x?page=2 separately leaves the first request matching
    neither.
    """

    def responder(request: httpx.Request) -> httpx.Response:
        number = int(request.url.params.get("page", 1))
        headers = dict(limits())
        if number < last:
            headers.update(link(number + 1))
        if headers_for and number in headers_for:
            headers.update(headers_for[number])
        return httpx.Response(200, json=[{"p": number}], headers=headers)

    return responder


@respx.mock
async def test_it_follows_the_next_link_to_the_end(db_session: AsyncSession) -> None:
    respx.get(host="api.github.com", path="/x").mock(side_effect=paged(3))

    async with httpx.AsyncClient() as http:
        fetcher = await make_fetcher(db_session, http)
        pages = [p async for p in paginate(fetcher, "https://api.github.com/x", max_pages=10)]

    assert [p.items[0]["p"] for p in pages] == [1, 2, 3]
    assert [p.number for p in pages] == [1, 2, 3]
    assert pages[-1].has_next is False


@respx.mock
async def test_the_page_cap_stops_the_walk_and_says_so(db_session: AsyncSession) -> None:
    """Silent truncation is the failure mode this flag exists to prevent."""
    route = respx.get(host="api.github.com", path="/x").mock(side_effect=paged(10))

    async with httpx.AsyncClient() as http:
        fetcher = await make_fetcher(db_session, http)
        pages = [p async for p in paginate(fetcher, "https://api.github.com/x", max_pages=2)]

    assert len(pages) == 2
    assert pages[-1].truncated is True, "the caller must be able to tell it was cut short"
    assert route.call_count == 2, "and it stopped at the cap rather than following page 3"


@respx.mock
async def test_a_cap_that_is_never_reached_is_not_a_truncation(
    db_session: AsyncSession,
) -> None:
    respx.get("https://api.github.com/x").mock(
        return_value=httpx.Response(200, json=[], headers=limits())
    )
    async with httpx.AsyncClient() as http:
        fetcher = await make_fetcher(db_session, http)
        pages = [p async for p in paginate(fetcher, "https://api.github.com/x", max_pages=1)]

    assert pages[-1].truncated is False


@respx.mock
async def test_an_unchanged_page_is_reported_as_unchanged_not_empty(
    db_session: AsyncSession,
) -> None:
    """A 304 has no body.

    Reporting it as an empty page would tell the sync the repository lost all its
    pull requests. `not_modified` is what separates "nothing new" from "nothing".
    """
    respx.get("https://api.github.com/x").mock(return_value=httpx.Response(304, headers=limits()))
    async with httpx.AsyncClient() as http:
        fetcher = await make_fetcher(db_session, http)
        pages = [p async for p in paginate(fetcher, "https://api.github.com/x", max_pages=5)]

    assert pages[0].not_modified is True
    assert pages[0].items == []


@respx.mock
async def test_query_parameters_apply_to_the_first_page_only(
    db_session: AsyncSession,
) -> None:
    """The next URL already carries everything GitHub wants repeated.

    Re-appending our own parameters to it would duplicate keys and mint a fresh
    cache entry on every run.
    """
    route = respx.get(host="api.github.com", path="/x").mock(side_effect=paged(2))

    async with httpx.AsyncClient() as http:
        fetcher = await make_fetcher(db_session, http)
        _ = [
            p
            async for p in paginate(
                fetcher, "https://api.github.com/x", params={"state": "all"}, max_pages=5
            )
        ]

    assert route.call_count == 2
    assert route.calls[0].request.url.params["state"] == "all"
    assert "state" not in route.calls[1].request.url.params
    assert route.calls[1].request.url.params["page"] == "2"


@respx.mock
async def test_pagination_can_read_unconditionally(db_session: AsyncSession) -> None:
    repo = Repository(github_node_id="R_pg_uncond", owner="encode", name="httpx")
    db_session.add(repo)
    await db_session.flush()
    store = EtagStore(db_session, repo.id)
    url = "https://api.github.com/repos/encode/httpx/contributors"
    await store.remember(url_cache_key(url), 'W/"old"')
    route = respx.get(url).mock(return_value=httpx.Response(200, json=[{"a": 1}]))
    async with httpx.AsyncClient() as http:
        fetcher = RestFetcher(http=http, token="t", budget=RateLimitBudget(floor=500), store=store)
        pages = [p async for p in paginate(fetcher, url, max_pages=5, conditional=False)]
    assert pages[0].items == [{"a": 1}]
    assert "if-none-match" not in route.calls[0].request.headers

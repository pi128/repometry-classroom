"""One conditional REST request, end to end against a mocked GitHub.

The property this file exists to protect is the one the phase's done-criterion
rests on: a second fetch of unchanged data must cost nothing. That means sending
the stored ETag, recognising the 304, and leaving the budget untouched -- and each
of those has to be asserted separately, because any one of them silently missing
still looks like a working sync.
"""

from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx
from sqlalchemy.ext.asyncio import AsyncSession

from app.github.backoff import RetryPolicy
from app.github.budget import REST, RateLimitBudget
from app.github.cache import EtagStore, url_cache_key
from app.github.errors import (
    GithubError,
    RateLimitExceededError,
    ResourceTooLargeError,
    RetriesExhaustedError,
    TokenRevokedError,
)
from app.github.rest import RestFetcher
from app.models import Repository

WEAK = 'W/"06d05e27e1684b2c"'
STRONG = '"06d05e27e1684b2c"'
RESET = datetime.now(UTC) + timedelta(minutes=30)


def limit_headers(remaining: int = 4900) -> dict[str, str]:
    return {
        "x-ratelimit-limit": "5000",
        "x-ratelimit-remaining": str(remaining),
        "x-ratelimit-used": str(5000 - remaining),
        "x-ratelimit-reset": str(int(RESET.timestamp())),
    }


class RecordingSleeper:
    """Stands in for asyncio.sleep so retries are instant and inspectable."""

    def __init__(self) -> None:
        self.slept: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.slept.append(seconds)


async def make_repo(session: AsyncSession) -> Repository:
    repo = Repository(github_node_id="R_rest", owner="encode", name="httpx")
    session.add(repo)
    await session.flush()
    return repo


# --- conditional requests ---------------------------------------------------


@respx.mock
async def test_first_fetch_sends_no_etag_and_stores_the_one_it_gets(
    db_session: AsyncSession,
) -> None:
    repo = await make_repo(db_session)
    store = EtagStore(db_session, repo.id)
    route = respx.get("https://api.github.com/repos/encode/httpx").mock(
        return_value=httpx.Response(200, json={"id": 1}, headers={"etag": WEAK, **limit_headers()})
    )

    async with httpx.AsyncClient() as http:
        fetcher = RestFetcher(http=http, token="t", budget=RateLimitBudget(floor=500), store=store)
        result = await fetcher.get("/repos/encode/httpx")

    assert result.not_modified is False
    assert result.payload == {"id": 1}
    assert "if-none-match" not in route.calls[0].request.headers
    assert await store.get(url_cache_key("https://api.github.com/repos/encode/httpx")) == WEAK


@respx.mock
async def test_second_fetch_sends_the_stored_etag_and_gets_a_304(
    db_session: AsyncSession,
) -> None:
    """The whole caching argument, in one test."""
    repo = await make_repo(db_session)
    store = EtagStore(db_session, repo.id)
    route = respx.get("https://api.github.com/repos/encode/httpx")
    route.side_effect = [
        httpx.Response(200, json={"id": 1}, headers={"etag": WEAK, **limit_headers(4900)}),
        httpx.Response(304, headers={"etag": STRONG, **limit_headers(4900)}),
    ]

    async with httpx.AsyncClient() as http:
        fetcher = RestFetcher(http=http, token="t", budget=RateLimitBudget(floor=500), store=store)
        await fetcher.get("/repos/encode/httpx")
        second = await fetcher.get("/repos/encode/httpx")

    assert route.calls[1].request.headers["if-none-match"] == WEAK
    assert second.not_modified is True
    assert second.payload is None


@respx.mock
async def test_a_304_does_not_replace_the_stored_etag(db_session: AsyncSession) -> None:
    """A 200 returns the weak form; the 304 returns the strong form of the same hash.

    Both are accepted on a later request, so replacing would be harmless -- but
    keeping the stored value stable stops the column flipping between forms for
    no reason, and removes any temptation to compare the two.
    """
    repo = await make_repo(db_session)
    store = EtagStore(db_session, repo.id)
    key = url_cache_key("https://api.github.com/repos/encode/httpx")
    route = respx.get("https://api.github.com/repos/encode/httpx")
    route.side_effect = [
        httpx.Response(200, json={}, headers={"etag": WEAK, **limit_headers()}),
        httpx.Response(304, headers={"etag": STRONG, **limit_headers()}),
    ]

    async with httpx.AsyncClient() as http:
        fetcher = RestFetcher(http=http, token="t", budget=RateLimitBudget(floor=500), store=store)
        await fetcher.get("/repos/encode/httpx")
        await fetcher.get("/repos/encode/httpx")

    assert await store.get(key) == WEAK


@respx.mock
async def test_each_page_has_its_own_cache_entry(db_session: AsyncSession) -> None:
    """Page two has its own ETag.

    Filing it under page one's key would make every page after the first a
    permanent miss, and the sync would look cached while re-downloading everything.
    """
    repo = await make_repo(db_session)
    store = EtagStore(db_session, repo.id)
    respx.get("https://api.github.com/repos/encode/httpx/pulls").mock(
        return_value=httpx.Response(200, json=[], headers={"etag": WEAK, **limit_headers()})
    )

    async with httpx.AsyncClient() as http:
        fetcher = RestFetcher(http=http, token="t", budget=RateLimitBudget(floor=500), store=store)
        await fetcher.get("/repos/encode/httpx/pulls", params={"page": 1})
        await fetcher.get("/repos/encode/httpx/pulls", params={"page": 2})

    base = "https://api.github.com/repos/encode/httpx/pulls"
    assert await store.get(url_cache_key(base, {"page": 1})) is not None
    assert await store.get(url_cache_key(base, {"page": 2})) is not None


def test_parameter_order_does_not_change_the_key() -> None:
    """Otherwise one call site ordering params differently never hits the cache."""
    a = url_cache_key("https://x/y", {"state": "all", "page": 2})
    b = url_cache_key("https://x/y", {"page": 2, "state": "all"})
    assert a == b


async def test_two_repositories_do_not_share_cache_entries(
    db_session: AsyncSession,
) -> None:
    first = Repository(github_node_id="R_a", owner="a", name="a")
    second = Repository(github_node_id="R_b", owner="b", name="b")
    db_session.add_all([first, second])
    await db_session.flush()

    key = url_cache_key("https://api.github.com/rate_limit")
    await EtagStore(db_session, first.id).remember(key, WEAK)

    assert await EtagStore(db_session, first.id).get(key) == WEAK
    assert await EtagStore(db_session, second.id).get(key) is None


# --- the budget -------------------------------------------------------------


@respx.mock
async def test_a_304_still_updates_the_budget(db_session: AsyncSession) -> None:
    """304s carry the full header set and are how the limiter stays current
    during exactly the runs that are cheapest."""
    repo = await make_repo(db_session)
    budget = RateLimitBudget(floor=500)
    respx.get("https://api.github.com/x").mock(
        return_value=httpx.Response(304, headers=limit_headers(4321))
    )

    async with httpx.AsyncClient() as http:
        fetcher = RestFetcher(
            http=http, token="t", budget=budget, store=EtagStore(db_session, repo.id)
        )
        await fetcher.get("/x")

    assert budget.remaining(REST) == 4321


@respx.mock
async def test_sync_work_is_refused_before_the_request_goes_out(
    db_session: AsyncSession,
) -> None:
    """A limiter that only reacts to responses has already spent the request
    it was meant to protect."""
    repo = await make_repo(db_session)
    budget = RateLimitBudget(floor=500)
    budget.observe_rest(httpx.Headers(limit_headers(100)))
    route = respx.get("https://api.github.com/x").mock(return_value=httpx.Response(200, json={}))

    async with httpx.AsyncClient() as http:
        fetcher = RestFetcher(
            http=http, token="t", budget=budget, store=EtagStore(db_session, repo.id)
        )
        with pytest.raises(RateLimitExceededError):
            await fetcher.get("/x", interactive=False)

    assert route.call_count == 0, "no request may be sent"


@respx.mock
async def test_a_person_may_still_spend_below_the_floor(db_session: AsyncSession) -> None:
    repo = await make_repo(db_session)
    budget = RateLimitBudget(floor=500)
    budget.observe_rest(httpx.Headers(limit_headers(100)))
    respx.get("https://api.github.com/x").mock(
        return_value=httpx.Response(200, json={}, headers=limit_headers(99))
    )

    async with httpx.AsyncClient() as http:
        fetcher = RestFetcher(
            http=http, token="t", budget=budget, store=EtagStore(db_session, repo.id)
        )
        result = await fetcher.get("/x", interactive=True)

    assert result.status_code == 200


# --- failures ---------------------------------------------------------------


@respx.mock
async def test_a_transient_failure_is_retried_and_then_succeeds(
    db_session: AsyncSession,
) -> None:
    repo = await make_repo(db_session)
    sleeper = RecordingSleeper()
    route = respx.get("https://api.github.com/x")
    route.side_effect = [
        httpx.Response(503, headers=limit_headers()),
        httpx.Response(200, json={"ok": True}, headers=limit_headers()),
    ]

    async with httpx.AsyncClient() as http:
        fetcher = RestFetcher(
            http=http,
            token="t",
            budget=RateLimitBudget(floor=500),
            store=EtagStore(db_session, repo.id),
            sleeper=sleeper,
            policy=RetryPolicy(base_seconds=0.0, cap_seconds=0.0),
        )
        result = await fetcher.get("/x")

    assert result.payload == {"ok": True}
    assert result.attempts == 2
    assert len(sleeper.slept) == 1


@respx.mock
async def test_retry_after_is_honoured_exactly(db_session: AsyncSession) -> None:
    repo = await make_repo(db_session)
    sleeper = RecordingSleeper()
    route = respx.get("https://api.github.com/x")
    route.side_effect = [
        httpx.Response(403, headers={"retry-after": "17", **limit_headers()}),
        httpx.Response(200, json={}, headers=limit_headers()),
    ]

    async with httpx.AsyncClient() as http:
        fetcher = RestFetcher(
            http=http,
            token="t",
            budget=RateLimitBudget(floor=500),
            store=EtagStore(db_session, repo.id),
            sleeper=sleeper,
        )
        await fetcher.get("/x")

    assert sleeper.slept == [17.0]


@respx.mock
async def test_a_permissions_403_is_not_retried(db_session: AsyncSession) -> None:
    """Retrying this spends the rest of the hour on a request that always refuses."""
    repo = await make_repo(db_session)
    sleeper = RecordingSleeper()
    route = respx.get("https://api.github.com/x").mock(
        return_value=httpx.Response(
            403,
            json={"message": "Must have admin rights to Repository."},
            headers=limit_headers(4900),
        )
    )

    async with httpx.AsyncClient() as http:
        fetcher = RestFetcher(
            http=http,
            token="t",
            budget=RateLimitBudget(floor=500),
            store=EtagStore(db_session, repo.id),
            sleeper=sleeper,
        )
        with pytest.raises(GithubError):
            await fetcher.get("/x")

    assert route.call_count == 1
    assert sleeper.slept == []


@respx.mock
async def test_retries_are_bounded(db_session: AsyncSession) -> None:
    repo = await make_repo(db_session)
    sleeper = RecordingSleeper()
    respx.get("https://api.github.com/x").mock(
        return_value=httpx.Response(503, headers=limit_headers())
    )

    async with httpx.AsyncClient() as http:
        fetcher = RestFetcher(
            http=http,
            token="t",
            budget=RateLimitBudget(floor=500),
            store=EtagStore(db_session, repo.id),
            sleeper=sleeper,
            policy=RetryPolicy(max_attempts=3, base_seconds=0.0, cap_seconds=0.0),
        )
        with pytest.raises(RetriesExhaustedError) as excinfo:
            await fetcher.get("/x")

    assert excinfo.value.attempts == 3
    assert excinfo.value.last_status == 503


@respx.mock
async def test_a_401_is_revocation_not_a_retry(db_session: AsyncSession) -> None:
    repo = await make_repo(db_session)
    sleeper = RecordingSleeper()
    respx.get("https://api.github.com/x").mock(return_value=httpx.Response(401))

    async with httpx.AsyncClient() as http:
        fetcher = RestFetcher(
            http=http,
            token="t",
            budget=RateLimitBudget(floor=500),
            store=EtagStore(db_session, repo.id),
            sleeper=sleeper,
        )
        with pytest.raises(TokenRevokedError):
            await fetcher.get("/x")

    assert sleeper.slept == []


@respx.mock
async def test_the_link_header_is_available_for_pagination(
    db_session: AsyncSession,
) -> None:
    repo = await make_repo(db_session)
    link = '<https://api.github.com/x?page=2>; rel="next"'
    respx.get("https://api.github.com/x").mock(
        return_value=httpx.Response(200, json=[], headers={"link": link, **limit_headers()})
    )

    async with httpx.AsyncClient() as http:
        fetcher = RestFetcher(
            http=http,
            token="t",
            budget=RateLimitBudget(floor=500),
            store=EtagStore(db_session, repo.id),
        )
        result = await fetcher.get("/x")

    assert result.link == link


@respx.mock
async def test_a_204_is_an_empty_answer_not_a_crash(db_session: AsyncSession) -> None:
    """GitHub answers /contributors on an empty repository with 204 and no body."""
    repo = await make_repo(db_session)
    respx.get("https://api.github.com/repos/encode/httpx/contributors").mock(
        return_value=httpx.Response(204, headers=limit_headers())
    )
    async with httpx.AsyncClient() as http:
        fetcher = RestFetcher(
            http=http,
            token="t",
            budget=RateLimitBudget(floor=500),
            store=EtagStore(db_session, repo.id),
        )
        result = await fetcher.get("/repos/encode/httpx/contributors")
    assert result.status_code == 204
    assert result.payload is None
    assert result.not_modified is False


@respx.mock
async def test_too_large_is_its_own_error_and_is_not_retried(db_session: AsyncSession) -> None:
    repo = await make_repo(db_session)
    sleeper = RecordingSleeper()
    route = respx.get("https://api.github.com/repos/torvalds/linux/contributors").mock(
        return_value=httpx.Response(
            403,
            json={
                "message": "The history or contributor list is too large to list "
                "contributors for this repository via the API."
            },
            headers=limit_headers(4975),
        )
    )
    async with httpx.AsyncClient() as http:
        fetcher = RestFetcher(
            http=http,
            token="t",
            budget=RateLimitBudget(floor=500),
            store=EtagStore(db_session, repo.id),
            sleeper=sleeper,
        )
        with pytest.raises(ResourceTooLargeError):
            await fetcher.get("/repos/torvalds/linux/contributors")
    assert route.call_count == 1
    assert sleeper.slept == []


@respx.mock
async def test_a_secondary_rate_limit_403_is_still_retried(db_session: AsyncSession) -> None:
    """The regression the too-large check could cause: every 403 is not 'too large'."""
    repo = await make_repo(db_session)
    sleeper = RecordingSleeper()
    route = respx.get("https://api.github.com/x").mock(
        side_effect=[
            httpx.Response(
                403,
                json={"message": "You have exceeded a secondary rate limit."},
                headers=limit_headers(4900),
            ),
            httpx.Response(200, json={"ok": True}, headers=limit_headers(4899)),
        ]
    )
    async with httpx.AsyncClient() as http:
        fetcher = RestFetcher(
            http=http,
            token="t",
            budget=RateLimitBudget(floor=500),
            store=EtagStore(db_session, repo.id),
            sleeper=sleeper,
        )
        result = await fetcher.get("/x")
    assert result.payload == {"ok": True}
    assert route.call_count == 2


@respx.mock
async def test_an_unconditional_read_sends_no_etag_but_stores_the_new_one(
    db_session: AsyncSession,
) -> None:
    repo = await make_repo(db_session)
    store = EtagStore(db_session, repo.id)
    url = "https://api.github.com/repos/encode/httpx/contributors"
    await store.remember(url_cache_key(url), WEAK)
    route = respx.get(url).mock(
        return_value=httpx.Response(200, json=[], headers={"etag": STRONG, **limit_headers()})
    )
    async with httpx.AsyncClient() as http:
        fetcher = RestFetcher(http=http, token="t", budget=RateLimitBudget(floor=500), store=store)
        await fetcher.get("/repos/encode/httpx/contributors", conditional=False)
    assert "if-none-match" not in route.calls[0].request.headers
    assert await store.get(url_cache_key(url)) == STRONG


@pytest.mark.parametrize("failure", [httpx.ReadTimeout, httpx.ConnectError])
@respx.mock
async def test_transport_failure_has_bounded_retries(
    db_session: AsyncSession, failure: type[httpx.TransportError]
) -> None:
    repo = await make_repo(db_session)
    sleeper = RecordingSleeper()
    route = respx.get("https://api.github.com/repos/encode/httpx").mock(
        side_effect=failure("offline")
    )
    async with httpx.AsyncClient() as http:
        fetcher = RestFetcher(
            http=http,
            token="t",
            budget=RateLimitBudget(floor=500),
            store=EtagStore(db_session, repo.id),
            policy=RetryPolicy(max_attempts=3),
            sleeper=sleeper,
        )
        with pytest.raises(RetriesExhaustedError) as error:
            await fetcher.get("/repos/encode/httpx")
    assert error.value.attempts == 3
    assert error.value.last_status is None
    assert route.call_count == 3
    assert len(sleeper.slept) == 2


# --- renamed repositories ---------------------------------------------------
# GitHub answers a renamed or transferred repository's old path with a 301 to
# /repositories/{id}. Its docs say clients should follow it. The fetcher used to
# treat the 301 as a failure, which showed up as "GitHub could not be reached".


@respx.mock
async def test_a_renamed_repository_is_followed_to_its_new_location(
    db_session: AsyncSession,
) -> None:
    repo = await make_repo(db_session)
    old = respx.get("https://api.github.com/repos/encode/httpx/issues").mock(
        return_value=httpx.Response(
            301,
            headers={
                "location": "https://api.github.com/repositories/123/issues?state=all",
                **limit_headers(),
            },
        )
    )
    new = respx.get("https://api.github.com/repositories/123/issues").mock(
        return_value=httpx.Response(200, json=[{"number": 1}], headers=limit_headers())
    )

    async with httpx.AsyncClient() as http:
        fetcher = RestFetcher(
            http=http,
            token="t",
            budget=RateLimitBudget(floor=500),
            store=EtagStore(db_session, repo.id),
            sleeper=RecordingSleeper(),
        )
        result = await fetcher.get("/repos/encode/httpx/issues", params={"state": "all"})

    assert result.payload == [{"number": 1}]
    assert old.call_count == 1
    assert new.call_count == 1
    assert new.calls[0].request.url.params["state"] == "all"
    assert new.calls[0].request.headers["authorization"] == "Bearer t"


@respx.mock
async def test_a_redirect_off_github_is_refused_and_the_token_is_not_sent(
    db_session: AsyncSession,
) -> None:
    repo = await make_repo(db_session)
    respx.get("https://api.github.com/repos/encode/httpx").mock(
        return_value=httpx.Response(
            301, headers={"location": "https://evil.example/steal", **limit_headers()}
        )
    )
    elsewhere = respx.get("https://evil.example/steal").mock(return_value=httpx.Response(200))

    async with httpx.AsyncClient() as http:
        fetcher = RestFetcher(
            http=http,
            token="t",
            budget=RateLimitBudget(floor=500),
            store=EtagStore(db_session, repo.id),
            sleeper=RecordingSleeper(),
        )
        with pytest.raises(GithubError, match="redirect"):
            await fetcher.get("/repos/encode/httpx")

    assert elsewhere.call_count == 0


@respx.mock
async def test_a_redirect_loop_stops(db_session: AsyncSession) -> None:
    repo = await make_repo(db_session)
    loop = respx.get("https://api.github.com/repos/encode/httpx").mock(
        return_value=httpx.Response(
            301,
            headers={"location": "https://api.github.com/repos/encode/httpx", **limit_headers()},
        )
    )

    async with httpx.AsyncClient() as http:
        fetcher = RestFetcher(
            http=http,
            token="t",
            budget=RateLimitBudget(floor=500),
            store=EtagStore(db_session, repo.id),
            sleeper=RecordingSleeper(),
        )
        with pytest.raises(GithubError, match="redirect"):
            await fetcher.get("/repos/encode/httpx")

    assert loop.call_count <= 4

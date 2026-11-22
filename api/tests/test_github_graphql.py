"""The GraphQL client.

The test that earns its place here is the one about failure arriving inside a
200. GraphQL reports errors in an `errors` array with an HTTP 200 around it -- the
same trap as the OAuth token exchange -- so a client that trusts the status code
reads a failed query as an empty repository and records the sync as a success.
"""

from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx

from app.github.backoff import RetryPolicy
from app.github.budget import GRAPHQL, RateLimitBudget
from app.github.errors import (
    GithubError,
    RateLimitExceededError,
    RetriesExhaustedError,
    TokenRevokedError,
)
from app.github.graphql import GraphqlClient, GraphqlError

RESET = datetime.now(UTC) + timedelta(minutes=30)
QUERY = "query { viewer { login } }"


def rate_limit(remaining: int = 4900, cost: int = 1) -> dict[str, object]:
    return {
        "limit": 5000,
        "cost": cost,
        "remaining": remaining,
        "resetAt": RESET.isoformat(),
        "nodeCount": 50,
    }


class RecordingSleeper:
    def __init__(self) -> None:
        self.slept: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.slept.append(seconds)


def make_client(
    http: httpx.AsyncClient,
    *,
    budget: RateLimitBudget | None = None,
    sleeper: RecordingSleeper | None = None,
    policy: RetryPolicy | None = None,
) -> GraphqlClient:
    return GraphqlClient(
        http=http,
        token="t",
        budget=budget or RateLimitBudget(floor=500),
        sleeper=sleeper,
        policy=policy or RetryPolicy(base_seconds=0.0, cap_seconds=0.0),
    )


# --- the happy path ---------------------------------------------------------


@respx.mock
async def test_a_successful_query_returns_its_data() -> None:
    respx.post("https://api.github.com/graphql").mock(
        return_value=httpx.Response(
            200, json={"data": {"viewer": {"login": "octocat"}, "rateLimit": rate_limit()}}
        )
    )
    async with httpx.AsyncClient() as http:
        result = await make_client(http).execute(QUERY)

    assert result.data["viewer"]["login"] == "octocat"
    assert result.cost == 1


@respx.mock
async def test_the_query_and_variables_are_sent_as_json() -> None:
    route = respx.post("https://api.github.com/graphql").mock(
        return_value=httpx.Response(200, json={"data": {"rateLimit": rate_limit()}})
    )
    async with httpx.AsyncClient() as http:
        await make_client(http).execute(QUERY, {"owner": "encode"})

    import json

    body = json.loads(route.calls[0].request.content)
    assert body["query"] == QUERY
    assert body["variables"] == {"owner": "encode"}


@respx.mock
async def test_the_points_budget_is_read_from_the_query_itself() -> None:
    """GraphQL reports its own cost; there is no header to read it from."""
    budget = RateLimitBudget(floor=500)
    respx.post("https://api.github.com/graphql").mock(
        return_value=httpx.Response(200, json={"data": {"rateLimit": rate_limit(4801)}})
    )
    async with httpx.AsyncClient() as http:
        await make_client(http, budget=budget).execute(QUERY)

    assert budget.remaining(GRAPHQL) == 4801


# --- failure inside a 200 ---------------------------------------------------


@respx.mock
async def test_an_errors_array_fails_the_query_despite_the_200() -> None:
    respx.post("https://api.github.com/graphql").mock(
        return_value=httpx.Response(
            200,
            json={
                "data": None,
                "errors": [{"type": "NOT_FOUND", "message": "Could not resolve to a Repository."}],
            },
        )
    )
    async with httpx.AsyncClient() as http:
        with pytest.raises(GraphqlError) as excinfo:
            await make_client(http).execute(QUERY)

    assert "Could not resolve" in str(excinfo.value)
    assert excinfo.value.errors[0]["type"] == "NOT_FOUND"


@respx.mock
async def test_partial_data_alongside_errors_is_still_a_failure() -> None:
    """Ingesting the half that worked writes history with a hole in it.

    The run would then be recorded as a success, the gap would be invisible
    afterwards, and nothing would ever go back for it. Failing is the safer half
    of that choice.
    """
    respx.post("https://api.github.com/graphql").mock(
        return_value=httpx.Response(
            200,
            json={
                "data": {
                    "repository": {"pullRequests": {"nodes": [{"number": 1}]}},
                    "rateLimit": rate_limit(),
                },
                "errors": [{"type": "FORBIDDEN", "message": "Resource not accessible."}],
            },
        )
    )
    async with httpx.AsyncClient() as http:
        with pytest.raises(GraphqlError):
            await make_client(http).execute(QUERY)


@respx.mock
async def test_a_failed_query_still_records_what_it_spent() -> None:
    """A limiter that only learns from successes underestimates what it has used."""
    budget = RateLimitBudget(floor=500)
    respx.post("https://api.github.com/graphql").mock(
        return_value=httpx.Response(
            200,
            json={
                "data": {"rateLimit": rate_limit(4000)},
                "errors": [{"type": "NOT_FOUND", "message": "gone"}],
            },
        )
    )
    async with httpx.AsyncClient() as http:
        with pytest.raises(GraphqlError):
            await make_client(http, budget=budget).execute(QUERY)

    assert budget.remaining(GRAPHQL) == 4000


@respx.mock
async def test_rate_limited_is_its_own_failure_not_a_generic_one() -> None:
    """It is the one GraphQL error worth waiting out rather than reporting."""
    budget = RateLimitBudget(floor=500)
    respx.post("https://api.github.com/graphql").mock(
        return_value=httpx.Response(
            200,
            json={
                "data": {"rateLimit": rate_limit(0)},
                "errors": [{"type": "RATE_LIMITED", "message": "API rate limit exceeded"}],
            },
        )
    )
    async with httpx.AsyncClient() as http:
        with pytest.raises(RateLimitExceededError):
            await make_client(http, budget=budget).execute(QUERY)


# --- transport failures -----------------------------------------------------


@respx.mock
async def test_a_502_is_retried() -> None:
    sleeper = RecordingSleeper()
    route = respx.post("https://api.github.com/graphql")
    route.side_effect = [
        httpx.Response(502),
        httpx.Response(200, json={"data": {"rateLimit": rate_limit()}}),
    ]
    async with httpx.AsyncClient() as http:
        result = await make_client(http, sleeper=sleeper).execute(QUERY)

    assert result.attempts == 2
    assert len(sleeper.slept) == 1


@respx.mock
async def test_retries_are_bounded() -> None:
    sleeper = RecordingSleeper()
    respx.post("https://api.github.com/graphql").mock(return_value=httpx.Response(503))
    async with httpx.AsyncClient() as http:
        client = make_client(
            http, sleeper=sleeper, policy=RetryPolicy(max_attempts=3, base_seconds=0.0)
        )
        with pytest.raises(RetriesExhaustedError) as excinfo:
            await client.execute(QUERY)

    assert excinfo.value.attempts == 3


@respx.mock
async def test_a_401_is_revocation() -> None:
    respx.post("https://api.github.com/graphql").mock(return_value=httpx.Response(401))
    async with httpx.AsyncClient() as http:
        with pytest.raises(TokenRevokedError):
            await make_client(http).execute(QUERY)


@respx.mock
async def test_a_permissions_403_is_not_retried() -> None:
    sleeper = RecordingSleeper()
    route = respx.post("https://api.github.com/graphql").mock(
        return_value=httpx.Response(
            403,
            json={"message": "Resource not accessible by integration"},
            headers={"x-ratelimit-remaining": "4900"},
        )
    )
    async with httpx.AsyncClient() as http:
        with pytest.raises(GithubError):
            await make_client(http, sleeper=sleeper).execute(QUERY)

    assert route.call_count == 1
    assert sleeper.slept == []


# --- the floor --------------------------------------------------------------


@respx.mock
async def test_sync_work_is_refused_before_the_query_is_sent() -> None:
    budget = RateLimitBudget(floor=500)
    budget.observe_graphql(rate_limit(100))
    route = respx.post("https://api.github.com/graphql").mock(
        return_value=httpx.Response(200, json={"data": {}})
    )
    async with httpx.AsyncClient() as http:
        with pytest.raises(RateLimitExceededError):
            await make_client(http, budget=budget).execute(QUERY, interactive=False)

    assert route.call_count == 0


@respx.mock
async def test_a_person_may_still_spend_below_the_floor() -> None:
    budget = RateLimitBudget(floor=500)
    budget.observe_graphql(rate_limit(100))
    respx.post("https://api.github.com/graphql").mock(
        return_value=httpx.Response(200, json={"data": {"rateLimit": rate_limit(99)}})
    )
    async with httpx.AsyncClient() as http:
        result = await make_client(http, budget=budget).execute(QUERY, interactive=True)

    assert result.remaining == 99


def test_pull_request_query_needs_only_the_read_user_scope() -> None:
    """Asking for an Organization's `id` makes GitHub reject the whole query
    unless the token has `read:org`, and sign-in only asks for `read:user`.

    The recorded fixture never caught this because it replays responses, not
    GitHub's scope check: every live sync with a real sign-in token failed.
    Organizations do not author pull requests or reviews in practice, and
    `parse_actor` already treats an actor without an `id` as absent.
    """
    from app.github.queries import PULL_REQUESTS
    from app.routers.auth import SCOPES

    assert SCOPES == "read:user"
    assert "on Organization" not in PULL_REQUESTS


@respx.mock
async def test_a_200_with_an_unreadable_body_is_retried() -> None:
    """GitHub sometimes answers a slow query with a 200 and an empty body.

    Seen live on pallets/click: `response.json()` raised, the exception escaped
    the sync as a 500, and the run stayed `running` forever.
    """
    sleeper = RecordingSleeper()
    route = respx.post("https://api.github.com/graphql")
    route.side_effect = [
        httpx.Response(200, content=b""),
        httpx.Response(200, json={"data": {"rateLimit": rate_limit()}}),
    ]
    async with httpx.AsyncClient() as http:
        result = await make_client(http, sleeper=sleeper).execute(QUERY)

    assert result.attempts == 2
    assert len(sleeper.slept) == 1


@respx.mock
async def test_an_unreadable_body_that_persists_is_a_github_error() -> None:
    """A GithubError is what `run_sync` records as a failed run; anything else
    escapes it and leaves the run `running`."""
    sleeper = RecordingSleeper()
    respx.post("https://api.github.com/graphql").mock(
        return_value=httpx.Response(200, content=b"<html>timeout</html>")
    )
    async with httpx.AsyncClient() as http:
        client = make_client(
            http, sleeper=sleeper, policy=RetryPolicy(max_attempts=3, base_seconds=0.0)
        )
        with pytest.raises(RetriesExhaustedError) as excinfo:
            await client.execute(QUERY)

    assert excinfo.value.attempts == 3
    assert isinstance(excinfo.value, GithubError)


@respx.mock
async def test_a_read_timeout_is_retried() -> None:
    """Seen live on pallets/click and Textualize/rich: GitHub held a heavy
    pull request page past the 30 s read timeout, and the raw httpx exception
    crashed the sync instead of being retried like a 502."""
    sleeper = RecordingSleeper()
    route = respx.post("https://api.github.com/graphql")
    route.side_effect = [
        httpx.ReadTimeout("timed out"),
        httpx.Response(200, json={"data": {"rateLimit": rate_limit()}}),
    ]
    async with httpx.AsyncClient() as http:
        result = await make_client(http, sleeper=sleeper).execute(QUERY)

    assert result.attempts == 2
    assert len(sleeper.slept) == 1


@respx.mock
async def test_timeouts_that_persist_are_a_github_error() -> None:
    sleeper = RecordingSleeper()
    respx.post("https://api.github.com/graphql").mock(side_effect=httpx.ReadTimeout("timed out"))
    async with httpx.AsyncClient() as http:
        client = make_client(
            http, sleeper=sleeper, policy=RetryPolicy(max_attempts=3, base_seconds=0.0)
        )
        with pytest.raises(RetriesExhaustedError) as excinfo:
            await client.execute(QUERY)

    assert excinfo.value.attempts == 3
    assert excinfo.value.last_status is None

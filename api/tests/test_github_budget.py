"""The two budgets, tracked from response headers only.

The behaviour worth protecting here is the one the spike found the hard way: this
module must never consult /rate_limit, which was measured reporting a full budget
while real requests drained the header counter. Every test therefore drives the
budget through headers, because that is the only input it is allowed to have.
"""

from datetime import UTC, datetime, timedelta

import httpx
import pytest

from app.github.budget import GRAPHQL, REST, BudgetRegistry, RateLimitBudget

NOW = datetime(2026, 8, 30, 12, 0, tzinfo=UTC)
RESET = NOW + timedelta(minutes=30)


def rest_headers(remaining: int, *, limit: int = 5000, reset: datetime = RESET) -> httpx.Headers:
    return httpx.Headers(
        {
            "x-ratelimit-limit": str(limit),
            "x-ratelimit-remaining": str(remaining),
            "x-ratelimit-used": str(limit - remaining),
            "x-ratelimit-reset": str(int(reset.timestamp())),
        }
    )


def graphql_block(remaining: int, *, limit: int = 5000) -> dict[str, object]:
    return {
        "limit": limit,
        "cost": 1,
        "remaining": remaining,
        "resetAt": RESET.isoformat(),
        "nodeCount": 50,
    }


# --- reading the budget -----------------------------------------------------


def test_rest_headers_become_a_snapshot() -> None:
    budget = RateLimitBudget(floor=500)
    budget.observe_rest(rest_headers(4938), now=NOW)

    snapshot = budget.snapshot(REST)
    assert snapshot is not None
    assert snapshot.remaining == 4938
    assert snapshot.limit == 5000
    assert snapshot.reset_at == RESET


def test_a_304_updates_the_budget_like_any_other_response() -> None:
    """304s carry the full header set and cost nothing.

    Ignoring them would let the limiter's view go stale during precisely the runs
    that are cheapest -- an incremental sync of an unchanged repository is almost
    entirely 304s.
    """
    budget = RateLimitBudget(floor=500)
    budget.observe_rest(rest_headers(4000), now=NOW)
    budget.observe_rest(rest_headers(4000), now=NOW)  # a 304 carries the same headers
    assert budget.remaining(REST, now=NOW) == 4000


def test_a_response_without_rate_limit_headers_leaves_the_budget_alone() -> None:
    """github.com/login/oauth carries no rate-limit headers.

    Treating their absence as zero would make the limiter refuse to work after
    every sign-in.
    """
    budget = RateLimitBudget(floor=500)
    budget.observe_rest(rest_headers(4000), now=NOW)
    budget.observe_rest(httpx.Headers({"content-type": "application/json"}), now=NOW)
    assert budget.remaining(REST, now=NOW) == 4000


def test_malformed_headers_are_ignored_rather_than_crashing() -> None:
    budget = RateLimitBudget(floor=500)
    budget.observe_rest(rest_headers(4000), now=NOW)
    budget.observe_rest(
        httpx.Headers({"x-ratelimit-limit": "lots", "x-ratelimit-remaining": "some"}),
        now=NOW,
    )
    assert budget.remaining(REST, now=NOW) == 4000


# --- the two budgets are independent ----------------------------------------


def test_graphql_and_rest_do_not_touch_each_other() -> None:
    """Measured in the spike: six GraphQL queries left X-RateLimit-Used unchanged."""
    budget = RateLimitBudget(floor=500)
    budget.observe_rest(rest_headers(4938), now=NOW)
    budget.observe_graphql(graphql_block(4801), now=NOW)

    assert budget.remaining(REST, now=NOW) == 4938
    assert budget.remaining(GRAPHQL, now=NOW) == 4801


def test_graphql_block_may_be_absent() -> None:
    budget = RateLimitBudget(floor=500)
    budget.observe_graphql(None, now=NOW)
    assert budget.remaining(GRAPHQL, now=NOW) is None


# --- the floor --------------------------------------------------------------


def test_sync_stops_at_the_floor_but_a_person_may_keep_going() -> None:
    """The budget a person needs is not the budget a background job may finish."""
    budget = RateLimitBudget(floor=500)
    budget.observe_rest(rest_headers(499), now=NOW)

    assert budget.may_spend(REST, interactive=False, now=NOW) is False
    assert budget.may_spend(REST, interactive=True, now=NOW) is True


def test_nobody_may_spend_a_budget_that_is_gone() -> None:
    budget = RateLimitBudget(floor=500)
    budget.observe_rest(rest_headers(0), now=NOW)

    assert budget.may_spend(REST, interactive=False, now=NOW) is False
    assert budget.may_spend(REST, interactive=True, now=NOW) is False


def test_an_unknown_budget_is_not_a_reason_to_refuse() -> None:
    """Before the first response there is nothing to go on.

    Refusing would mean never making the request that would tell us.
    """
    budget = RateLimitBudget(floor=500)
    assert budget.may_spend(REST, interactive=False, now=NOW) is True


def test_the_floor_applies_to_graphql_points_too() -> None:
    budget = RateLimitBudget(floor=500)
    budget.observe_graphql(graphql_block(100), now=NOW)
    assert budget.may_spend(GRAPHQL, interactive=False, now=NOW) is False


# --- the window rolls over --------------------------------------------------


def test_an_exhausted_budget_is_forgiven_once_the_window_resets() -> None:
    """A snapshot from before a reset says nothing about the budget now.

    Treating it as current is how a limiter refuses to work for an hour after a
    burst that has already been forgiven.
    """
    budget = RateLimitBudget(floor=500)
    budget.observe_rest(rest_headers(0), now=NOW)

    after = RESET + timedelta(seconds=1)
    assert budget.remaining(REST, now=after) is None
    assert budget.may_spend(REST, interactive=False, now=after) is True


def test_pause_length_is_the_time_until_reset() -> None:
    budget = RateLimitBudget(floor=500)
    budget.observe_rest(rest_headers(0), now=NOW)
    assert budget.pause_seconds(REST, now=NOW) == pytest.approx(1800.0)
    assert budget.pause_seconds(REST, now=RESET + timedelta(seconds=5)) == 0.0


# --- budgets belong to tokens, not to the process ---------------------------


def test_each_user_has_their_own_budget() -> None:
    """The limits are per authenticated token.

    One user exhausting theirs must not stop another user's sync.
    """
    registry = BudgetRegistry(floor=500)
    registry.for_user(1).observe_rest(rest_headers(10), now=NOW)
    registry.for_user(2).observe_rest(rest_headers(4000), now=NOW)

    assert registry.for_user(1).may_spend(REST, interactive=False, now=NOW) is False
    assert registry.for_user(2).may_spend(REST, interactive=False, now=NOW) is True

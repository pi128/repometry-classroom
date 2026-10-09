"""Which failures are worth retrying, and how long to wait.

The 403 tests are the ones that matter. GitHub uses that status for two unrelated
things -- a secondary rate limit that clears on its own, and a permissions refusal
that never will. Retrying the second burns the remaining budget on a request that
cannot succeed; treating the first as fatal kills a sync over a condition that
would have passed in thirty seconds.
"""

import random

import httpx
import pytest

from app.github.backoff import RetryPolicy, classify


def response(
    status: int, *, headers: dict[str, str] | None = None, json: object = None
) -> httpx.Response:
    return httpx.Response(status, headers=headers or {}, json=json)


# --- what gets retried ------------------------------------------------------


@pytest.mark.parametrize("status", [429, 500, 502, 503, 504])
def test_transient_failures_are_retried(status: int) -> None:
    assert classify(response(status)).should_retry is True


@pytest.mark.parametrize("status", [400, 401, 404, 405, 410, 422])
def test_permanent_failures_are_not(status: int) -> None:
    """Asking again cannot change the answer, and each attempt costs budget."""
    assert classify(response(status)).should_retry is False


def test_a_revoked_token_is_never_retried() -> None:
    """401 means the user withdrew access. Retrying is a slower way to fail."""
    decision = classify(response(401))
    assert decision.should_retry is False
    assert decision.reason == "fatal_401"


def test_success_is_not_a_retry() -> None:
    assert classify(response(200)).should_retry is False


# --- the two kinds of 403 ---------------------------------------------------


def test_a_403_with_retry_after_is_a_secondary_rate_limit() -> None:
    decision = classify(response(403, headers={"retry-after": "42"}))
    assert decision.should_retry is True
    assert decision.retry_after == 42.0


def test_a_403_with_an_exhausted_budget_is_the_primary_limit() -> None:
    decision = classify(response(403, headers={"x-ratelimit-remaining": "0"}))
    assert decision.should_retry is True
    assert decision.reason == "primary_budget_exhausted"


def test_a_403_whose_message_names_the_secondary_limit_is_retried() -> None:
    """GitHub sometimes sends neither header and says so in the body instead."""
    decision = classify(
        response(403, json={"message": "You have exceeded a secondary rate limit."})
    )
    assert decision.should_retry is True
    assert decision.reason == "secondary_rate_limit"


def test_a_plain_403_is_a_permissions_error_and_stays_fatal() -> None:
    """No Retry-After, budget intact, no rate-limit language.

    Retrying this would spend the rest of the hour on a request that will refuse
    every time.
    """
    decision = classify(
        response(
            403,
            headers={"x-ratelimit-remaining": "4900"},
            json={"message": "Must have admin rights to Repository."},
        )
    )
    assert decision.should_retry is False
    assert decision.reason == "forbidden"


def test_a_403_with_an_unparseable_body_is_still_fatal() -> None:
    decision = classify(
        httpx.Response(403, headers={"x-ratelimit-remaining": "4900"}, content=b"<html>")
    )
    assert decision.should_retry is False


# --- how long to wait -------------------------------------------------------


def test_retry_after_wins_over_our_own_guess() -> None:
    """GitHub knows when it will serve us again; guessing shorter wastes a request."""
    policy = RetryPolicy()
    assert policy.delay_for(1, retry_after=30.0) == 30.0


def test_an_absurd_retry_after_is_capped() -> None:
    """A sync is not held open for an hour on one request's say-so."""
    policy = RetryPolicy(max_honoured_retry_after=300.0)
    assert policy.delay_for(1, retry_after=3600.0) == 300.0


def test_an_http_date_retry_after_falls_back_to_our_backoff() -> None:
    """We do not parse the date form. Falling back is safe; guessing is not."""
    decision = classify(response(429, headers={"retry-after": "Wed, 21 Oct 2026 07:28:00 GMT"}))
    assert decision.should_retry is True
    assert decision.retry_after is None


class AlwaysMax(random.Random):
    """A Random that always returns the top of the range, so the ceiling is visible."""

    def uniform(self, a: float, b: float) -> float:
        return b


def test_delay_grows_exponentially_and_is_capped() -> None:
    policy = RetryPolicy(base_seconds=1.0, cap_seconds=60.0)
    ceilings = [policy.delay_for(n, rng=AlwaysMax()) for n in range(1, 9)]
    assert ceilings[:4] == [1.0, 2.0, 4.0, 8.0]
    assert ceilings[-1] == 60.0, "and it stops growing"


def test_delay_is_jittered_across_the_whole_range() -> None:
    """Full jitter, not a ceiling with a wobble.

    Several requests failing at once and backing off by a fixed schedule return
    together and collide again.
    """
    policy = RetryPolicy(base_seconds=1.0, cap_seconds=60.0)
    rng = random.Random(1234)
    draws = [policy.delay_for(5, rng=rng) for _ in range(200)]

    assert all(0.0 <= d <= 16.0 for d in draws)
    assert min(draws) < 2.0, "some draws should be near zero"
    assert max(draws) > 14.0, "and some near the ceiling"


def test_attempts_are_bounded() -> None:
    policy = RetryPolicy(max_attempts=5)
    assert policy.gives_up_after(4) is False
    assert policy.gives_up_after(5) is True

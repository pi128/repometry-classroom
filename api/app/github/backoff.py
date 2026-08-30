"""Deciding whether a failed request is worth trying again, and when.

The subtle part is 403. GitHub uses it for two unrelated things: a secondary rate
limit, which is temporary and should be retried after a wait, and a permissions
refusal, which is permanent and retrying only wastes budget. They are told apart
by `Retry-After`, by the primary budget being exhausted, and by GitHub's own
message text. Getting this wrong in either direction is expensive -- retry a
permissions error and you burn the remaining budget on a request that can never
succeed; treat a secondary limit as fatal and a sync dies on a condition that
would have cleared in thirty seconds.

Jitter is full jitter -- a uniform draw from zero to the ceiling, not the ceiling
plus a wobble. With several requests failing at once, backing off by a fixed
schedule means they all return together and collide again.
"""

import random
from dataclasses import dataclass

import httpx

# Retried: transient at GitHub's end, or a limit that clears on its own.
RETRYABLE_STATUSES = frozenset({429, 500, 502, 503, 504})

# Never retried: the answer will not change by asking again.
FATAL_STATUSES = frozenset({400, 401, 404, 405, 410, 422})

_SECONDARY_LIMIT_HINTS = ("secondary rate limit", "abuse detection", "rate limit")


@dataclass(frozen=True)
class RetryDecision:
    should_retry: bool
    reason: str
    retry_after: float | None = None


def _looks_like_a_limit(response: httpx.Response) -> tuple[bool, str]:
    """Distinguish a temporary 403 from a permanent one."""
    if "retry-after" in response.headers:
        return True, "retry_after_header"

    if response.headers.get("x-ratelimit-remaining") == "0":
        return True, "primary_budget_exhausted"

    try:
        message = str(response.json().get("message", "")).lower()
    except ValueError, AttributeError:
        message = ""
    if any(hint in message for hint in _SECONDARY_LIMIT_HINTS):
        return True, "secondary_rate_limit"

    return False, "forbidden"


def classify(response: httpx.Response) -> RetryDecision:
    """Whether this response is worth another attempt."""
    status = response.status_code

    if status < 400:
        return RetryDecision(should_retry=False, reason="ok")

    if status in FATAL_STATUSES:
        return RetryDecision(should_retry=False, reason=f"fatal_{status}")

    if status == httpx.codes.FORBIDDEN:
        temporary, reason = _looks_like_a_limit(response)
        return RetryDecision(
            should_retry=temporary,
            reason=reason,
            retry_after=_retry_after_seconds(response),
        )

    if status in RETRYABLE_STATUSES:
        return RetryDecision(
            should_retry=True,
            reason=f"retryable_{status}",
            retry_after=_retry_after_seconds(response),
        )

    return RetryDecision(should_retry=False, reason=f"unhandled_{status}")


def _retry_after_seconds(response: httpx.Response) -> float | None:
    raw = response.headers.get("retry-after")
    if raw is None:
        return None
    try:
        return max(0.0, float(raw))
    except ValueError:
        # Retry-After may be an HTTP date. We do not parse it: falling back to
        # our own backoff is safe, where guessing at a date is not.
        return None


@dataclass(frozen=True)
class RetryPolicy:
    max_attempts: int = 5
    base_seconds: float = 1.0
    cap_seconds: float = 60.0
    # A Retry-After longer than this is not worth holding a sync open for.
    max_honoured_retry_after: float = 300.0

    def delay_for(
        self,
        attempt: int,
        *,
        retry_after: float | None = None,
        rng: random.Random | None = None,
    ) -> float:
        """Seconds to wait before attempt number `attempt` (1-based).

        An explicit Retry-After wins: GitHub knows when it will serve us again
        and guessing shorter just wastes a request.
        """
        if retry_after is not None:
            return min(retry_after, self.max_honoured_retry_after)

        ceiling = min(self.cap_seconds, self.base_seconds * (2 ** (attempt - 1)))
        draw = rng or random
        return draw.uniform(0.0, ceiling)

    def gives_up_after(self, attempt: int) -> bool:
        return attempt >= self.max_attempts

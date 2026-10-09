"""Tracking what is left of GitHub's two rate limits.

REST and GraphQL are **separate budgets** with separate counters, and the spike
confirmed they move independently: after six GraphQL queries, `X-RateLimit-Used`
on REST had not changed. They are therefore tracked as two snapshots, never one
number.

Everything here is read from response headers and from the `rateLimit` block of a
GraphQL reply. **Never from `/rate_limit`.** The spike found that endpoint
reporting `used=0, remaining=5000` while real requests were visibly draining the
header counter -- a limiter that polled it would have believed it had a full
budget the entire time. Cause unknown; the remedy is to not depend on it.

State is in-process, which is correct for the same reason the auth rate limiter's
is: `docs/architecture.md` pins the API to a single worker because the sync
scheduler runs in-process. One worker, one set of counters. If that constraint
lifts, this and the scheduler move to Postgres together.
"""

from dataclasses import dataclass
from datetime import UTC, datetime

import httpx
import structlog

log = structlog.get_logger(__name__)

REST = "rest"
GRAPHQL = "graphql"


@dataclass(frozen=True)
class BudgetSnapshot:
    """What GitHub last told us about one budget."""

    limit: int
    remaining: int
    reset_at: datetime
    observed_at: datetime

    def is_stale(self, now: datetime) -> bool:
        """True once the reset time has passed.

        A snapshot from before a reset says nothing useful about the budget now:
        the window has rolled over and the allowance is back. Treating a stale
        snapshot as current is how a limiter refuses to start work for an hour
        after a burst that has already been forgiven.
        """
        return now >= self.reset_at

    def seconds_until_reset(self, now: datetime) -> float:
        return max(0.0, (self.reset_at - now).total_seconds())


def _parse_rest_headers(headers: httpx.Headers, now: datetime) -> BudgetSnapshot | None:
    """Read the four headers GitHub attaches to a rate-limited response.

    Returns None when they are absent, which is not an error: the OAuth endpoints
    on github.com carry no rate-limit headers, and a response without them must
    leave the last known budget alone rather than zeroing it.
    """
    try:
        limit = int(headers["x-ratelimit-limit"])
        remaining = int(headers["x-ratelimit-remaining"])
        reset = int(headers["x-ratelimit-reset"])
    except KeyError, ValueError:
        return None

    return BudgetSnapshot(
        limit=limit,
        remaining=remaining,
        reset_at=datetime.fromtimestamp(reset, tz=UTC),
        observed_at=now,
    )


class RateLimitBudget:
    """The two budgets belonging to one user's token."""

    def __init__(self, floor: int) -> None:
        # Below this many remaining, non-interactive work stops so that a person
        # clicking around still has requests to spend.
        self.floor = floor
        self._snapshots: dict[str, BudgetSnapshot] = {}

    def snapshot(self, kind: str) -> BudgetSnapshot | None:
        return self._snapshots.get(kind)

    def observe_rest(self, headers: httpx.Headers, *, now: datetime | None = None) -> None:
        """Update the REST budget from any response, including a 304.

        304s carry the full set of rate-limit headers and cost nothing, which is
        measured in `docs/github-api-findings.md` section 1. Skipping them would
        mean the limiter's view went stale during exactly the runs that are
        cheapest.
        """
        now = now or datetime.now(UTC)
        parsed = _parse_rest_headers(headers, now)
        if parsed is not None:
            self._snapshots[REST] = parsed

    def observe_graphql(
        self, rate_limit: dict[str, object] | None, *, now: datetime | None = None
    ) -> None:
        """Update the GraphQL budget from a query's own `rateLimit` block.

        GraphQL reports points, not requests, and the spike measured the cost
        tracking page size rather than node count: 50 pull requests with their
        reviews and timeline events cost 1 point, the same as 50 bare ones.
        """
        if not rate_limit:
            return
        now = now or datetime.now(UTC)
        try:
            limit = int(rate_limit["limit"])  # type: ignore[call-overload]
            remaining = int(rate_limit["remaining"])  # type: ignore[call-overload]
            reset_at = datetime.fromisoformat(str(rate_limit["resetAt"]))
        except KeyError, TypeError, ValueError:
            return

        if reset_at.tzinfo is None:
            reset_at = reset_at.replace(tzinfo=UTC)

        self._snapshots[GRAPHQL] = BudgetSnapshot(
            limit=limit, remaining=remaining, reset_at=reset_at, observed_at=now
        )

    def remaining(self, kind: str, *, now: datetime | None = None) -> int | None:
        """What is left, or None if we have not been told or the window rolled."""
        now = now or datetime.now(UTC)
        snapshot = self._snapshots.get(kind)
        if snapshot is None or snapshot.is_stale(now):
            return None
        return snapshot.remaining

    def may_spend(self, kind: str, *, interactive: bool, now: datetime | None = None) -> bool:
        """Whether a request of this kind may go out now.

        Interactive requests -- someone waiting on a page -- may spend down to the
        last unit. Sync work stops at the floor, which is the whole point of
        having one: the budget a person needs is not the budget a background job
        should be allowed to finish.
        """
        remaining = self.remaining(kind, now=now)
        if remaining is None:
            return True
        if interactive:
            return remaining > 0
        return remaining > self.floor

    def pause_seconds(self, kind: str, *, now: datetime | None = None) -> float:
        """How long until this kind of request is worth attempting again."""
        now = now or datetime.now(UTC)
        snapshot = self._snapshots.get(kind)
        if snapshot is None or snapshot.is_stale(now):
            return 0.0
        return snapshot.seconds_until_reset(now)


class BudgetRegistry:
    """One budget per user, because the limits are per authenticated token."""

    def __init__(self, floor: int) -> None:
        self._floor = floor
        self._budgets: dict[int, RateLimitBudget] = {}

    def for_user(self, user_id: int) -> RateLimitBudget:
        if user_id not in self._budgets:
            self._budgets[user_id] = RateLimitBudget(self._floor)
        return self._budgets[user_id]

    def clear(self) -> None:
        self._budgets.clear()

"""The GraphQL half of the client.

Used for pull requests, reviews, and the timeline events behind review turnaround,
because the REST list endpoint omits every size field -- one page of 100 pull
requests costs 1 + 100 REST requests there, against 1 to 2 points here.
`docs/github-api-findings.md` section 6.

Two things about GraphQL shape this module, both measured:

**There are no ETags.** Sending `If-None-Match` returns a full 200 body. The
conditional-request machinery in `rest.py` has no counterpart here, and the
GraphQL half of a sync is affordable for a different reason: cost tracks page
size rather than node count, so 50 pull requests with all their reviews and
timeline events cost the same 1 point as 50 bare ones.

**Failure arrives inside a 200.** A GraphQL error is reported in an `errors`
array with an HTTP 200 around it -- the same trap as the OAuth token exchange.
Checking the status code alone would mean treating a failed query as an empty
repository.
"""

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from random import Random
from typing import Any

import httpx
import structlog

from app.github.backoff import RetryPolicy, classify
from app.github.budget import GRAPHQL, RateLimitBudget
from app.github.errors import (
    GithubError,
    RateLimitExceededError,
    RetriesExhaustedError,
    TokenRevokedError,
)
from app.github.rest import TIMEOUT, Sleeper

log = structlog.get_logger(__name__)

GRAPHQL_URL = "https://api.github.com/graphql"

#: GitHub's own error classification. RATE_LIMITED is the only one worth waiting
#: out; the rest describe a query that will fail identically next time.
RATE_LIMITED = "RATE_LIMITED"


class GraphqlError(GithubError):
    """The query came back with an `errors` array."""

    def __init__(self, message: str, errors: list[dict[str, Any]]) -> None:
        super().__init__(message)
        self.errors = errors


@dataclass(frozen=True)
class GraphqlResult:
    data: dict[str, Any]
    cost: int | None
    remaining: int | None
    attempts: int


class GraphqlClient:
    def __init__(
        self,
        *,
        http: httpx.AsyncClient,
        token: str,
        budget: RateLimitBudget,
        policy: RetryPolicy | None = None,
        sleeper: Sleeper | None = None,
        rng: Random | None = None,
    ) -> None:
        self._http = http
        self._token = token
        self._budget = budget
        self._policy = policy or RetryPolicy()
        self._sleep: Sleeper = sleeper or asyncio.sleep
        self._rng = rng

    async def execute(
        self,
        query: str,
        variables: Mapping[str, Any] | None = None,
        *,
        interactive: bool = False,
    ) -> GraphqlResult:
        self._require_budget(interactive=interactive)

        attempt = 0
        while True:
            attempt += 1
            status: int | None
            retry_after: float | None = None
            try:
                response = await self._http.post(
                    GRAPHQL_URL,
                    json={"query": query, "variables": dict(variables or {})},
                    headers={
                        "Authorization": f"Bearer {self._token}",
                        "Accept": "application/vnd.github+json",
                    },
                    timeout=TIMEOUT,
                )
            except httpx.TransportError as exc:
                # Seen live: GitHub held a heavy pull request page past the read
                # timeout. Retry it like a 502. Raw, the httpx exception escaped
                # the sync, which only ends cleanly on a GithubError.
                status = None
                reason = f"transport_{exc.__class__.__name__}"
            else:
                status = response.status_code
                if status == httpx.codes.UNAUTHORIZED:
                    raise TokenRevokedError("GitHub rejected the stored token")

                if response.is_success:
                    try:
                        body = response.json()
                    except ValueError:
                        # GitHub sometimes answers a slow query with a 200 and
                        # an empty body. Retry it like a 502.
                        body = None
                    if isinstance(body, dict):
                        return self._interpret(body, attempt)
                    reason = "unreadable_200"
                else:
                    decision = classify(response)
                    if not decision.should_retry:
                        raise GithubError(
                            f"GraphQL request failed with {status} ({decision.reason})"
                        )
                    retry_after = decision.retry_after
                    reason = decision.reason

            if self._policy.gives_up_after(attempt):
                raise RetriesExhaustedError(
                    f"GraphQL request still failing after {attempt} attempts ({reason})",
                    attempts=attempt,
                    last_status=status,
                )

            delay = self._policy.delay_for(attempt, retry_after=retry_after, rng=self._rng)
            log.info(
                "graphql_retry",
                status=status,
                reason=reason,
                attempt=attempt,
                delay_seconds=round(delay, 2),
            )
            await self._sleep(delay)

    def _interpret(self, body: dict[str, Any], attempt: int) -> GraphqlResult:
        data = body.get("data") or {}

        # Record the budget before raising on errors: a failed query still spent
        # points, and a limiter that only learns from successes underestimates
        # what it has used.
        rate_limit = data.get("rateLimit") if isinstance(data, dict) else None
        self._budget.observe_graphql(rate_limit)

        errors = body.get("errors")
        if errors:
            self._raise_for_errors(errors)

        return GraphqlResult(
            data=data,
            cost=(rate_limit or {}).get("cost"),
            remaining=(rate_limit or {}).get("remaining"),
            attempts=attempt,
        )

    def _raise_for_errors(self, errors: list[dict[str, Any]]) -> None:
        """Any error fails the query, including one alongside partial data.

        GraphQL can return usable `data` next to an `errors` array. Ingesting
        that half-result would write a repository's history with a hole in it and
        record the run as a success, which is worse than failing: the gap is
        invisible afterwards and nothing goes back for it.
        """
        if any(e.get("type") == RATE_LIMITED for e in errors):
            pause = self._budget.pause_seconds(GRAPHQL)
            raise RateLimitExceededError(
                f"GraphQL points exhausted; refills in {pause:.0f}s",
                retry_at=datetime.now(UTC).timestamp() + pause,
            )

        messages = "; ".join(str(e.get("message", e)) for e in errors)
        raise GraphqlError(f"GraphQL query failed: {messages}", errors)

    def _require_budget(self, *, interactive: bool) -> None:
        if self._budget.may_spend(GRAPHQL, interactive=interactive):
            return
        pause = self._budget.pause_seconds(GRAPHQL)
        raise RateLimitExceededError(
            f"GraphQL points below the floor; refills in {pause:.0f}s",
            retry_at=datetime.now(UTC).timestamp() + pause,
        )

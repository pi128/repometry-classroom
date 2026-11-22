"""One conditional REST request, with the budget and the retries around it.

This is the single place a REST call to GitHub happens, so that four things are
impossible to forget: sending the stored ETag, recording what the response says
about the budget, refusing to start when the floor has been reached, and backing
off correctly on the failures that deserve it.

The budget is checked *before* the request goes out. A limiter that only reacts
to responses has already spent the request it was supposed to protect.
"""

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from random import Random
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx
import structlog

from app.github.backoff import RetryPolicy, classify
from app.github.budget import REST, RateLimitBudget
from app.github.cache import EtagStoreLike, url_cache_key
from app.github.errors import (
    GithubError,
    RateLimitExceededError,
    ResourceNotFoundError,
    ResourceTooLargeError,
    RetriesExhaustedError,
    TokenRevokedError,
)

log = structlog.get_logger(__name__)

API_BASE = "https://api.github.com"
TIMEOUT = httpx.Timeout(30.0, connect=10.0)

Sleeper = Callable[[float], Awaitable[None]]


def _too_large(response: httpx.Response) -> bool:
    try:
        message = str(response.json().get("message", "")).lower()
    except ValueError, AttributeError:
        return False
    return "too large" in message


@dataclass(frozen=True)
class FetchResult:
    """What one conditional GET produced."""

    status_code: int
    #: True when GitHub confirmed our cached copy. `payload` is None and the
    #: request cost nothing.
    not_modified: bool
    payload: Any
    headers: httpx.Headers
    attempts: int

    @property
    def link(self) -> str | None:
        """The Link header, which carries pagination cursors."""
        value: str | None = self.headers.get("link")
        return value


class RestFetcher:
    def __init__(
        self,
        *,
        http: httpx.AsyncClient,
        token: str,
        budget: RateLimitBudget,
        store: EtagStoreLike,
        policy: RetryPolicy | None = None,
        sleeper: Sleeper | None = None,
        rng: Random | None = None,
    ) -> None:
        self._http = http
        self._token = token
        self._budget = budget
        self._store = store
        self._policy = policy or RetryPolicy()
        self._sleep: Sleeper = sleeper or asyncio.sleep
        self._rng = rng

    def _headers(self, etag: str | None) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self._token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if etag:
            headers["If-None-Match"] = etag
        return headers

    async def get(
        self,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        interactive: bool = False,
        conditional: bool = True,
    ) -> FetchResult:
        url = path if path.startswith("http") else f"{API_BASE}{path}"
        key = url_cache_key(url, params)
        # Unconditional reads exist for snapshots: when one page of a list
        # changed, the pages that answered 304 have no body to rebuild from.
        etag = await self._store.get(key) if conditional else None

        self._require_budget(interactive=interactive)

        attempt = 0
        redirects = 0
        while True:
            attempt += 1
            # `params=None`, never `params={}`. httpx treats an empty mapping as
            # "replace the query string", which silently strips the `page=2` out
            # of a Link URL -- turning pagination into a loop that re-reads page
            # one until the page cap stops it.
            try:
                response = await self._http.get(
                    url,
                    params=dict(params) if params else None,
                    headers=self._headers(etag),
                    timeout=TIMEOUT,
                )
            except httpx.TransportError as exc:
                if self._policy.gives_up_after(attempt):
                    raise RetriesExhaustedError(
                        f"GET {url} transport failed after {attempt} attempts",
                        attempts=attempt,
                        last_status=None,
                    ) from exc
                await self._sleep(self._policy.delay_for(attempt, rng=self._rng))
                continue
            # Record what this response says about the budget before deciding
            # anything else -- including on a 304 and on an error, both of which
            # carry the full header set.
            self._budget.observe_rest(response.headers)

            if response.status_code in _REDIRECTS:
                # A renamed or transferred repository: GitHub points the old
                # path at /repositories/{id} and asks clients to follow it.
                # Only ever to the API host, so the token never leaves GitHub,
                # and only a few hops, so a loop cannot spin forever. A redirect
                # is not a failure, so it does not use up a retry attempt.
                url, params = _follow(url, params, response, redirects)
                redirects += 1
                attempt -= 1
                log.info("github_redirect_followed", status=response.status_code, url=url)
                continue

            if response.status_code == httpx.codes.NOT_MODIFIED:
                await self._store.touch(key)
                log.debug("github_not_modified", url=url)
                return FetchResult(304, True, None, response.headers, attempt)

            if response.status_code == httpx.codes.UNAUTHORIZED:
                raise TokenRevokedError("GitHub rejected the stored token")

            if response.status_code == httpx.codes.NOT_FOUND:
                raise ResourceNotFoundError(f"GET {url} returned 404")

            if response.is_success:
                returned = response.headers.get("etag")
                if returned:
                    await self._store.remember(key, returned)
                # 204 No Content: /contributors on an empty repository.
                payload = response.json() if response.content else None
                return FetchResult(response.status_code, False, payload, response.headers, attempt)

            if response.status_code == httpx.codes.FORBIDDEN and _too_large(response):
                raise ResourceTooLargeError(f"GET {url}: GitHub says it is too large to list")

            decision = classify(response)
            if not decision.should_retry:
                raise GithubError(
                    f"GET {url} failed with {response.status_code} ({decision.reason})"
                )

            if self._policy.gives_up_after(attempt):
                raise RetriesExhaustedError(
                    f"GET {url} still failing after {attempt} attempts",
                    attempts=attempt,
                    last_status=response.status_code,
                )

            delay = self._policy.delay_for(attempt, retry_after=decision.retry_after, rng=self._rng)
            log.info(
                "github_retry",
                url=url,
                status=response.status_code,
                reason=decision.reason,
                attempt=attempt,
                delay_seconds=round(delay, 2),
            )
            await self._sleep(delay)

    def _require_budget(self, *, interactive: bool) -> None:
        if self._budget.may_spend(REST, interactive=interactive):
            return
        pause = self._budget.pause_seconds(REST)
        raise RateLimitExceededError(
            f"REST budget below the floor; refills in {pause:.0f}s",
            retry_at=datetime.now(UTC).timestamp() + pause,
        )


_REDIRECTS = frozenset({301, 302, 307, 308})
_MAX_REDIRECTS = 3


def _follow(
    url: str,
    params: Mapping[str, Any] | None,
    response: httpx.Response,
    redirects: int,
) -> tuple[str, Mapping[str, Any] | None]:
    """Where a GitHub redirect points, if it is safe to go there."""
    if redirects >= _MAX_REDIRECTS:
        raise GithubError(f"GET {url}: too many redirects")
    location = response.headers.get("location")
    if not location:
        raise GithubError(f"GET {url}: redirect without a location")
    target = urljoin(url, location)
    parts = urlsplit(target)
    if parts.scheme != "https" or parts.netloc != urlsplit(API_BASE).netloc:
        raise GithubError(f"GET {url}: refused a redirect away from the GitHub API")
    # GitHub's Location keeps the query string; only resend our parameters
    # when it does not, so they are never doubled.
    return target, (None if parts.query else params)

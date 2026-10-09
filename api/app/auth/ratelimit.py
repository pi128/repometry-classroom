"""A fixed-window rate limiter for our own auth endpoints.

In-memory, which is correct here for a specific reason rather than by accident:
`docs/architecture.md` already constrains the API to a single worker, because the
sync scheduler runs in-process. One worker means one counter. If that constraint
is ever lifted, this becomes wrong at the same moment the scheduler does, and both
move to Postgres together.

The client address comes from `request.client.host` and never from
`X-Forwarded-For`. Trusting a header the client controls would let anyone bypass
the limiter by inventing a new address per request. Behind a proxy, uvicorn must
be run with `--proxy-headers --forwarded-allow-ips=<proxy>` so that
`request.client.host` is the real client -- that is a deployment setting, not
something this module should guess at.
"""

import time
from collections import defaultdict

from fastapi import HTTPException, Request, status

_WINDOW_SECONDS = 60

# bucket key -> (window started at, requests in this window)
_counters: dict[tuple[str, str], tuple[float, int]] = defaultdict(lambda: (0.0, 0))


def reset_rate_limits() -> None:
    """Drop all counters. Tests need each case to start from an empty limiter."""
    _counters.clear()


def _prune(now: float) -> None:
    """Discard windows that have expired.

    Without this the map grows one entry per address seen, forever. Pruning on
    each call is affordable because this only ever runs on auth endpoints.
    """
    stale = [key for key, (started, _) in _counters.items() if now - started >= _WINDOW_SECONDS]
    for key in stale:
        del _counters[key]


def enforce_rate_limit(bucket: str, request: Request, limit: int) -> None:
    now = time.monotonic()
    _prune(now)

    client = request.client.host if request.client else "unknown"
    key = (bucket, client)
    started, count = _counters[key]

    if now - started >= _WINDOW_SECONDS:
        _counters[key] = (now, 1)
        return

    if count >= limit:
        retry_after = max(1, int(_WINDOW_SECONDS - (now - started)))
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many sign-in attempts. Try again shortly.",
            headers={"Retry-After": str(retry_after)},
        )

    _counters[key] = (started, count + 1)

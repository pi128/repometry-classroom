"""Wiring the GitHub client into request handling.

One `httpx.AsyncClient` for the whole process, created at startup and closed at
shutdown. The brief asks for connection pooling and this is what provides it: a
client per request would open a fresh TLS connection to api.github.com every
time, which on a sync of several hundred pages is most of the wall clock.

The budget registry is a process-wide singleton for the same reason the auth rate
limiter is -- one worker, one set of counters -- and is reset between tests.
"""

from functools import lru_cache

import httpx
from fastapi import Request

from app.config import get_settings
from app.github.backoff import RetryPolicy
from app.github.budget import BudgetRegistry

POOL = httpx.Limits(max_connections=20, max_keepalive_connections=10)
TIMEOUT = httpx.Timeout(30.0, connect=10.0)


def new_http_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(limits=POOL, timeout=TIMEOUT)


def get_http(request: Request) -> httpx.AsyncClient:
    client: httpx.AsyncClient = request.app.state.http
    return client


@lru_cache
def get_budget_registry() -> BudgetRegistry:
    return BudgetRegistry(get_settings().rate_limit_floor)


def reset_budget_registry() -> None:
    get_budget_registry.cache_clear()


def retry_policy() -> RetryPolicy:
    """The configured backoff, so every client in the app agrees on it."""
    settings = get_settings()
    return RetryPolicy(
        max_attempts=settings.github_max_attempts,
        base_seconds=settings.github_retry_base_seconds,
        cap_seconds=settings.github_retry_cap_seconds,
    )

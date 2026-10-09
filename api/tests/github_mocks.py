"""Shared GitHub mocks.

A sync touches every endpoint below, and it gains more as resources are added. Tests
about the run machinery, or about one resource, still have to answer for all of
them -- otherwise adding a resource breaks every suite that was not about it.

These helpers register the quiet answer for everything, and a test overrides the
one endpoint it actually cares about by keeping the route object they return.
Re-registering the same path instead adds a *second* route that answers with an
empty body rather than replacing the first.
"""

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import respx


def rate_limit_headers(remaining: int = 4900) -> dict[str, str]:
    reset = datetime.now(UTC) + timedelta(minutes=30)
    return {
        "x-ratelimit-limit": "5000",
        "x-ratelimit-remaining": str(remaining),
        "x-ratelimit-used": str(5000 - remaining),
        "x-ratelimit-reset": str(int(reset.timestamp())),
    }


def empty_pull_request_page() -> dict[str, Any]:
    return {
        "data": {
            "rateLimit": {
                "limit": 5000,
                "cost": 1,
                "remaining": 4900,
                "resetAt": (datetime.now(UTC) + timedelta(minutes=30)).isoformat(),
                "nodeCount": 0,
            },
            "repository": {
                "pullRequests": {
                    "pageInfo": {"hasNextPage": False, "endCursor": None},
                    "nodes": [],
                }
            },
        }
    }


def mock_quiet_resources(owner: str = "encode", name: str = "httpx") -> dict[str, Any]:
    """Every resource a sync reads, answering with nothing. Returns the routes."""
    graphql = respx.post("https://api.github.com/graphql").mock(
        return_value=httpx.Response(200, json=empty_pull_request_page())
    )
    issues = respx.get(host="api.github.com", path=f"/repos/{owner}/{name}/issues").mock(
        return_value=httpx.Response(200, json=[], headers=rate_limit_headers())
    )
    commits = respx.get(host="api.github.com", path=f"/repos/{owner}/{name}/commits").mock(
        return_value=httpx.Response(200, json=[], headers=rate_limit_headers())
    )
    languages = respx.get(host="api.github.com", path=f"/repos/{owner}/{name}/languages").mock(
        return_value=httpx.Response(200, json={}, headers=rate_limit_headers())
    )
    contributors = respx.get(
        host="api.github.com", path=f"/repos/{owner}/{name}/contributors"
    ).mock(return_value=httpx.Response(204, headers=rate_limit_headers()))
    return {
        "graphql": graphql,
        "issues": issues,
        "commits": commits,
        "languages": languages,
        "contributors": contributors,
    }

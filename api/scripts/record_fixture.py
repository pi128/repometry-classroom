"""Record a slice of a real repository, for tests and demo mode.

Run by hand, rarely:

    cd api && GH_TOKEN=$(gh auth token) uv run python scripts/record_fixture.py
    cd api && GH_TOKEN=$(gh auth token) uv run python scripts/record_fixture.py --extend

Why a recording rather than hand-written payloads: hand-written fixtures encode
what we *think* GitHub returns. Three of this project's bugs came from the gap
between that and what it actually returns -- a token exchange that fails inside a
200, an `errors` array beside usable data, a `since` parameter silently ignored.
A recording closes that gap for everything downstream of it.

The slice is bounded on purpose. A full dump does not fit under the repository's
512KB file limit, and for golden-file metric tests a few hundred pull requests is
better input than several thousand: small enough to reason about when a number
moves, large enough that medians mean something.

The repository is pydantic/pydantic rather than encode/httpx, which was the
earlier choice on review density. httpx has **issues disabled** -- `has_issues`
is false, and the 143 its API reports as `open_issues_count` are pull requests,
because that field counts both. A fixture recorded from it contained six hundred
items from /issues and not one issue, which would have left issue lead time with
no data at all on the demo repository. Checking review coverage and missing that
is the same mistake in a different place, so: pydantic/pydantic has 5,723 real
issues, 4,105 merged pull requests, and 50% review coverage.
"""

import gzip
import json
import os
import pathlib
import sys
from typing import Any

import httpx

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.github.queries import PULL_REQUESTS

OWNER, NAME = "pydantic", "pydantic"
PR_PAGES = 4
PR_PAGE_SIZE = 50
ISSUE_PAGES = 3
OUT = pathlib.Path(__file__).resolve().parents[1] / "tests/fixtures/pydantic-pydantic.json.gz"

token = os.environ.get("GH_TOKEN")
if not token:
    sys.exit(
        "GH_TOKEN not set. Try: GH_TOKEN=$(gh auth token) uv run python scripts/record_fixture.py"
    )

rest_headers = {
    "Authorization": f"Bearer {token}",
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
    "User-Agent": "sp29-fixture-recorder",
}

# Fields ingestion reads from a /contributors entry. The full entries carry a
# dozen API URLs each, and 800 of them would push the fixture past the
# repository's 512KB file limit for data nothing reads.
CONTRIBUTOR_FIELDS = (
    "login",
    "id",
    "node_id",
    "avatar_url",
    "type",
    "contributions",
    "name",
    "email",
)


def extend() -> None:
    """Add /languages and /contributors to the existing recording.

    The pull requests, issues and commits are left exactly as recorded, so the
    Phase 3 golden numbers do not move. `recorded_at` says which parts are newer.
    """
    import datetime

    bundle = json.loads(gzip.decompress(OUT.read_bytes()))
    with httpx.Client(timeout=60.0) as client:
        languages = (
            client.get(
                f"https://api.github.com/repos/{OWNER}/{NAME}/languages", headers=rest_headers
            )
            .raise_for_status()
            .json()
        )
        contributors: list[Any] = []
        url: str | None = (
            f"https://api.github.com/repos/{OWNER}/{NAME}/contributors?anon=1&per_page=100"
        )
        while url:
            response = client.get(url, headers=rest_headers)
            response.raise_for_status()
            contributors.extend(
                {k: e[k] for k in CONTRIBUTOR_FIELDS if k in e} for e in response.json()
            )
            url = response.links.get("next", {}).get("url")
    today = datetime.date.today().isoformat()
    bundle["languages"] = languages
    bundle["contributors"] = contributors
    recorded = bundle.setdefault("recorded_at", {})
    recorded.setdefault("pull_requests", "2026-08-31")
    recorded.setdefault("issues", "2026-08-31")
    recorded.setdefault("commits", "2026-08-31")
    recorded["languages"] = today
    recorded["contributors"] = today
    OUT.write_bytes(gzip.compress(json.dumps(bundle).encode(), 9))
    anonymous = sum(1 for c in contributors if c.get("type") == "Anonymous")
    print(
        f"extended {OUT.name} ({OUT.stat().st_size / 1024:.0f} KB): "
        f"{len(languages)} languages, {len(contributors)} contributors ({anonymous} anonymous)"
    )


if "--extend" in sys.argv:
    extend()
    sys.exit(0)

with httpx.Client(timeout=60.0) as client:
    print(f"recording {OWNER}/{NAME} ...")

    repository = (
        client.get(f"https://api.github.com/repos/{OWNER}/{NAME}", headers=rest_headers)
        .raise_for_status()
        .json()
    )

    pull_request_pages = []
    cursor = None
    for page in range(PR_PAGES):
        raw = client.post(
            "https://api.github.com/graphql",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "query": PULL_REQUESTS,
                "variables": {
                    "owner": OWNER,
                    "name": NAME,
                    "first": PR_PAGE_SIZE,
                    "after": cursor,
                    "reviews": 50,
                    "timeline": 50,
                },
            },
        )
        if raw.status_code != 200 or not raw.content:
            sys.exit(f"GraphQL page {page + 1}: HTTP {raw.status_code} {raw.text[:300]!r}")
        response = raw.json()
        if "errors" in response:
            sys.exit(f"GraphQL error: {response['errors']}")
        pull_request_pages.append(response)
        info = response["data"]["repository"]["pullRequests"]["pageInfo"]
        print(f"  pull requests page {page + 1}: cost {response['data']['rateLimit']['cost']}")
        if not info["hasNextPage"]:
            break
        cursor = info["endCursor"]

    # Several pages, because /issues returns pull requests too and on a busy
    # repository the first page can be entirely pull requests -- which makes for
    # a fixture with no issues in it at all.
    issues: list[Any] = []
    for page in range(1, ISSUE_PAGES + 1):
        batch = (
            client.get(
                f"https://api.github.com/repos/{OWNER}/{NAME}/issues",
                headers=rest_headers,
                params={
                    "state": "all",
                    "per_page": 100,
                    "sort": "updated",
                    "direction": "desc",
                    "page": page,
                },
            )
            .raise_for_status()
            .json()
        )
        if not batch:
            break
        issues.extend(batch)
        real = len([i for i in issues if "pull_request" not in i])
        print(f"  issues page {page}: {len(issues)} items, {real} of them real issues")
        if real >= 40:
            break

    commits = (
        client.get(
            f"https://api.github.com/repos/{OWNER}/{NAME}/commits",
            headers=rest_headers,
            params={"sha": repository["default_branch"], "per_page": 100},
        )
        .raise_for_status()
        .json()
    )

bundle = {
    "recorded_from": f"{OWNER}/{NAME}",
    "repository": repository,
    "pull_request_pages": pull_request_pages,
    "issues": issues,
    "commits": commits,
}

OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.write_bytes(gzip.compress(json.dumps(bundle).encode(), 9))

nodes = sum(len(p["data"]["repository"]["pullRequests"]["nodes"]) for p in pull_request_pages)
print(
    f"wrote {OUT.relative_to(OUT.parents[2])} "
    f"({OUT.stat().st_size / 1024:.0f} KB): "
    f"{nodes} pull requests, {len(issues)} issues, {len(commits)} commits"
)

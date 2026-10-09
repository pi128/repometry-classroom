"""Replay the recorded repository through real ingestion, with no network.

The recording (`tests/fixtures/pydantic-pydantic.json.gz`, written by
`scripts/record_fixture.py`) goes in through the same parsers and upserts a live
sync uses. Demo mode, the golden metric file, and its update script all load
data this way, so if ingestion is wrong, all three are wrong the same way --
which is the point of sharing it.
"""

import gzip
import json
import pathlib
from dataclasses import dataclass
from typing import Any, cast

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.github.graphql import GraphqlClient, GraphqlResult
from app.github.rest import FetchResult, RestFetcher
from app.models import Repository
from app.services.commits import sync_commits
from app.services.issues import sync_issues
from app.services.pull_requests import sync_pull_requests
from app.services.repositories import parse_facts, upsert_repository
from app.services.snapshot import sync_contributors, sync_languages

FIXTURE_PATH = (
    pathlib.Path(__file__).resolve().parents[1] / "tests/fixtures/pydantic-pydantic.json.gz"
)


def load_bundle(path: pathlib.Path = FIXTURE_PATH) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(gzip.decompress(path.read_bytes()))
    return loaded


class _FixtureFetcher:
    """Answers like RestFetcher, from the recording instead of the network."""

    def __init__(self, bundle: dict[str, Any]) -> None:
        self._bundle = bundle

    async def get(
        self,
        path: str,
        *,
        params: Any = None,
        interactive: bool = False,
        conditional: bool = True,
    ) -> FetchResult:
        payload: Any = []
        if path.endswith("/issues"):
            payload = self._bundle["issues"]
        elif path.endswith("/commits"):
            payload = self._bundle["commits"]
        elif path.endswith("/languages"):
            payload = self._bundle.get("languages", {})
        elif path.endswith("/contributors"):
            payload = self._bundle.get("contributors", [])
        return FetchResult(200, False, payload, httpx.Headers({}), 1)


class _FixtureGraphql:
    """Answers like GraphqlClient, page by recorded page."""

    def __init__(self, bundle: dict[str, Any]) -> None:
        # Deep-copied so marking the last page does not mutate the caller's bundle.
        self._pages: list[dict[str, Any]] = json.loads(json.dumps(bundle["pull_request_pages"]))
        self._index = 0

    async def execute(
        self, query: str, variables: Any = None, *, interactive: bool = False
    ) -> GraphqlResult:
        if self._index >= len(self._pages):
            empty = {
                "repository": {"pullRequests": {"pageInfo": {"hasNextPage": False}, "nodes": []}}
            }
            return GraphqlResult(data=empty, cost=0, remaining=None, attempts=1)
        page = self._pages[self._index]["data"]
        self._index += 1
        # The recording is a slice; tell the walker to stop at its end.
        if self._index >= len(self._pages):
            page["repository"]["pullRequests"]["pageInfo"]["hasNextPage"] = False
        return GraphqlResult(data=page, cost=page["rateLimit"]["cost"], remaining=None, attempts=1)


@dataclass
class ReplayStats:
    pull_requests: int
    reviews: int
    review_requests: int
    issues: int
    pull_requests_skipped: int
    commits: int
    merges: int
    languages: int
    contributors: int


async def ingest_bundle(
    session: AsyncSession, bundle: dict[str, Any], *, added_by: int | None
) -> tuple[Repository, ReplayStats]:
    repository = await upsert_repository(
        session, parse_facts(bundle["repository"]), added_by=added_by
    )
    # The fakes match the real clients' call shapes, not their classes.
    gql = cast(GraphqlClient, _FixtureGraphql(bundle))
    rest = cast(RestFetcher, _FixtureFetcher(bundle))
    prs = await sync_pull_requests(session, gql, repository, since=None, max_pages=10)
    issues = await sync_issues(session, rest, repository, since=None, max_pages=1)
    commits = await sync_commits(session, rest, repository, since=None, max_pages=1)
    languages = await sync_languages(session, rest, repository)
    contributors = await sync_contributors(session, rest, repository, max_pages=1)
    stats = ReplayStats(
        pull_requests=prs.pull_requests,
        reviews=prs.reviews,
        review_requests=prs.review_requests,
        issues=issues.issues,
        pull_requests_skipped=issues.pull_requests_skipped,
        commits=commits.commits,
        merges=commits.merges,
        languages=languages.count or 0,
        contributors=contributors.count or 0,
    )
    return repository, stats

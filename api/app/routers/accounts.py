"""Account reports: upload a list of GitHub accounts, poll until the figures are in.

A report reads a few requests per repository from GitHub, so a list of 25 accounts
takes a minute or two. Starting it returns at once with an id; the page polls.

Reports live in this process's memory, keyed to the user who started them, and are
never written to the database. The API runs a single worker (the scheduler needs
that already), so memory is shared by every request. A restart forgets reports,
which is acceptable for a snapshot the page lets you export as CSV.
"""

import asyncio
import secrets
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Annotated, Any

import httpx
import structlog
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import RequiredSession
from app.db import get_session
from app.github.cache import NullEtagStore
from app.github.deps import get_budget_registry, get_http, retry_policy
from app.github.errors import RateLimitExceededError, TokenRevokedError
from app.github.graphql import GraphqlClient
from app.github.rest import RestFetcher
from app.routers.repositories import _token_or_401
from app.services.accounts import Target, analyse_target, parse_targets

log = structlog.get_logger(__name__)

router = APIRouter(prefix="/api/accounts", tags=["accounts"])

#: Reports kept per user; starting another drops the oldest.
KEEP_PER_USER = 5
ACCOUNT_CONCURRENCY = 2


@dataclass
class Report:
    id: str
    user_id: int
    max_repos: int
    targets: list[Target]
    rejected: list[dict[str, Any]]
    created_at: str
    status: str = "running"
    error: str | None = None
    results: dict[str, dict[str, Any]] = field(default_factory=dict)
    finished_at: str | None = None
    task: asyncio.Task[None] | None = None

    def out(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "status": self.status,
            "error": self.error,
            "created_at": self.created_at,
            "finished_at": self.finished_at,
            "max_repos": self.max_repos,
            "total": len(self.targets),
            "done": len(self.results),
            "rejected": self.rejected,
            # In list order, with a placeholder for those still being read.
            "accounts": [
                self.results.get(t.key, {"target": t.key, "login": t.login, "pending": True})
                for t in self.targets
            ],
        }


_reports: dict[str, Report] = {}


def reset_reports() -> None:
    """For tests: forget every report and cancel any still running."""
    for report in _reports.values():
        if report.task and not report.task.done():
            report.task.cancel()
    _reports.clear()


class StartIn(BaseModel):
    text: str = Field(min_length=1, max_length=200_000)
    max_repos: int = Field(default=20, ge=1, le=100)


async def _run(report: Report, rest: RestFetcher, graphql: GraphqlClient) -> None:
    gate = asyncio.Semaphore(ACCOUNT_CONCURRENCY)

    async def one(target: Target) -> None:
        async with gate:
            report.results[target.key] = await analyse_target(
                rest, target, max_repos=report.max_repos, graphql=graphql
            )

    try:
        await asyncio.gather(*(one(t) for t in report.targets))
        report.status = "done"
    except RateLimitExceededError:
        report.status = "failed"
        report.error = "GitHub's hourly request limit for your account ran out. Try again later."
    except TokenRevokedError:
        report.status = "failed"
        report.error = "GitHub no longer accepts your sign-in. Sign out and back in."
    except Exception:
        log.exception("account_report_failed", report=report.id)
        report.status = "failed"
        report.error = "The report stopped unexpectedly."
    finally:
        report.finished_at = datetime.now(UTC).isoformat()


@router.post("/reports", status_code=status.HTTP_202_ACCEPTED)
async def start_report(
    body: StartIn,
    user_session: RequiredSession,
    db: Annotated[AsyncSession, Depends(get_session)],
    http: Annotated[httpx.AsyncClient, Depends(get_http)],
) -> dict[str, Any]:
    parsed = parse_targets(body.text)
    rejected = [r.__dict__ for r in parsed.rejected]
    if not parsed.targets:
        first = parsed.rejected[0] if parsed.rejected else None
        why = f" Line {first.line} ({first.text!r}): {first.reason}." if first else ""
        raise HTTPException(status_code=422, detail=f"No GitHub accounts found in that list.{why}")
    token = await _token_or_401(db, user_session)
    user_id = user_session.user.id
    budget = get_budget_registry().for_user(user_id)
    rest = RestFetcher(
        http=http, token=token, budget=budget, store=NullEtagStore(), policy=retry_policy()
    )
    graphql = GraphqlClient(http=http, token=token, budget=budget, policy=retry_policy())

    mine = sorted(
        (r for r in _reports.values() if r.user_id == user_id), key=lambda r: r.created_at
    )
    for old in mine[: max(0, len(mine) - KEEP_PER_USER + 1)]:
        if old.task and not old.task.done():
            old.task.cancel()
        _reports.pop(old.id, None)

    report = Report(
        id=secrets.token_urlsafe(12),
        user_id=user_id,
        max_repos=body.max_repos,
        targets=parsed.targets,
        rejected=rejected,
        created_at=datetime.now(UTC).isoformat(),
    )
    _reports[report.id] = report
    report.task = asyncio.create_task(_run(report, rest, graphql))
    log.info("account_report_started", report=report.id, targets=len(parsed.targets))
    return report.out()


@router.get("/reports/{report_id}")
async def get_report(report_id: str, user_session: RequiredSession) -> dict[str, Any]:
    report = _reports.get(report_id)
    # Someone else's report is indistinguishable from one that does not exist.
    if report is None or report.user_id != user_session.user.id:
        raise HTTPException(status_code=404, detail="No such report.")
    return report.out()

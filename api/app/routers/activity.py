"""Commit patterns and the issue lifecycle for one repository.

One endpoint for both: the page shows them together and re-asks for them each
time the window changes. Like every repository read, it goes through
`authorized_repository`, and it returns counts only -- no people, no emails.
"""

from datetime import date, datetime
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import RequiredSession
from app.db import get_session
from app.github.deps import get_http
from app.metrics.activity import commit_patterns, issue_lifecycle
from app.metrics.bots import bot_logins
from app.metrics.window import Window, WindowError
from app.routers.repositories import authorized_repository

router = APIRouter(prefix="/api/repositories", tags=["activity"])


class CommitWeekOut(BaseModel):
    week: date
    commits: int
    authors: int


class CommitPatternsOut(BaseModel):
    total: int
    authors: int
    grid: list[list[int]]
    weekly: list[CommitWeekOut]


class IssueWeekOut(BaseModel):
    week: date
    opened: int
    closed: int
    open_at_end: int


class IssueLifecycleOut(BaseModel):
    opened: int
    closed: int
    open_now: int
    closed_by_reason: dict[str, int]
    weekly: list[IssueWeekOut]


class ActivityOut(BaseModel):
    since: datetime
    until: datetime
    commits: CommitPatternsOut
    issues: IssueLifecycleOut


@router.get("/{repository_id}/activity", response_model=ActivityOut)
async def get_activity(
    repository_id: int,
    user_session: RequiredSession,
    db: Annotated[AsyncSession, Depends(get_session)],
    http: Annotated[httpx.AsyncClient, Depends(get_http)],
    since: datetime | None = None,
    until: datetime | None = None,
) -> ActivityOut:
    try:
        window = Window.build(since, until)
    except WindowError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc

    repository, _ = await authorized_repository(repository_id, user_session, db, http)
    logins = bot_logins()
    commits = await commit_patterns(db, repository.id, window, logins)
    issues = await issue_lifecycle(db, repository.id, window, logins)
    return ActivityOut(
        since=window.since,
        until=window.until,
        commits=CommitPatternsOut(
            total=commits.total,
            authors=commits.authors,
            grid=commits.grid,
            weekly=[CommitWeekOut(**vars(w)) for w in commits.weekly],
        ),
        issues=IssueLifecycleOut(
            opened=issues.opened,
            closed=issues.closed,
            open_now=issues.open_now,
            closed_by_reason=issues.closed_by_reason,
            weekly=[IssueWeekOut(**vars(w)) for w in issues.weekly],
        ),
    )

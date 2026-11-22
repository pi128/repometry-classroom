"""Every repository the user can see, side by side, for one window.

The management hub's data. It reads the recorded access (`visible_to`), as the
repository list does, rather than asking GitHub about each repository: a hub
of ten repositories would otherwise spend ten requests of the user's hourly
budget to render. Every figure comes from the same queries as the repository
page, so the two can never disagree.
"""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import RequiredSession
from app.db import get_session
from app.metrics.activity import commit_patterns, issue_lifecycle
from app.metrics.bots import bot_logins
from app.metrics.contributors import contributors_report
from app.metrics.service import MetricResult, compute_all
from app.metrics.window import Window, WindowError
from app.services.repositories import visible_to

router = APIRouter(prefix="/api", tags=["hub"])


class FigureOut(BaseModel):
    """A median, or null when too few items to show one."""

    median: float | None
    n: int


class HubRepositoryOut(BaseModel):
    id: int
    owner: str
    name: str
    last_synced_at: datetime | None
    cycle_time: FigureOut
    time_to_first_review: FigureOut
    merged_prs: int
    merged_unreviewed: int
    commits: int
    issues_opened: int
    issues_closed: int
    issues_open: int
    people: int


class HubTotalsOut(BaseModel):
    repositories: int
    synced: int
    merged_prs: int
    merged_unreviewed: int
    commits: int
    issues_opened: int
    issues_closed: int
    issues_open: int
    people: int


class HubOut(BaseModel):
    since: datetime
    until: datetime
    totals: HubTotalsOut
    repositories: list[HubRepositoryOut]


def _figure(result: MetricResult) -> FigureOut:
    summary = result.summary
    shown = not summary.suppressed and summary.median is not None
    return FigureOut(median=summary.median if shown else None, n=summary.n)


@router.get("/hub", response_model=HubOut)
async def get_hub(
    user_session: RequiredSession,
    db: Annotated[AsyncSession, Depends(get_session)],
    since: datetime | None = None,
    until: datetime | None = None,
) -> HubOut:
    try:
        window = Window.build(since, until)
    except WindowError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc

    logins = bot_logins()
    rows: list[HubRepositoryOut] = []
    everyone: set[str] = set()
    for repo in await visible_to(db, user_session.user):
        results = {r.key: r for r in await compute_all(db, repo.id, window, logins)}
        commits = await commit_patterns(db, repo.id, window, logins)
        issues = await issue_lifecycle(db, repo.id, window, logins)
        people = await contributors_report(db, repo.id, window, logins)
        # One person across repositories is one login; email-only people stay
        # per repository, since their name is all we have to match on.
        names = {p.login if not p.email_only else f"{repo.id}:{p.login}" for p in people.people}
        everyone |= names
        rows.append(
            HubRepositoryOut(
                id=repo.id,
                owner=repo.owner,
                name=repo.name,
                last_synced_at=repo.last_synced_at,
                cycle_time=_figure(results["cycle_time"]),
                time_to_first_review=_figure(results["time_to_first_review"]),
                merged_prs=results["cycle_time"].summary.n,
                merged_unreviewed=results["time_to_first_review"].counts.get(
                    "merged_unreviewed", 0
                ),
                commits=commits.total,
                issues_opened=issues.opened,
                issues_closed=issues.closed,
                issues_open=issues.open_now,
                people=len(names),
            )
        )

    return HubOut(
        since=window.since,
        until=window.until,
        totals=HubTotalsOut(
            repositories=len(rows),
            synced=sum(1 for r in rows if r.last_synced_at is not None),
            merged_prs=sum(r.merged_prs for r in rows),
            merged_unreviewed=sum(r.merged_unreviewed for r in rows),
            commits=sum(r.commits for r in rows),
            issues_opened=sum(r.issues_opened for r in rows),
            issues_closed=sum(r.issues_closed for r in rows),
            issues_open=sum(r.issues_open for r in rows),
            people=len(everyone),
        ),
        repositories=rows,
    )

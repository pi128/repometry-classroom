"""Delivery metrics for one repository.

One call returns all seven, because the page shows all seven and seven round
trips would each pay for the access check. The window is validated before the
access check runs: a malformed request is the caller's error whichever
repository it names, and answering it first leaks nothing.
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
from app.metrics.bots import bot_logins
from app.metrics.service import MetricResult, compute_all
from app.metrics.stats import Summary
from app.metrics.window import Window, WindowError
from app.routers.repositories import authorized_repository

router = APIRouter(prefix="/api/repositories", tags=["metrics"])


class SummaryOut(BaseModel):
    n: int
    median: float | None
    p75: float | None
    suppressed: bool

    @classmethod
    def of(cls, s: Summary) -> SummaryOut:
        return cls(n=s.n, median=s.median, p75=s.p75, suppressed=s.suppressed)


class WeekOut(SummaryOut):
    week: date


class ReviewerOut(SummaryOut):
    login: str


class ShareOut(BaseModel):
    n: int
    value: float | None
    suppressed: bool


class MetricOut(BaseModel):
    key: str
    unit: str
    summary: SummaryOut
    weekly: list[WeekOut]
    counts: dict[str, int]
    by_reviewer: list[ReviewerOut] | None
    share: ShareOut | None

    @classmethod
    def of(cls, r: MetricResult) -> MetricOut:
        return cls(
            key=r.key,
            unit=r.unit,
            summary=SummaryOut.of(r.summary),
            weekly=[
                WeekOut(week=w.week, **SummaryOut.of(w.summary).model_dump()) for w in r.weekly
            ],
            counts=r.counts,
            by_reviewer=(
                [
                    ReviewerOut(login=g.name, **SummaryOut.of(g.summary).model_dump())
                    for g in r.by_reviewer
                ]
                if r.by_reviewer is not None
                else None
            ),
            share=(
                ShareOut(n=r.share.n, value=r.share.value, suppressed=r.share.suppressed)
                if r.share is not None
                else None
            ),
        )


class MetricsReportOut(BaseModel):
    repository_id: int
    owner: str
    name: str
    since: datetime
    until: datetime
    last_synced_at: datetime | None
    metrics: list[MetricOut]


@router.get("/{repository_id}/metrics", response_model=MetricsReportOut)
async def get_metrics(
    repository_id: int,
    user_session: RequiredSession,
    db: Annotated[AsyncSession, Depends(get_session)],
    http: Annotated[httpx.AsyncClient, Depends(get_http)],
    since: datetime | None = None,
    until: datetime | None = None,
) -> MetricsReportOut:
    try:
        window = Window.build(since, until)
    except WindowError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc

    repository, _ = await authorized_repository(repository_id, user_session, db, http)
    results = await compute_all(db, repository.id, window, bot_logins())
    return MetricsReportOut(
        repository_id=repository.id,
        owner=repository.owner,
        name=repository.name,
        since=window.since,
        until=window.until,
        last_synced_at=repository.last_synced_at,
        metrics=[MetricOut.of(r) for r in results],
    )

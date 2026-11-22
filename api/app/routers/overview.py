"""What a repository is, and who works on it.

Two endpoints rather than one: the summary and languages do not depend on the
window, and the page re-asks for contributors each time the window changes.
Both go through `authorized_repository`, like every endpoint that reads
repository data. Neither ever returns an email address.
"""

from datetime import datetime
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import RequiredSession
from app.db import get_session
from app.github.deps import get_http
from app.metrics.bots import bot_logins
from app.metrics.contributors import Activity, contributors_report
from app.metrics.window import Window, WindowError
from app.models import RepositoryLanguage, RepositorySnapshotStatus
from app.routers.repositories import authorized_repository

router = APIRouter(prefix="/api/repositories", tags=["overview"])


class SummaryOut(BaseModel):
    owner: str
    name: str
    description: str | None
    homepage: str | None
    stars: int | None
    forks: int | None
    watchers: int | None
    open_issues_and_prs: int | None
    license_spdx: str | None
    topics: list[str]
    archived: bool | None
    primary_language: str | None
    github_created_at: datetime | None
    pushed_at: datetime | None
    last_synced_at: datetime | None


class LanguageOut(BaseModel):
    language: str
    bytes: int
    share: float


class LanguagesOut(BaseModel):
    items: list[LanguageOut]
    total_bytes: int
    unavailable: str | None


class OverviewOut(BaseModel):
    summary: SummaryOut
    languages: LanguagesOut


class AllTimeItemOut(BaseModel):
    position: int
    login: str | None
    name: str | None
    avatar_url: str | None
    anonymous: bool
    is_bot: bool
    contributions: int


class AllTimeOut(BaseModel):
    items: list[AllTimeItemOut]
    total: int
    anonymous_count: int
    unavailable: str | None


class ActivityOut(BaseModel):
    commits: int
    prs_opened: int
    prs_merged: int
    reviews: int

    @classmethod
    def of(cls, a: Activity) -> ActivityOut:
        return cls(
            commits=a.commits, prs_opened=a.prs_opened, prs_merged=a.prs_merged, reviews=a.reviews
        )


class PersonOut(ActivityOut):
    id: str
    login: str
    avatar_url: str | None
    email_only: bool


class WindowOut(BaseModel):
    people: list[PersonOut]
    bot_activity: ActivityOut


class ContributorsOut(BaseModel):
    since: datetime
    until: datetime
    all_time: AllTimeOut
    window: WindowOut


@router.get("/{repository_id}/overview", response_model=OverviewOut)
async def get_overview(
    repository_id: int,
    user_session: RequiredSession,
    db: Annotated[AsyncSession, Depends(get_session)],
    http: Annotated[httpx.AsyncClient, Depends(get_http)],
) -> OverviewOut:
    repository, _ = await authorized_repository(repository_id, user_session, db, http)
    rows = (
        await db.scalars(
            select(RepositoryLanguage)
            .where(RepositoryLanguage.repository_id == repository.id)
            .order_by(RepositoryLanguage.bytes.desc(), RepositoryLanguage.language)
        )
    ).all()
    total = sum(r.bytes for r in rows)
    status_row = await db.get(RepositorySnapshotStatus, (repository.id, "languages"))
    unavailable = "not_synced" if status_row is None else status_row.unavailable_reason
    if unavailable == "none_detected":
        # An empty repository has no languages either; "none_detected" would claim it has code.
        contributors_row = await db.get(RepositorySnapshotStatus, (repository.id, "contributors"))
        if (
            contributors_row is not None
            and contributors_row.unavailable_reason == "empty_repository"
        ):
            unavailable = "empty_repository"
    return OverviewOut(
        summary=SummaryOut(
            owner=repository.owner,
            name=repository.name,
            description=repository.description,
            homepage=repository.homepage,
            stars=repository.stars,
            forks=repository.forks,
            watchers=repository.watchers,
            open_issues_and_prs=repository.open_issues_and_prs,
            license_spdx=repository.license_spdx,
            topics=list(repository.topics or []),
            archived=repository.archived,
            primary_language=repository.primary_language,
            github_created_at=repository.github_created_at,
            pushed_at=repository.pushed_at,
            last_synced_at=repository.last_synced_at,
        ),
        languages=LanguagesOut(
            items=[
                # Computed here so the bar and the legend cannot disagree.
                LanguageOut(
                    language=r.language,
                    bytes=r.bytes,
                    share=round(r.bytes / total, 4) if total else 0.0,
                )
                for r in rows
            ],
            total_bytes=total,
            unavailable=unavailable,
        ),
    )


@router.get("/{repository_id}/contributors", response_model=ContributorsOut)
async def get_contributors(
    repository_id: int,
    user_session: RequiredSession,
    db: Annotated[AsyncSession, Depends(get_session)],
    http: Annotated[httpx.AsyncClient, Depends(get_http)],
    since: datetime | None = None,
    until: datetime | None = None,
) -> ContributorsOut:
    try:
        window = Window.build(since, until)
    except WindowError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc

    repository, _ = await authorized_repository(repository_id, user_session, db, http)
    report = await contributors_report(db, repository.id, window, bot_logins())
    return ContributorsOut(
        since=window.since,
        until=window.until,
        all_time=AllTimeOut(
            items=[AllTimeItemOut(**vars(i)) for i in report.all_time.items],
            total=report.all_time.total,
            anonymous_count=report.all_time.anonymous_count,
            unavailable=report.all_time.unavailable,
        ),
        window=WindowOut(
            people=[
                PersonOut(
                    id=p.identity,
                    login=p.login,
                    avatar_url=p.avatar_url,
                    email_only=p.email_only,
                    **ActivityOut.of(p.activity).model_dump(),
                )
                for p in report.people
            ],
            bot_activity=ActivityOut.of(report.bot_activity),
        ),
    )

"""Classes: an instructor's named lists of student project repositories.

An instructor pastes a list -- repository URLs or `owner/name`, one per line,
each optionally with a team name -- and gets every project side by side: the
hub's figures for each repository and, under each, what every contributor did
in the window. Nothing here is a grade. The counts are the same observed
activity the repository page shows, with the same limits.

A class belongs to the person who made it. Its repositories are ordinary
repository rows, added through the same lookup as adding one by hand, so a
private or missing repository is refused for the same reason in both places.
"""

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated

import httpx
import structlog
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import RequiredSession
from app.config import get_settings
from app.db import get_session
from app.github.deps import get_http
from app.metrics.bots import bot_logins
from app.metrics.window import Window, WindowError
from app.models import Course, CourseRepository, Repository
from app.routers.hub import HubRepositoryOut, hub_row
from app.routers.repositories import (
    _token_or_401,
    add_public_repository,
    sync_in_order,
    visible_repositories,
)

log = structlog.get_logger(__name__)

router = APIRouter(prefix="/api/courses", tags=["courses"])

MAX_IMPORT_LINES = 200

_OWNER = r"[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}"
_NAME = r"[A-Za-z0-9_.-]{1,100}"
_URL = re.compile(
    rf"(?:https?://)?(?:www\.)?github\.com/(?P<owner>{_OWNER})(?:/(?P<name>{_NAME}))?(?=[/?#\s,;|]|$)\S*",
    re.IGNORECASE,
)
_PAGES = re.compile(rf"(?:https?://)?(?P<owner>{_OWNER})\.github\.io\S*", re.IGNORECASE)
_BARE = re.compile(rf"(?<![\w./-])(?P<owner>{_OWNER})/(?P<name>{_NAME})(?![\w/-])")
_SEPARATORS = " \t,;|:-\u2013\u2014"


@dataclass(frozen=True)
class ParsedLine:
    line: int
    text: str
    owner: str | None
    name: str | None
    label: str | None
    problem: str | None


def _label(text: str, span: tuple[int, int]) -> str | None:
    rest = (text[: span[0]] + " " + text[span[1] :]).strip(_SEPARATORS)
    rest = re.sub(r"\s+", " ", rest).strip(_SEPARATORS)
    return rest[:200] or None


def parse_import(text: str) -> list[ParsedLine]:
    """One entry per non-blank line; a line we cannot use says why."""
    parsed: list[ParsedLine] = []
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if match := _URL.search(line):
            name = match["name"]
            if name and name.lower().endswith(".git"):
                name = name[:-4]
            if not name:
                parsed.append(
                    ParsedLine(
                        number,
                        line,
                        match["owner"],
                        None,
                        _label(line, match.span()),
                        "This is an account or organisation, not a repository. "
                        "Add the project's repository URL.",
                    )
                )
                continue
            parsed.append(
                ParsedLine(number, line, match["owner"], name, _label(line, match.span()), None)
            )
        elif match := _PAGES.search(line):
            owner = match["owner"]
            parsed.append(
                ParsedLine(
                    number,
                    line,
                    owner,
                    None,
                    _label(line, match.span()),
                    f"This is a GitHub Pages website. Add the code repository instead "
                    f"(the website itself is {owner}/{owner}.github.io).",
                )
            )
        elif match := _BARE.search(line):
            name = match["name"]
            if name in {".", ".."}:
                parsed.append(ParsedLine(number, line, None, None, None, "Not a repository."))
                continue
            parsed.append(
                ParsedLine(number, line, match["owner"], name, _label(line, match.span()), None)
            )
        else:
            parsed.append(
                ParsedLine(
                    number,
                    line,
                    None,
                    None,
                    None,
                    "No GitHub repository found on this line.",
                )
            )
    return parsed


class CourseIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class CourseOut(BaseModel):
    id: int
    name: str
    repositories: int
    created_at: datetime


class ImportIn(BaseModel):
    text: str = Field(max_length=100_000)


class ImportLineOut(BaseModel):
    line: int
    input: str
    status: str  # added | already_in_class | invalid | not_found | private | error
    message: str | None = None
    owner: str | None = None
    name: str | None = None
    label: str | None = None
    repository_id: int | None = None


class ImportOut(BaseModel):
    added: int
    results: list[ImportLineOut]


class PersonOut(BaseModel):
    identity: str
    login: str
    avatar_url: str | None
    email_only: bool
    commits: int
    prs_opened: int
    prs_merged: int
    reviews: int


class CourseRepositoryOut(HubRepositoryOut):
    label: str | None
    prs_opened: int
    reviews: int
    contributors: list[PersonOut]


class CourseHubOut(BaseModel):
    course: CourseOut
    since: datetime
    until: datetime
    repositories: list[CourseRepositoryOut]
    hidden: int  # in the class, but no longer visible to this user on GitHub


async def _own_course(db: AsyncSession, user_session: RequiredSession, course_id: int) -> Course:
    course = await db.get(Course, course_id)
    if course is None or course.user_id != user_session.user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Class not found.")
    return course


async def _course_out(db: AsyncSession, course: Course) -> CourseOut:
    count = await db.scalar(select(func.count()).where(CourseRepository.course_id == course.id))
    return CourseOut(
        id=course.id, name=course.name, repositories=count or 0, created_at=course.created_at
    )


@router.get("", response_model=list[CourseOut])
async def list_courses(
    user_session: RequiredSession, db: Annotated[AsyncSession, Depends(get_session)]
) -> list[CourseOut]:
    courses = await db.scalars(
        select(Course).where(Course.user_id == user_session.user.id).order_by(Course.created_at)
    )
    return [await _course_out(db, c) for c in courses]


@router.post("", response_model=CourseOut, status_code=status.HTTP_201_CREATED)
async def create_course(
    body: CourseIn,
    user_session: RequiredSession,
    db: Annotated[AsyncSession, Depends(get_session)],
) -> CourseOut:
    course = Course(user_id=user_session.user.id, name=body.name.strip() or body.name)
    db.add(course)
    await db.commit()
    await db.refresh(course)
    return await _course_out(db, course)


@router.patch("/{course_id}", response_model=CourseOut)
async def rename_course(
    course_id: int,
    body: CourseIn,
    user_session: RequiredSession,
    db: Annotated[AsyncSession, Depends(get_session)],
) -> CourseOut:
    course = await _own_course(db, user_session, course_id)
    course.name = body.name.strip() or body.name
    await db.commit()
    return await _course_out(db, course)


@router.delete("/{course_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_course(
    course_id: int,
    user_session: RequiredSession,
    db: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    course = await _own_course(db, user_session, course_id)
    await db.delete(course)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/{course_id}/repositories/{repository_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_from_course(
    course_id: int,
    repository_id: int,
    user_session: RequiredSession,
    db: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    await _own_course(db, user_session, course_id)
    await db.execute(
        delete(CourseRepository).where(
            CourseRepository.course_id == course_id,
            CourseRepository.repository_id == repository_id,
        )
    )
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _status_for(exc: HTTPException) -> str:
    return {404: "not_found", 400: "private"}.get(exc.status_code, "error")


@router.post("/{course_id}/import", response_model=ImportOut)
async def import_repositories(
    course_id: int,
    body: ImportIn,
    user_session: RequiredSession,
    db: Annotated[AsyncSession, Depends(get_session)],
    http: Annotated[httpx.AsyncClient, Depends(get_http)],
    background: BackgroundTasks,
) -> ImportOut:
    """Add every repository in a pasted list, reporting each line on its own.

    One bad line never stops the rest. A signed-out token does, because every
    later line would fail the same way.
    """
    await _own_course(db, user_session, course_id)
    parsed = parse_import(body.text)
    if len(parsed) > MAX_IMPORT_LINES:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"At most {MAX_IMPORT_LINES} repositories per import; this list has {len(parsed)}.",
        )
    token = await _token_or_401(db, user_session)

    results: list[ImportLineOut] = []
    to_sync: list[int] = []
    seen: set[str] = set()
    for entry in parsed:
        out = ImportLineOut(
            line=entry.line,
            input=entry.text,
            status="invalid",
            owner=entry.owner,
            name=entry.name,
            label=entry.label,
        )
        if entry.problem or entry.owner is None or entry.name is None:
            out.message = entry.problem
            results.append(out)
            continue
        key = f"{entry.owner}/{entry.name}".lower()
        if key in seen:
            out.status = "already_in_class"
            out.message = "Listed more than once."
            results.append(out)
            continue
        seen.add(key)

        try:
            repository = await add_public_repository(
                db, http, user_session, token, entry.owner, entry.name
            )
        except HTTPException as exc:
            if exc.status_code == status.HTTP_401_UNAUTHORIZED:
                raise
            out.status = _status_for(exc)
            out.message = str(exc.detail)
            results.append(out)
            continue

        out.owner, out.name, out.repository_id = repository.owner, repository.name, repository.id
        link = await db.get(CourseRepository, (course_id, repository.id))
        if link is None:
            db.add(
                CourseRepository(
                    course_id=course_id, repository_id=repository.id, label=entry.label
                )
            )
            out.status = "added"
        else:
            if entry.label:
                link.label = entry.label
            out.status = "already_in_class"
        await db.commit()
        if repository.last_synced_at is None:
            to_sync.append(repository.id)
        results.append(out)

    added = sum(1 for r in results if r.status == "added")
    log.info("course_import", course_id=course_id, lines=len(parsed), added=added)
    if to_sync and get_settings().sync_enabled:
        background.add_task(sync_in_order, to_sync, http=http)
    return ImportOut(added=added, results=results)


@router.get("/{course_id}/hub", response_model=CourseHubOut)
async def course_hub(
    course_id: int,
    user_session: RequiredSession,
    db: Annotated[AsyncSession, Depends(get_session)],
    http: Annotated[httpx.AsyncClient, Depends(get_http)],
    since: datetime | None = None,
    until: datetime | None = None,
) -> CourseHubOut:
    course = await _own_course(db, user_session, course_id)
    try:
        window = Window.build(since, until)
    except WindowError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc

    links = {
        link.repository_id: link
        for link in await db.scalars(
            select(CourseRepository).where(CourseRepository.course_id == course_id)
        )
    }
    # Visibility goes through the same revalidating boundary as the hub, so a
    # repository that went private stops being served here too.
    visible: list[Repository] = [
        r for r in await visible_repositories(db, user_session, http) if r.id in links
    ]

    logins = bot_logins()
    rows: list[CourseRepositoryOut] = []
    for repo in visible:
        row, report = await hub_row(db, repo, window, logins)
        people = [
            PersonOut(
                identity=p.identity,
                login=p.login,
                avatar_url=p.avatar_url,
                email_only=p.email_only,
                commits=p.activity.commits,
                prs_opened=p.activity.prs_opened,
                prs_merged=p.activity.prs_merged,
                reviews=p.activity.reviews,
            )
            for p in report.people
        ]
        rows.append(
            CourseRepositoryOut(
                **row.model_dump(),
                label=links[repo.id].label,
                prs_opened=sum(p.prs_opened for p in people),
                reviews=sum(p.reviews for p in people),
                contributors=people,
            )
        )
    rows.sort(
        key=lambda r: (
            (r.label or "").lower() == "",
            (r.label or "").lower(),
            r.owner.lower(),
            r.name.lower(),
        )
    )
    return CourseHubOut(
        course=await _course_out(db, course),
        since=window.since,
        until=window.until,
        repositories=rows,
        hidden=len(links) - len(visible),
    )

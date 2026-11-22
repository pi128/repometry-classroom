"""When the team commits, and how issues move from opened to closed.

Two views the seven metrics do not give. The metrics summarize each piece of
work into one number; these keep the shape over time.

**Commit patterns** count human, non-merge commits in the window, the same
commits commit frequency reads, by UTC weekday and hour and by ISO week. The
API stays in UTC like every other week here; the page shifts the grid into the
viewer's own time zone.

**Issue lifecycle** follows human-authored issues: how many were opened and
closed each week, how many were still open at the end of each week, and how
the window's closings split by reason. "Still open" is as of the last sync,
which is all this database can know.
"""

from collections import Counter
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import String, and_, cast, extract, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.metrics.bots import BOT_EMAIL_LIKE, human_author, is_human
from app.metrics.window import Window, week_start, weeks_in
from app.models import Commit, GithubActor, Issue

#: Reasons GitHub reports for a closed issue. Anything else is grouped as "other".
CLOSE_REASONS = ("completed", "not_planned", "duplicate")


@dataclass(frozen=True)
class CommitWeek:
    week: date
    commits: int
    authors: int


@dataclass(frozen=True)
class CommitPatterns:
    total: int
    authors: int
    #: grid[weekday][hour], weekday 0 = Monday, in UTC.
    grid: list[list[int]]
    weekly: list[CommitWeek]


@dataclass(frozen=True)
class IssueWeek:
    week: date
    opened: int
    closed: int
    #: Issues open at the end of this week (or at the window's end, for the last week).
    open_at_end: int


@dataclass(frozen=True)
class IssueLifecycle:
    opened: int
    closed: int
    open_now: int
    closed_by_reason: dict[str, int]
    weekly: list[IssueWeek]


async def commit_patterns(
    session: AsyncSession, repo_id: int, window: Window, logins: frozenset[str]
) -> CommitPatterns:
    author = aliased(GithubActor)
    email = func.nullif(func.lower(Commit.author_email), "")
    identity = func.coalesce(cast(Commit.author_id, String), email)
    utc = func.timezone("UTC", Commit.authored_at)
    rows = await session.execute(
        select(
            extract("isodow", utc),
            extract("hour", utc),
            func.date_trunc("week", utc),
            identity,
        )
        .select_from(Commit)
        .outerjoin(author, author.id == Commit.author_id)
        .where(
            Commit.repository_id == repo_id,
            Commit.is_merge.is_(False),
            Commit.authored_at >= window.since,
            Commit.authored_at < window.until,
            or_(Commit.author_id.is_(None), is_human(author, logins)),
            ~and_(email.is_not(None), email.like(BOT_EMAIL_LIKE)),
        )
    )

    grid = [[0] * 24 for _ in range(7)]
    per_week: Counter[date] = Counter()
    authors_by_week: dict[date, set[str]] = {}
    everyone: set[str] = set()
    total = 0
    for isodow, hour, monday, who in rows.all():
        grid[int(isodow) - 1][int(hour)] += 1
        week = monday.date()
        per_week[week] += 1
        if who is not None:
            authors_by_week.setdefault(week, set()).add(who)
            everyone.add(who)
        total += 1

    weekly = [
        CommitWeek(week=w, commits=per_week[w], authors=len(authors_by_week.get(w, ())))
        for w in weeks_in(window)
    ]
    return CommitPatterns(total=total, authors=len(everyone), grid=grid, weekly=weekly)


async def issue_lifecycle(
    session: AsyncSession, repo_id: int, window: Window, logins: frozenset[str]
) -> IssueLifecycle:
    author = aliased(GithubActor)
    human = human_author(author, Issue.author_id, logins)
    rows = (
        await session.execute(
            select(Issue.created_at, Issue.closed_at, Issue.closed_reason)
            .outerjoin(author, author.id == Issue.author_id)
            .where(
                Issue.repository_id == repo_id,
                human,
                Issue.created_at < window.until,
                or_(Issue.closed_at.is_(None), Issue.closed_at >= window.since),
            )
        )
    ).all()
    open_now = int(
        await session.scalar(
            select(func.count())
            .select_from(Issue)
            .outerjoin(author, author.id == Issue.author_id)
            .where(Issue.repository_id == repo_id, Issue.closed_at.is_(None), human)
        )
        or 0
    )

    def inside(moment: datetime | None) -> bool:
        return moment is not None and window.since <= moment < window.until

    opened: Counter[date] = Counter()
    closed: Counter[date] = Counter()
    reasons: Counter[str] = Counter()
    for created, closed_at, reason in rows:
        if inside(created):
            opened[week_start(created)] += 1
        if inside(closed_at):
            closed[week_start(closed_at)] += 1
            # GitHub returned no reason for completed issues before it had reasons.
            key = reason or "completed"
            reasons[key if key in CLOSE_REASONS else "other"] += 1

    weekly = []
    for monday in weeks_in(window):
        end = min(
            datetime.combine(monday, datetime.min.time(), tzinfo=UTC) + timedelta(days=7),
            window.until,
        )
        still_open = sum(
            1
            for created, closed_at, _ in rows
            if created < end and (closed_at is None or closed_at >= end)
        )
        weekly.append(
            IssueWeek(
                week=monday, opened=opened[monday], closed=closed[monday], open_at_end=still_open
            )
        )

    return IssueLifecycle(
        opened=sum(opened.values()),
        closed=sum(closed.values()),
        open_now=open_now,
        closed_by_reason={r: reasons[r] for r in (*CLOSE_REASONS, "other") if reasons[r]},
        weekly=weekly,
    )

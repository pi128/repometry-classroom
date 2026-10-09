"""Commit frequency and issue lead time.

Commit identity is the linked account when there is one, else the lower-cased
email -- a large share of commits link to no account, and dropping them would
quietly shrink the team. Merge commits are excluded: they record how a branch
was integrated, not work done. Weeks are computed by Postgres in UTC.

Issue lead time counts only issues closed as completed (or with no reason,
which older GitHub data returns for completed). Every other reason is
excluded and counted under its own name, so "closed as duplicate" is visible
rather than silently averaged in.
"""

from datetime import UTC

from sqlalchemy import String, and_, cast, extract, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.metrics.bots import BOT_EMAIL_LIKE, human_author, is_human
from app.metrics.samples import MetricSamples, Sample
from app.metrics.window import Window, whole_weeks
from app.models import Commit, GithubActor, Issue


async def commit_frequency(
    session: AsyncSession, repo_id: int, window: Window, logins: frozenset[str]
) -> MetricSamples:
    # Only ISO weeks wholly inside the window: an edge week the window cuts
    # through would undercount, yet still enter the distribution.
    span = whole_weeks(window)
    if span is None:
        return MetricSamples([], {"unattributed": 0, "bot_commits": 0})
    start, end = span
    author = aliased(GithubActor)
    email = func.nullif(func.lower(Commit.author_email), "")
    identity = func.coalesce(cast(Commit.author_id, String), email)
    label = func.coalesce(author.login, email)
    week = func.date_trunc("week", func.timezone("UTC", Commit.authored_at))
    scope = and_(
        Commit.repository_id == repo_id,
        Commit.is_merge.is_(False),
        Commit.authored_at >= start,
        Commit.authored_at < end,
    )
    bot_email = and_(email.is_not(None), email.like(BOT_EMAIL_LIKE))
    rows = await session.execute(
        select(label, week, func.count())
        .select_from(Commit)
        .outerjoin(author, author.id == Commit.author_id)
        .where(
            scope,
            identity.is_not(None),
            or_(Commit.author_id.is_(None), is_human(author, logins)),
            ~bot_email,
        )
        .group_by(identity, label, week)
        .order_by(week, label)
    )
    samples = [
        Sample(
            key=f"{who} {monday.date().isoformat()}",
            at=monday.replace(tzinfo=UTC),
            value=float(count),
        )
        for who, monday, count in rows.all()
    ]
    unattributed = await session.scalar(
        select(func.count())
        .select_from(Commit)
        .where(scope, Commit.author_id.is_(None), email.is_(None))
    )
    bots = await session.scalar(
        select(func.count())
        .select_from(Commit)
        .outerjoin(author, author.id == Commit.author_id)
        .where(
            scope,
            or_(and_(Commit.author_id.is_not(None), ~is_human(author, logins)), bot_email),
        )
    )
    return MetricSamples(
        samples, {"unattributed": int(unattributed or 0), "bot_commits": int(bots or 0)}
    )


async def issue_lead_time(
    session: AsyncSession, repo_id: int, window: Window, logins: frozenset[str]
) -> MetricSamples:
    author = aliased(GithubActor)
    closed_in = and_(
        Issue.repository_id == repo_id,
        Issue.closed_at.is_not(None),
        Issue.closed_at >= window.since,
        Issue.closed_at < window.until,
    )
    completed = or_(Issue.closed_reason.is_(None), Issue.closed_reason == "completed")
    human = human_author(author, Issue.author_id, logins)

    rows = await session.execute(
        select(Issue.number, Issue.closed_at, extract("epoch", Issue.closed_at - Issue.created_at))
        .outerjoin(author, author.id == Issue.author_id)
        .where(closed_in, completed, human)
        .order_by(Issue.number)
    )
    samples = [Sample(f"#{n}", at, float(s)) for n, at, s in rows.all()]

    counts: dict[str, int] = {}
    counts["open"] = int(
        await session.scalar(
            select(func.count())
            .select_from(Issue)
            .outerjoin(author, author.id == Issue.author_id)
            .where(Issue.repository_id == repo_id, Issue.closed_at.is_(None), human)
        )
        or 0
    )
    counts["bot_authored"] = int(
        await session.scalar(
            select(func.count())
            .select_from(Issue)
            .join(author, author.id == Issue.author_id)
            .where(closed_in, ~is_human(author, logins))
        )
        or 0
    )
    excluded = await session.execute(
        select(Issue.closed_reason, func.count())
        .outerjoin(author, author.id == Issue.author_id)
        .where(closed_in, ~completed, human)
        .group_by(Issue.closed_reason)
        .order_by(Issue.closed_reason)
    )
    for reason, count in excluded.all():
        counts[f"closed_{reason}"] = int(count)
    return MetricSamples(samples, counts)

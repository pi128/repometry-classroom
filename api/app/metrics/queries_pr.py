"""Metrics measured on merged pull requests, plus time to first review.

Shared rules: a pull request authored by a bot is not delivery work by the
team, so it leaves every PR metric and is counted as `bot_authored`. A deleted
author (null) is kept. A *qualifying review* is submitted, by a known human who
is not the PR's author, in any state -- a COMMENTED review is still a response.
"""

from typing import Any

from sqlalchemy import ColumnElement, Select, Subquery, and_, extract, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.metrics.bots import human_author, is_human
from app.metrics.samples import MetricSamples, Sample
from app.metrics.window import Window
from app.models import GithubActor, PullRequest, Review


def _in(column: Any, window: Window) -> ColumnElement[bool]:
    return and_(column >= window.since, column < window.until)


def _merged_in(repo_id: int, window: Window) -> ColumnElement[bool]:
    return and_(
        PullRequest.repository_id == repo_id,
        PullRequest.merged_at.is_not(None),
        _in(PullRequest.merged_at, window),
    )


def _start() -> ColumnElement[Any]:
    """When the clock starts: ready for review if it was ever a draft, else opened."""
    return func.coalesce(PullRequest.ready_for_review_at, PullRequest.created_at)


async def _bot_authored(
    session: AsyncSession, where: ColumnElement[bool], logins: frozenset[str]
) -> int:
    author = aliased(GithubActor)
    total = await session.scalar(
        select(func.count())
        .select_from(PullRequest)
        .join(author, author.id == PullRequest.author_id)
        .where(where, ~is_human(author, logins))
    )
    return int(total or 0)


def _human_prs(where: ColumnElement[bool], logins: frozenset[str], *columns: Any) -> Select[Any]:
    author = aliased(GithubActor)
    return (
        select(*columns)
        .select_from(PullRequest)
        .outerjoin(author, author.id == PullRequest.author_id)
        .where(where, human_author(author, PullRequest.author_id, logins))
    )


def qualifying_reviews(repo_id: int, logins: frozenset[str]) -> Subquery:
    reviewer = aliased(GithubActor)
    return (
        select(Review.pull_request_id, Review.reviewer_id, Review.submitted_at)
        .join(PullRequest, PullRequest.id == Review.pull_request_id)
        .join(reviewer, reviewer.id == Review.reviewer_id)  # inner: drops deleted reviewers
        .where(
            PullRequest.repository_id == repo_id,
            Review.submitted_at.is_not(None),
            Review.reviewer_id.is_distinct_from(PullRequest.author_id),
            is_human(reviewer, logins),
        )
        .subquery("qualifying_reviews")
    )


async def cycle_time(
    session: AsyncSession, repo_id: int, window: Window, logins: frozenset[str]
) -> MetricSamples:
    merged = _merged_in(repo_id, window)
    seconds = func.greatest(extract("epoch", PullRequest.merged_at - _start()), 0)
    rows = await session.execute(
        _human_prs(merged, logins, PullRequest.number, PullRequest.merged_at, seconds).order_by(
            PullRequest.number
        )
    )
    samples = [Sample(f"#{n}", at, float(s)) for n, at, s in rows.all()]

    closed_unmerged = await session.scalar(
        _human_prs(
            and_(
                PullRequest.repository_id == repo_id,
                PullRequest.merged_at.is_(None),
                PullRequest.closed_at.is_not(None),
                _in(PullRequest.closed_at, window),
            ),
            logins,
            func.count(),
        )
    )
    return MetricSamples(
        samples,
        {
            "closed_unmerged": int(closed_unmerged or 0),
            "bot_authored": await _bot_authored(session, merged, logins),
        },
    )


async def pr_size(
    session: AsyncSession, repo_id: int, window: Window, logins: frozenset[str]
) -> MetricSamples:
    merged = _merged_in(repo_id, window)
    known = and_(PullRequest.additions.is_not(None), PullRequest.deletions.is_not(None))
    rows = await session.execute(
        _human_prs(
            and_(merged, known),
            logins,
            PullRequest.number,
            PullRequest.merged_at,
            PullRequest.additions + PullRequest.deletions,
        ).order_by(PullRequest.number)
    )
    samples = [Sample(f"#{n}", at, float(lines)) for n, at, lines in rows.all()]
    unknown = await session.scalar(_human_prs(and_(merged, ~known), logins, func.count()))
    return MetricSamples(
        samples,
        {
            "size_unknown": int(unknown or 0),
            "bot_authored": await _bot_authored(session, merged, logins),
        },
    )


async def review_participation(
    session: AsyncSession, repo_id: int, window: Window, logins: frozenset[str]
) -> MetricSamples:
    merged = _merged_in(repo_id, window)
    reviews = qualifying_reviews(repo_id, logins)
    people = func.count(func.distinct(reviews.c.reviewer_id))
    rows = await session.execute(
        _human_prs(merged, logins, PullRequest.number, PullRequest.merged_at, people)
        .outerjoin(reviews, reviews.c.pull_request_id == PullRequest.id)
        .group_by(PullRequest.id)
        .order_by(PullRequest.number)
    )
    samples = [Sample(f"#{n}", at, float(count)) for n, at, count in rows.all()]
    return MetricSamples(samples, {"bot_authored": await _bot_authored(session, merged, logins)})

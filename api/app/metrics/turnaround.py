"""Review turnaround: from being asked to answering, per reviewer.

Which review answers which request:

- A request's answer is the reviewer's first review on that pull request at or
  after `requested_at`, and before that reviewer's *next* request on the same
  pull request if there is one. A re-request starts a new clock; an earlier
  request left unanswered when the next arrives is superseded, not outstanding.
- A request removed at or before its answer (or with no answer) is excluded:
  the author withdrew the question.
- Outstanding = no answer, not removed, not superseded, pull request still open.
- Team requests (`reviewer_id` null) are excluded -- we cannot know who on the
  team answered -- and counted as `team_requests`.
- Bot reviewers are excluded entirely.

The pairing is pure Python so the rules can be tested without a database.
"""

from bisect import bisect_left
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.metrics.bots import human_author, is_human
from app.metrics.samples import MetricSamples, Sample
from app.metrics.window import Window
from app.models import GithubActor, PullRequest, Review, ReviewRequest


@dataclass(frozen=True)
class RequestRow:
    pull_request_id: int
    number: int
    reviewer_id: int
    login: str
    requested_at: datetime
    removed_at: datetime | None
    pr_open: bool


@dataclass(frozen=True)
class Answered:
    request: RequestRow
    answered_at: datetime


def pair_requests(
    requests: list[RequestRow], reviews: dict[tuple[int, int], list[datetime]]
) -> tuple[list[Answered], int]:
    by_pair: dict[tuple[int, int], list[RequestRow]] = defaultdict(list)
    for request in requests:
        by_pair[(request.pull_request_id, request.reviewer_id)].append(request)

    answered: list[Answered] = []
    outstanding = 0
    for pair, asked in by_pair.items():
        asked.sort(key=lambda r: r.requested_at)
        times = sorted(reviews.get(pair, []))
        for index, request in enumerate(asked):
            next_at = asked[index + 1].requested_at if index + 1 < len(asked) else None
            position = bisect_left(times, request.requested_at)
            answer = times[position] if position < len(times) else None
            if answer is not None and next_at is not None and answer >= next_at:
                answer = None  # that review belongs to the next request
            if answer is None:
                if request.removed_at is None and next_at is None and request.pr_open:
                    outstanding += 1
                continue
            if request.removed_at is not None and request.removed_at <= answer:
                continue
            answered.append(Answered(request, answer))
    return answered, outstanding


async def review_turnaround(
    session: AsyncSession, repo_id: int, window: Window, logins: frozenset[str]
) -> MetricSamples:
    reviewer = aliased(GithubActor)
    author = aliased(GithubActor)
    request_rows = await session.execute(
        select(
            ReviewRequest.pull_request_id,
            PullRequest.number,
            ReviewRequest.reviewer_id,
            reviewer.login,
            ReviewRequest.requested_at,
            ReviewRequest.removed_at,
            PullRequest.state,
        )
        .join(PullRequest, PullRequest.id == ReviewRequest.pull_request_id)
        .join(reviewer, reviewer.id == ReviewRequest.reviewer_id)
        .outerjoin(author, author.id == PullRequest.author_id)
        .where(
            PullRequest.repository_id == repo_id,
            is_human(reviewer, logins),
            human_author(author, PullRequest.author_id, logins),
        )
    )
    requests = [
        RequestRow(pr_id, number, reviewer_id, login, requested, removed, state == "OPEN")
        for pr_id, number, reviewer_id, login, requested, removed, state in request_rows.all()
    ]

    review_rows = await session.execute(
        select(Review.pull_request_id, Review.reviewer_id, Review.submitted_at)
        .join(PullRequest, PullRequest.id == Review.pull_request_id)
        .where(
            PullRequest.repository_id == repo_id,
            Review.submitted_at.is_not(None),
            Review.reviewer_id.is_not(None),
            Review.reviewer_id.is_distinct_from(PullRequest.author_id),
        )
    )
    reviews: dict[tuple[int, int], list[datetime]] = defaultdict(list)
    for pr_id, reviewer_id, submitted in review_rows.all():
        reviews[(pr_id, reviewer_id)].append(submitted)

    answered, outstanding = pair_requests(requests, reviews)
    samples = sorted(
        (
            Sample(
                key=f"#{a.request.number} @{a.request.login}",
                at=a.answered_at,
                value=(a.answered_at - a.request.requested_at).total_seconds(),
                group=a.request.login,
            )
            for a in answered
            if window.since <= a.answered_at < window.until
        ),
        key=lambda s: (s.at, s.key),
    )

    in_window = and_(
        ReviewRequest.requested_at >= window.since, ReviewRequest.requested_at < window.until
    )
    team = await session.scalar(
        select(func.count())
        .select_from(ReviewRequest)
        .join(PullRequest, PullRequest.id == ReviewRequest.pull_request_id)
        .outerjoin(author, author.id == PullRequest.author_id)
        .where(
            PullRequest.repository_id == repo_id,
            ReviewRequest.reviewer_id.is_(None),
            human_author(author, PullRequest.author_id, logins),
            in_window,
        )
    )
    bot_authored = await session.scalar(
        select(func.count())
        .select_from(ReviewRequest)
        .join(PullRequest, PullRequest.id == ReviewRequest.pull_request_id)
        .join(reviewer, reviewer.id == ReviewRequest.reviewer_id)
        .join(author, author.id == PullRequest.author_id)
        .where(
            PullRequest.repository_id == repo_id,
            is_human(reviewer, logins),
            ~is_human(author, logins),
            in_window,
        )
    )
    return MetricSamples(
        samples,
        {
            "outstanding": outstanding,
            "team_requests": int(team or 0),
            "bot_authored": int(bot_authored or 0),
        },
    )

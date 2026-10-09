"""Review turnaround: which review answers which request.

The pairing is pure Python and tested without a database, because its rules --
re-requests, withdrawals, superseded requests -- are the whole difficulty. One
database test checks the SQL feeding it.
"""

from datetime import datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.metrics.turnaround import RequestRow, pair_requests, review_turnaround
from app.metrics.window import Window
from tests.metrics_factory import T0, Builder

H = timedelta(hours=1)


def req(at: datetime, *, removed: datetime | None = None, open_: bool = True) -> RequestRow:
    return RequestRow(
        pull_request_id=10,
        number=7,
        reviewer_id=2,
        login="bob",
        requested_at=at,
        removed_at=removed,
        pr_open=open_,
    )


def answered_waits(requests: list[RequestRow], review_times: list[datetime]) -> list[float]:
    answered, _ = pair_requests(requests, {(10, 2): review_times})
    return [(a.answered_at - a.request.requested_at).total_seconds() for a in answered]


def test_a_review_answers_the_request_before_it() -> None:
    assert answered_waits([req(T0)], [T0 + 3 * H]) == [3 * 3600]


def test_a_review_before_the_request_does_not_answer_it() -> None:
    answered, outstanding = pair_requests([req(T0)], {(10, 2): [T0 - H]})
    assert answered == []
    assert outstanding == 1


def test_a_re_request_starts_a_new_clock() -> None:
    # Asked at 0 h, reviewed at 1 h, asked again at 5 h, reviewed at 6 h:
    # two answers of 1 h each -- not 1 h and 6 h.
    waits = answered_waits([req(T0), req(T0 + 5 * H)], [T0 + H, T0 + 6 * H])
    assert waits == [3600, 3600]


def test_an_unanswered_request_is_superseded_by_the_next_one() -> None:
    # Asked at 0 h and again at 5 h, reviewed at 6 h: the review answers the
    # second request only; the first is neither answered nor outstanding.
    answered, outstanding = pair_requests([req(T0), req(T0 + 5 * H)], {(10, 2): [T0 + 6 * H]})
    assert [(a.answered_at - a.request.requested_at).total_seconds() for a in answered] == [3600]
    assert outstanding == 0


def test_a_request_removed_before_any_review_is_excluded() -> None:
    answered, outstanding = pair_requests([req(T0, removed=T0 + H)], {(10, 2): [T0 + 2 * H]})
    assert answered == []
    assert outstanding == 0


def test_a_request_removed_after_its_answer_still_counts() -> None:
    assert answered_waits([req(T0, removed=T0 + 9 * H)], [T0 + 2 * H]) == [2 * 3600]


def test_outstanding_only_counts_open_pull_requests() -> None:
    _, still_open = pair_requests([req(T0, open_=True)], {})
    _, now_closed = pair_requests([req(T0, open_=False)], {})
    assert (still_open, now_closed) == (1, 0)


async def test_turnaround_from_the_database(db_session: AsyncSession) -> None:
    b = Builder(db_session)
    repo = await b.repo()
    alice, bob = await b.actor("alice"), await b.actor("bob")
    bot = await b.actor("copilot-pull-request-reviewer", bot=True)
    pr = await b.pr(repo, 7, author=alice, created=T0)
    await b.request(pr, bob, T0)
    await b.review(pr, bob, T0 + 2 * H)
    await b.request(pr, None, T0)  # a team request
    await b.request(pr, bot, T0)
    await b.review(pr, bot, T0 + H)

    window = Window.build(T0 - timedelta(days=1), T0 + timedelta(days=30))
    result = await review_turnaround(db_session, repo.id, window, frozenset())

    assert [(s.key, s.value, s.group) for s in result.samples] == [("#7 @bob", 7200.0, "bob")]
    assert result.counts == {"outstanding": 0, "team_requests": 1, "bot_authored": 0}


async def test_a_self_review_does_not_answer_a_request(db_session: AsyncSession) -> None:
    b = Builder(db_session)
    repo = await b.repo()
    alice = await b.actor("alice")
    pr = await b.pr(repo, 7, author=alice, created=T0)
    await b.request(pr, alice, T0)
    await b.review(pr, alice, T0 + H)

    window = Window.build(T0 - timedelta(days=1), T0 + timedelta(days=30))
    result = await review_turnaround(db_session, repo.id, window, frozenset())

    assert result.samples == []
    assert result.counts["outstanding"] == 1


async def test_bot_authored_pull_requests_are_counted_not_measured(
    db_session: AsyncSession,
) -> None:
    b = Builder(db_session)
    repo = await b.repo()
    dependabot = await b.actor("dependabot", bot=True)
    bob = await b.actor("bob")
    pr = await b.pr(repo, 8, author=dependabot, created=T0)
    await b.request(pr, bob, T0)
    await b.review(pr, bob, T0 + H)

    window = Window.build(T0 - timedelta(days=1), T0 + timedelta(days=30))
    result = await review_turnaround(db_session, repo.id, window, frozenset())

    assert result.samples == []
    assert result.counts["bot_authored"] == 1

"""Time to first review: who counts as a reviewer, and when the clock starts."""

from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.metrics.queries_pr import time_to_first_review
from app.metrics.window import Window
from tests.metrics_factory import T0, Builder

H = timedelta(hours=1)
WINDOW = Window.build(T0 - timedelta(days=1), T0 + timedelta(days=30))
LOGINS = frozenset({"pre-commit-ci"})


async def test_self_bot_and_listed_bot_reviews_do_not_count(db_session: AsyncSession) -> None:
    b = Builder(db_session)
    repo = await b.repo()
    alice, bob = await b.actor("alice"), await b.actor("bob")
    bot, listed = await b.actor("macroscopeapp", bot=True), await b.actor("pre-commit-ci")
    pr = await b.pr(repo, 1, author=alice, created=T0)
    await b.review(pr, alice, T0 + 1 * H)  # self-review
    await b.review(pr, bot, T0 + 2 * H)
    await b.review(pr, listed, T0 + 3 * H)
    await b.review(pr, bob, T0 + 4 * H, state="COMMENTED")  # the first real response

    result = await time_to_first_review(db_session, repo.id, WINDOW, LOGINS)
    assert {s.key: s.value for s in result.samples} == {"#1": 4 * 3600}


async def test_a_review_while_draft_clamps_to_zero(db_session: AsyncSession) -> None:
    b = Builder(db_session)
    repo = await b.repo()
    alice, bob = await b.actor("alice"), await b.actor("bob")
    pr = await b.pr(repo, 1, author=alice, created=T0, ready=T0 + 10 * H)
    await b.review(pr, bob, T0 + 2 * H)  # reviewed before it was marked ready

    result = await time_to_first_review(db_session, repo.id, WINDOW, LOGINS)
    assert [s.value for s in result.samples] == [0.0]


async def test_merged_without_review_is_counted_not_sampled(db_session: AsyncSession) -> None:
    b = Builder(db_session)
    repo = await b.repo()
    alice = await b.actor("alice")
    pr = await b.pr(repo, 1, author=alice, merged=T0 + H)
    await b.review(pr, alice, T0 + timedelta(minutes=30))  # only a self-review

    result = await time_to_first_review(db_session, repo.id, WINDOW, LOGINS)
    assert result.samples == []
    assert result.counts["merged_unreviewed"] == 1


async def test_open_prs_waiting_on_a_first_review_are_counted(db_session: AsyncSession) -> None:
    b = Builder(db_session)
    repo = await b.repo()
    alice, bob = await b.actor("alice"), await b.actor("bob")
    await b.pr(repo, 1, author=alice)  # waiting
    await b.pr(repo, 2, author=alice, draft=True)  # a draft is not waiting
    answered = await b.pr(repo, 3, author=alice)
    await b.review(answered, bob, T0 + H)

    result = await time_to_first_review(db_session, repo.id, WINDOW, LOGINS)
    assert result.counts["awaiting_first_review"] == 1


async def test_deleted_accounts_neither_crash_nor_count_as_self_review(
    db_session: AsyncSession,
) -> None:
    b = Builder(db_session)
    repo = await b.repo()
    bob = await b.actor("bob")
    orphan = await b.pr(repo, 1, author=None, created=T0)  # author deleted: PR is kept
    await b.review(orphan, None, T0 + H)  # reviewer deleted: review is excluded
    await b.review(orphan, bob, T0 + 3 * H)

    result = await time_to_first_review(db_session, repo.id, WINDOW, LOGINS)
    assert {s.key: s.value for s in result.samples} == {"#1": 3 * 3600}


async def test_the_window_applies_to_the_first_review_not_the_pr(
    db_session: AsyncSession,
) -> None:
    b = Builder(db_session)
    repo = await b.repo()
    alice, bob = await b.actor("alice"), await b.actor("bob")
    old = await b.pr(repo, 1, author=alice, created=WINDOW.since - 48 * H)
    await b.review(old, bob, WINDOW.since + H)  # answered inside the window: counted
    late = await b.pr(repo, 2, author=alice, created=T0)
    await b.review(late, bob, WINDOW.until + H)  # answered after it: not counted

    result = await time_to_first_review(db_session, repo.id, WINDOW, LOGINS)
    assert [s.key for s in result.samples] == ["#1"]

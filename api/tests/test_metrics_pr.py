"""Cycle time, size, and participation over hand-made pull requests.

Expected values are worked out in the test, and each test states which items
must be in the distribution -- a percentile can come out right by accident, a
list of PR numbers cannot.
"""

from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.metrics.queries_pr import cycle_time, pr_size, review_participation
from app.metrics.window import Window
from tests.metrics_factory import T0, Builder

H = timedelta(hours=1)
WINDOW = Window.build(T0 - timedelta(days=1), T0 + timedelta(days=30))
LOGINS = frozenset({"pre-commit-ci"})


async def test_cycle_time_starts_at_ready_for_review_when_there_is_one(
    db_session: AsyncSession,
) -> None:
    b = Builder(db_session)
    repo = await b.repo()
    alice = await b.actor("alice")
    await b.pr(repo, 1, author=alice, created=T0, merged=T0 + 5 * H)
    # Opened as a draft, ready 10 h later, merged 2 h after that: 2 h, not 12 h.
    await b.pr(repo, 2, author=alice, created=T0, ready=T0 + 10 * H, merged=T0 + 12 * H)

    result = await cycle_time(db_session, repo.id, WINDOW, LOGINS)
    assert {s.key: s.value for s in result.samples} == {"#1": 5 * 3600, "#2": 2 * 3600}


async def test_cycle_time_excludes_and_counts_closed_unmerged(db_session: AsyncSession) -> None:
    b = Builder(db_session)
    repo = await b.repo()
    alice = await b.actor("alice")
    await b.pr(repo, 1, author=alice, merged=T0 + H)
    await b.pr(repo, 2, author=alice, closed=T0 + H)
    await b.pr(repo, 3, author=alice)  # still open: neither counted nor sampled

    result = await cycle_time(db_session, repo.id, WINDOW, LOGINS)
    assert [s.key for s in result.samples] == ["#1"]
    assert result.counts["closed_unmerged"] == 1


async def test_bot_authored_prs_are_excluded_and_counted(db_session: AsyncSession) -> None:
    b = Builder(db_session)
    repo = await b.repo()
    bot = await b.actor("dependabot[bot]", bot=True)
    listed = await b.actor("pre-commit-ci")
    await b.pr(repo, 1, author=None, merged=T0 + H)  # deleted author: kept
    await b.pr(repo, 2, author=bot, merged=T0 + H)
    await b.pr(repo, 3, author=listed, merged=T0 + H)

    result = await cycle_time(db_session, repo.id, WINDOW, LOGINS)
    assert [s.key for s in result.samples] == ["#1"]
    assert result.counts["bot_authored"] == 2


async def test_window_is_inclusive_at_since_and_exclusive_at_until(
    db_session: AsyncSession,
) -> None:
    b = Builder(db_session)
    repo = await b.repo()
    alice = await b.actor("alice")
    await b.pr(repo, 1, author=alice, created=WINDOW.since - H, merged=WINDOW.since)
    await b.pr(repo, 2, author=alice, created=WINDOW.since, merged=WINDOW.until)

    result = await cycle_time(db_session, repo.id, WINDOW, LOGINS)
    assert [s.key for s in result.samples] == ["#1"]


async def test_other_repositories_are_not_counted(db_session: AsyncSession) -> None:
    b = Builder(db_session)
    mine, theirs = await b.repo("mine"), await b.repo("theirs")
    alice = await b.actor("alice")
    await b.pr(mine, 1, author=alice, merged=T0 + H)
    await b.pr(theirs, 1, author=alice, merged=T0 + H)

    result = await cycle_time(db_session, mine.id, WINDOW, LOGINS)
    assert len(result.samples) == 1


async def test_pr_size_is_lines_changed_and_unknown_sizes_are_counted(
    db_session: AsyncSession,
) -> None:
    b = Builder(db_session)
    repo = await b.repo()
    alice = await b.actor("alice")
    await b.pr(repo, 1, author=alice, merged=T0 + H, additions=120, deletions=30)
    await b.pr(repo, 2, author=alice, merged=T0 + H, additions=None, deletions=None)

    result = await pr_size(db_session, repo.id, WINDOW, LOGINS)
    assert {s.key: s.value for s in result.samples} == {"#1": 150}
    assert result.counts["size_unknown"] == 1


async def test_participation_counts_distinct_people_and_keeps_zero(
    db_session: AsyncSession,
) -> None:
    b = Builder(db_session)
    repo = await b.repo()
    alice, bob, carol = await b.actor("alice"), await b.actor("bob"), await b.actor("carol")
    bot = await b.actor("macroscopeapp", bot=True)

    reviewed = await b.pr(repo, 1, author=alice, merged=T0 + 9 * H)
    await b.review(reviewed, bob, T0 + H)
    await b.review(reviewed, bob, T0 + 2 * H, state="COMMENTED")  # same person again
    await b.review(reviewed, carol, T0 + 3 * H)
    await b.review(reviewed, alice, T0 + 4 * H)  # the author: not participation
    await b.review(reviewed, bot, T0 + 5 * H)  # a bot: not participation
    await b.review(reviewed, None, T0 + 6 * H)  # deleted account: excluded

    await b.pr(repo, 2, author=alice, merged=T0 + 9 * H)  # nobody reviewed

    result = await review_participation(db_session, repo.id, WINDOW, LOGINS)
    assert {s.key: s.value for s in result.samples} == {"#1": 2, "#2": 0}


async def test_closed_unmerged_count_ignores_bot_authored_prs(db_session: AsyncSession) -> None:
    b = Builder(db_session)
    repo = await b.repo()
    alice = await b.actor("alice")
    bot = await b.actor("dependabot[bot]", bot=True)
    await b.pr(repo, 1, author=alice, closed=T0 + H)
    await b.pr(repo, 2, author=bot, closed=T0 + H)

    result = await cycle_time(db_session, repo.id, WINDOW, LOGINS)
    assert result.counts["closed_unmerged"] == 1

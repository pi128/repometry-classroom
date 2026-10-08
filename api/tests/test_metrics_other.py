"""Commit frequency and issue lead time over hand-made rows."""

from datetime import UTC, datetime, timedelta, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.metrics.queries_other import commit_frequency, issue_lead_time
from app.metrics.window import Window
from tests.metrics_factory import T0, Builder

H = timedelta(hours=1)
D = timedelta(days=1)
WINDOW = Window.build(T0 - D, T0 + 30 * D)
LOGINS = frozenset({"pre-commit-ci"})


async def test_commits_per_author_per_week_skipping_merges(db_session: AsyncSession) -> None:
    b = Builder(db_session)
    repo = await b.repo()
    alice = await b.actor("alice")
    for offset in (H, 2 * H, 3 * H):  # three in the week of Mon 2026-08-03
        await b.commit(repo, T0 + offset, author=alice)
    await b.commit(repo, T0 + 4 * H, author=alice, merge=True)  # a merge: not work done
    await b.commit(repo, T0 + 7 * D, author=alice)  # one the next week

    result = await commit_frequency(db_session, repo.id, WINDOW, LOGINS)
    assert {s.key: s.value for s in result.samples} == {
        "alice 2026-08-03": 3,
        "alice 2026-08-10": 1,
    }
    assert result.samples[0].at == datetime(2026, 8, 3, tzinfo=UTC)


async def test_unlinked_commits_are_grouped_by_lower_cased_email(
    db_session: AsyncSession,
) -> None:
    b = Builder(db_session)
    repo = await b.repo()
    await b.commit(repo, T0 + H, email="Dev@Example.com")
    await b.commit(repo, T0 + 2 * H, email="dev@example.com")
    await b.commit(repo, T0 + 3 * H)  # no account, no email: unattributed

    result = await commit_frequency(db_session, repo.id, WINDOW, LOGINS)
    assert {s.key: s.value for s in result.samples} == {"dev@example.com 2026-08-03": 2}
    assert result.counts["unattributed"] == 1


async def test_bot_commits_are_excluded_linked_or_not(db_session: AsyncSession) -> None:
    b = Builder(db_session)
    repo = await b.repo()
    typed = await b.actor("github-actions[bot]", bot=True)
    listed = await b.actor("pre-commit-ci")
    await b.commit(repo, T0 + H, author=typed)
    await b.commit(repo, T0 + H, author=listed)
    # Never linked to an account, so only the address gives it away.
    await b.commit(repo, T0 + H, email="49699333+dependabot[bot]@users.noreply.github.com")
    await b.commit(repo, T0 + H, email="person@example.com")

    result = await commit_frequency(db_session, repo.id, WINDOW, LOGINS)
    assert [s.key for s in result.samples] == ["person@example.com 2026-08-03"]
    assert result.counts["bot_commits"] == 3


async def test_a_sunday_evening_commit_east_of_utc_lands_in_the_utc_week(
    db_session: AsyncSession,
) -> None:
    b = Builder(db_session)
    repo = await b.repo()
    alice = await b.actor("alice")
    # Sunday 2026-08-09 23:30 at -05:00 is Monday 2026-08-10 04:30 UTC.
    await b.commit(
        repo, datetime(2026, 8, 9, 23, 30, tzinfo=timezone(timedelta(hours=-5))), author=alice
    )

    result = await commit_frequency(db_session, repo.id, WINDOW, LOGINS)
    assert [s.key for s in result.samples] == ["alice 2026-08-10"]


async def test_an_empty_email_with_no_account_is_unattributed(db_session: AsyncSession) -> None:
    b = Builder(db_session)
    repo = await b.repo()
    await b.commit(repo, T0 + H, email="")
    await b.commit(repo, T0 + 2 * H, email="")
    await b.commit(repo, T0 + 3 * H, email="dev@example.com")

    result = await commit_frequency(db_session, repo.id, WINDOW, LOGINS)
    assert [s.key for s in result.samples] == ["dev@example.com 2026-08-03"]
    assert result.counts["unattributed"] == 2


async def test_a_window_starting_mid_week_drops_that_partial_week(
    db_session: AsyncSession,
) -> None:
    b = Builder(db_session)
    repo = await b.repo()
    alice = await b.actor("alice")
    await b.commit(repo, T0 + 2 * D, author=alice)  # Wed 08-05, in the cut week
    await b.commit(repo, T0 + 8 * D, author=alice)  # Tue 08-11, a whole week
    await b.commit(repo, T0 + H, email="")  # Mon 08-03, the cut week: not counted either
    await b.commit(repo, T0 + 3 * D, email="x[bot]@users.noreply.github.com")
    window = Window.build(T0 + D, T0 + 21 * D)  # Tue 08-04 09:00 .. Mon 08-24 09:00

    result = await commit_frequency(db_session, repo.id, window, LOGINS)
    assert {s.key: s.value for s in result.samples} == {"alice 2026-08-10": 1}
    assert result.counts == {"unattributed": 0, "bot_commits": 0}


async def test_a_window_ending_mid_week_drops_the_trailing_partial_week(
    db_session: AsyncSession,
) -> None:
    b = Builder(db_session)
    repo = await b.repo()
    alice = await b.actor("alice")
    await b.commit(repo, T0 + 2 * D, author=alice)  # week of 08-03, whole
    await b.commit(repo, T0 + 9 * D, author=alice)  # week of 08-10, cut by until
    window = Window.build(T0 - D, T0 + 10 * D)  # .. Thu 08-13 09:00

    result = await commit_frequency(db_session, repo.id, window, LOGINS)
    assert {s.key: s.value for s in result.samples} == {"alice 2026-08-03": 1}


async def test_a_window_of_exactly_whole_weeks_keeps_everything(
    db_session: AsyncSession,
) -> None:
    b = Builder(db_session)
    repo = await b.repo()
    alice = await b.actor("alice")
    monday = datetime(2026, 8, 3, tzinfo=UTC)
    await b.commit(repo, monday, author=alice)  # the very first instant
    await b.commit(repo, monday + 14 * D - timedelta(seconds=1), author=alice)  # the very last
    await b.commit(repo, monday + 14 * D, author=alice)  # `until` itself: excluded
    window = Window.build(monday, monday + 14 * D)

    result = await commit_frequency(db_session, repo.id, window, LOGINS)
    assert {s.key: s.value for s in result.samples} == {
        "alice 2026-08-03": 1,
        "alice 2026-08-10": 1,
    }


async def test_a_window_with_no_whole_week_has_no_samples(db_session: AsyncSession) -> None:
    b = Builder(db_session)
    repo = await b.repo()
    alice = await b.actor("alice")
    await b.commit(repo, T0 + 2 * D, author=alice)
    window = Window.build(T0 + D, T0 + 6 * D)  # Tue .. Sun: inside one week

    result = await commit_frequency(db_session, repo.id, window, LOGINS)
    assert result.samples == []
    assert result.counts == {"unattributed": 0, "bot_commits": 0}


async def test_lead_time_counts_completed_issues_only(db_session: AsyncSession) -> None:
    b = Builder(db_session)
    repo = await b.repo()
    await b.issue(repo, 1, created=T0, closed=T0 + 2 * D, reason="completed")
    await b.issue(repo, 2, created=T0, closed=T0 + 1 * D, reason=None)  # older data: completed
    await b.issue(repo, 3, created=T0, closed=T0 + 1 * D, reason="not_planned")
    await b.issue(repo, 4, created=T0, closed=T0 + 1 * D, reason="duplicate")
    await b.issue(repo, 5, created=T0, closed=T0 + 1 * D, reason="duplicate")
    await b.issue(repo, 6, created=T0)  # open

    result = await issue_lead_time(db_session, repo.id, WINDOW, LOGINS)
    assert {s.key: s.value for s in result.samples} == {"#1": 2 * 86400, "#2": 86400}
    assert result.counts == {
        "open": 1,
        "bot_authored": 0,
        "closed_not_planned": 1,
        "closed_duplicate": 2,
    }


async def test_bot_authored_issues_are_excluded(db_session: AsyncSession) -> None:
    b = Builder(db_session)
    repo = await b.repo()
    bot = await b.actor("renovate[bot]", bot=True)
    await b.issue(repo, 1, author=bot, created=T0, closed=T0 + D, reason="completed")

    result = await issue_lead_time(db_session, repo.id, WINDOW, LOGINS)
    assert result.samples == []
    assert result.counts["bot_authored"] == 1

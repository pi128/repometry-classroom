"""Who contributed: GitHub's all-time ranking, and activity inside the window."""

from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.metrics.contributors import Activity, contributors_report
from app.metrics.window import Window
from tests.metrics_factory import T0, Builder

H = timedelta(hours=1)
WINDOW = Window(since=T0, until=T0 + timedelta(days=7))
LOGINS = frozenset({"pre-commit-ci"})


async def test_all_time_keeps_githubs_order_and_flags_bots(db_session: AsyncSession) -> None:
    b = Builder(db_session)
    repo = await b.repo()
    alice = await b.actor("alice")
    typed = await b.actor("dependabot[bot]", bot=True)
    listed = await b.actor("pre-commit-ci")
    await b.contributor(repo, 1, 90, actor=alice)
    await b.contributor(repo, 2, 6, name="Ann", email="ann@example.com")
    await b.contributor(repo, 3, 5, actor=typed)
    await b.contributor(repo, 4, 4, actor=listed)
    await b.contributor(repo, 5, 1, name="ci", email="1+ci[bot]@users.noreply.github.com")
    await b.snapshot_status(repo, "contributors")

    report = await contributors_report(db_session, repo.id, WINDOW, LOGINS)
    items = report.all_time.items
    assert [(i.position, i.login or i.name, i.is_bot, i.anonymous) for i in items] == [
        (1, "alice", False, False),
        (2, "Ann", False, True),
        (3, "dependabot[bot]", True, False),
        (4, "pre-commit-ci", True, False),
        (5, "ci", True, True),
    ]
    assert report.all_time.total == 5
    assert report.all_time.anonymous_count == 2
    assert report.all_time.unavailable is None


async def test_never_synced_and_too_large_say_so(db_session: AsyncSession) -> None:
    b = Builder(db_session)
    fresh = await b.repo("fresh")
    huge = await b.repo("huge")
    await b.snapshot_status(huge, "contributors", "too_large")

    assert (
        await contributors_report(db_session, fresh.id, WINDOW, LOGINS)
    ).all_time.unavailable == "not_synced"
    assert (
        await contributors_report(db_session, huge.id, WINDOW, LOGINS)
    ).all_time.unavailable == "too_large"


async def test_window_counts_each_kind_on_its_own_timestamp(db_session: AsyncSession) -> None:
    b = Builder(db_session)
    repo = await b.repo()
    alice = await b.actor("alice")
    bob = await b.actor("bob")
    await b.commit(repo, T0 + H, author=alice)
    await b.commit(repo, T0 + H, author=alice, merge=True)  # merges excluded
    await b.commit(repo, T0 - H, author=alice)  # before the window
    opened_here = await b.pr(repo, 1, author=alice, created=T0 + H)  # opened, still open
    merged_here = await b.pr(repo, 2, author=alice, created=T0 - 48 * H, merged=T0 + 2 * H)
    await b.review(merged_here, bob, T0 + H)  # bob reviews alice
    await b.review(merged_here, alice, T0 + H)  # self-review: not counted
    await b.review(opened_here, bob, T0 + timedelta(days=7))  # == until: excluded

    report = await contributors_report(db_session, repo.id, WINDOW, LOGINS)
    by_login = {p.login: p.activity for p in report.people}
    assert by_login["alice"] == Activity(commits=1, prs_opened=1, prs_merged=1, reviews=0)
    assert by_login["bob"] == Activity(commits=0, prs_opened=0, prs_merged=0, reviews=1)
    assert [p.login for p in report.people] == ["alice", "bob"]  # total 3 vs 1


async def test_since_is_inclusive(db_session: AsyncSession) -> None:
    b = Builder(db_session)
    repo = await b.repo()
    alice = await b.actor("alice")
    await b.commit(repo, T0, author=alice)
    report = await contributors_report(db_session, repo.id, WINDOW, LOGINS)
    assert report.people[0].activity.commits == 1


async def test_unlinked_commits_group_by_email_and_never_show_it(db_session: AsyncSession) -> None:
    b = Builder(db_session)
    repo = await b.repo()
    await b.commit(repo, T0 + H, email="Dev@Example.com", name="Dev Person")
    await b.commit(repo, T0 + 2 * H, email="dev@example.com", name="Dev Person")
    await b.commit(repo, T0 + 3 * H)  # no account, no email: unattributed, not shown

    report = await contributors_report(db_session, repo.id, WINDOW, LOGINS)
    assert [(p.login, p.email_only, p.activity.commits) for p in report.people] == [
        ("Dev Person", True, 2)
    ]
    assert all("@" not in p.login for p in report.people)


async def test_a_linked_person_with_two_emails_is_one_row(db_session: AsyncSession) -> None:
    b = Builder(db_session)
    repo = await b.repo()
    alice = await b.actor("alice")
    await b.commit(repo, T0 + H, author=alice, email="alice@work.example")
    await b.commit(repo, T0 + 2 * H, author=alice, email="alice@home.example")
    report = await contributors_report(db_session, repo.id, WINDOW, LOGINS)
    assert [(p.login, p.activity.commits) for p in report.people] == [("alice", 2)]


async def test_bots_are_summed_not_listed(db_session: AsyncSession) -> None:
    b = Builder(db_session)
    repo = await b.repo()
    typed = await b.actor("github-actions[bot]", bot=True)
    listed = await b.actor("pre-commit-ci")
    human = await b.actor("alice")
    await b.commit(repo, T0 + H, author=typed)
    await b.commit(repo, T0 + H, author=listed)
    await b.commit(repo, T0 + H, email="49699333+dependabot[bot]@users.noreply.github.com")
    pr = await b.pr(repo, 1, author=typed, created=T0 + H, merged=T0 + 2 * H)
    await b.review(pr, human, T0 + H)

    report = await contributors_report(db_session, repo.id, WINDOW, LOGINS)
    assert report.bot_activity == Activity(commits=3, prs_opened=1, prs_merged=1, reviews=0)
    assert [p.login for p in report.people] == ["alice"]


async def test_an_empty_window_has_no_people(db_session: AsyncSession) -> None:
    b = Builder(db_session)
    repo = await b.repo()
    report = await contributors_report(db_session, repo.id, WINDOW, LOGINS)
    assert report.people == [] and report.bot_activity == Activity()


async def test_an_email_shaped_author_name_is_never_shown(db_session: AsyncSession) -> None:
    b = Builder(db_session)
    repo = await b.repo()
    await b.commit(repo, T0 + H, email="x@example.com", name="x@example.com")

    report = await contributors_report(db_session, repo.id, WINDOW, LOGINS)
    assert [p.login for p in report.people] == ["Unknown author"]


async def test_an_email_shaped_anonymous_name_is_never_listed_all_time(
    db_session: AsyncSession,
) -> None:
    b = Builder(db_session)
    repo = await b.repo()
    await b.contributor(repo, 1, 3, name="dev@example.com", email="dev@example.com")
    await b.contributor(repo, 2, 2, name="Ann", email="ann@example.com")
    await b.contributor(repo, 3, 1, email="none@example.com")
    await b.snapshot_status(repo, "contributors")

    items = (await contributors_report(db_session, repo.id, WINDOW, LOGINS)).all_time.items
    assert [(i.name, i.anonymous) for i in items] == [
        ("Unknown author", True),
        ("Ann", True),
        (None, True),
    ]


async def test_same_name_people_keep_distinct_stable_private_identities(
    db_session: AsyncSession,
) -> None:
    b = Builder(db_session)
    repo = await b.repo()
    await b.commit(repo, T0 + H, email="one@example.test", name="Sam")
    await b.commit(repo, T0 + 2 * H, email="two@example.test", name="Sam")
    first = await contributors_report(db_session, repo.id, WINDOW, LOGINS)
    second = await contributors_report(db_session, repo.id, WINDOW, LOGINS)
    assert len({p.identity for p in first.people}) == 2
    assert [p.identity for p in first.people] == [p.identity for p in second.people]

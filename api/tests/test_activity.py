"""Commit patterns, the issue lifecycle, and the hub that rolls repositories up."""

from datetime import timedelta

import httpx
import respx
from sqlalchemy.ext.asyncio import AsyncSession

from app.metrics.activity import commit_patterns, issue_lifecycle
from app.metrics.window import Window
from app.models import Repository
from tests.metrics_factory import T0, Builder
from tests.test_metrics_endpoint import _signed_in_with_repo

NONE: frozenset[str] = frozenset()
WINDOW = Window.build(T0 - timedelta(days=14), T0 + timedelta(days=14))


async def test_commits_land_on_their_utc_weekday_and_hour(db_session: AsyncSession) -> None:
    b = Builder(db_session)
    repo = await b.repo()
    ann = await b.actor("ann")
    await b.commit(repo, T0, author=ann)  # Monday 09:00 UTC
    await b.commit(repo, T0 + timedelta(days=2, hours=5), author=ann)  # Wednesday 14:00
    await b.commit(repo, T0 + timedelta(hours=1), email="bob@example.com")

    patterns = await commit_patterns(db_session, repo.id, WINDOW, NONE)

    assert patterns.total == 3
    assert patterns.authors == 2
    assert patterns.grid[0][9] == 1
    assert patterns.grid[0][10] == 1
    assert patterns.grid[2][14] == 1


async def test_merges_bots_and_out_of_window_commits_are_not_counted(
    db_session: AsyncSession,
) -> None:
    b = Builder(db_session)
    repo = await b.repo()
    ann = await b.actor("ann")
    bot = await b.actor("dependabot[bot]", bot=True)
    await b.commit(repo, T0, author=ann)
    await b.commit(repo, T0, author=ann, merge=True)
    await b.commit(repo, T0, author=bot)
    await b.commit(repo, T0, email="41898282+github-actions[bot]@users.noreply.github.com")
    await b.commit(repo, T0 + timedelta(days=30), author=ann)

    patterns = await commit_patterns(db_session, repo.id, WINDOW, NONE)

    assert patterns.total == 1


async def test_every_week_in_the_window_is_listed_even_when_empty(
    db_session: AsyncSession,
) -> None:
    b = Builder(db_session)
    repo = await b.repo()
    await b.commit(repo, T0, email="ann@example.com")

    weekly = (await commit_patterns(db_session, repo.id, WINDOW, NONE)).weekly

    assert len(weekly) == 5
    assert sum(w.commits for w in weekly) == 1
    assert [w.commits for w in weekly if w.week == T0.date()] == [1]


async def test_issues_opened_closed_and_still_open_per_week(db_session: AsyncSession) -> None:
    b = Builder(db_session)
    repo = await b.repo()
    # Opened before the window, closed inside it as completed.
    await b.issue(repo, 1, created=T0 - timedelta(days=60), closed=T0 + timedelta(days=1))
    # Opened inside, closed inside as not planned.
    await b.issue(repo, 2, created=T0, closed=T0 + timedelta(days=8), reason="not_planned")
    # Opened inside, still open.
    await b.issue(repo, 3, created=T0 + timedelta(days=2))
    # Closed long before the window: not part of it at all.
    await b.issue(repo, 4, created=T0 - timedelta(days=90), closed=T0 - timedelta(days=80))

    life = await issue_lifecycle(db_session, repo.id, WINDOW, NONE)

    assert (life.opened, life.closed, life.open_now) == (2, 2, 1)
    assert life.closed_by_reason == {"completed": 1, "not_planned": 1}
    week = {w.week: w for w in life.weekly}
    this = week[T0.date()]
    assert (this.opened, this.closed, this.open_at_end) == (2, 1, 2)
    nxt = week[T0.date() + timedelta(days=7)]
    assert (nxt.opened, nxt.closed, nxt.open_at_end) == (0, 1, 1)


async def test_bot_issues_are_left_out(db_session: AsyncSession) -> None:
    b = Builder(db_session)
    repo = await b.repo()
    bot = await b.actor("renovate[bot]", bot=True)
    await b.issue(repo, 1, author=bot, created=T0)

    life = await issue_lifecycle(db_session, repo.id, WINDOW, NONE)

    assert (life.opened, life.open_now) == (0, 0)


async def test_activity_requires_a_session(client: httpx.AsyncClient) -> None:
    assert (await client.get("/api/repositories/1/activity")).status_code == 401
    assert (await client.get("/api/hub")).status_code == 401


@respx.mock
async def test_activity_endpoint_returns_both_views(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    repo_id = await _signed_in_with_repo(client)
    repo = await db_session.get(Repository, repo_id)
    assert repo is not None
    b = Builder(db_session)
    await b.commit(repo, T0, email="ann@example.com")
    await b.issue(repo, 1, created=T0)

    body = (
        await client.get(
            f"/api/repositories/{repo_id}/activity",
            params={"since": WINDOW.since.isoformat(), "until": WINDOW.until.isoformat()},
        )
    ).json()

    assert body["commits"]["total"] == 1
    assert len(body["commits"]["grid"]) == 7
    assert all(len(row) == 24 for row in body["commits"]["grid"])
    assert body["issues"]["opened"] == 1
    assert body["issues"]["open_now"] == 1
    assert "ann@example.com" not in str(body)


@respx.mock
async def test_unknown_repository_activity_is_404(client: httpx.AsyncClient) -> None:
    await _signed_in_with_repo(client)
    assert (await client.get("/api/repositories/999999/activity")).status_code == 404


@respx.mock
async def test_hub_rolls_up_every_visible_repository(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    repo_id = await _signed_in_with_repo(client)
    repo = await db_session.get(Repository, repo_id)
    assert repo is not None
    b = Builder(db_session)
    await b.commit(repo, T0, email="ann@example.com")
    await b.commit(repo, T0 + timedelta(hours=2), email="ann@example.com")
    await b.issue(repo, 1, created=T0)

    body = (
        await client.get(
            "/api/hub",
            params={"since": WINDOW.since.isoformat(), "until": WINDOW.until.isoformat()},
        )
    ).json()

    assert body["totals"]["repositories"] == 1
    assert body["totals"]["commits"] == 2
    assert body["totals"]["issues_open"] == 1
    [row] = body["repositories"]
    assert (row["owner"], row["name"], row["commits"]) == ("encode", "httpx", 2)
    assert row["cycle_time"] == {"median": None, "n": 0}
    assert "ann@example.com" not in str(body)


@respx.mock
async def test_hub_rejects_a_bad_window(client: httpx.AsyncClient) -> None:
    await _signed_in_with_repo(client)
    same = "2026-08-01T00:00:00Z"
    response = await client.get("/api/hub", params={"since": same, "until": same})
    assert response.status_code == 422


@respx.mock
async def test_hub_counts_distinct_unlinked_people_with_same_name(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    repo_id = await _signed_in_with_repo(client)
    repo = await db_session.get(Repository, repo_id)
    assert repo is not None
    b = Builder(db_session)
    for email in ("one@example.test", "two@example.test"):
        await b.commit(repo, T0, email=email, name="Sam")
    params = {"since": WINDOW.since.isoformat(), "until": WINDOW.until.isoformat()}
    body = (await client.get("/api/hub", params=params)).json()
    assert body["totals"]["people"] == 2
    assert body["repositories"][0]["people"] == 2
    people = (await client.get(f"/api/repositories/{repo_id}/contributors", params=params)).json()[
        "window"
    ]["people"]
    assert len({person["id"] for person in people}) == 2
    assert "@" not in str(people)

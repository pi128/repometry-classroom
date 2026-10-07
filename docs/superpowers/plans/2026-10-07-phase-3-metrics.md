# Phase 3 — Metrics Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Compute the seven delivery metrics from ingested rows, serve them from one endpoint, and show them in the web app as seven cards with a weekly trend each.

**Architecture:** SQL returns one *sample* per counted item (a PR, a request/review pair, an author-week); Python turns samples into summaries (median, p75, n, suppressed) with one percentile implementation. `compute_all` runs the seven queries and builds the report; `GET /api/repositories/{id}/metrics` serves it behind the existing access check. The web app opens a metrics view from `?repo=<id>`.

**Tech Stack:** FastAPI, SQLAlchemy 2 async + psycopg 3, Postgres 16, pytest + respx; React 18, TanStack Query 5, Recharts 2, Vitest + Testing Library.

**Spec:** `docs/superpowers/specs/2026-09-30-phase-3-metrics-design.md`

## Global Constraints

- **Median and p75, never a mean.** Percentiles use linear interpolation — the same definition as Postgres `percentile_cont`.
- **Every figure carries `n`. Fewer than 5 items → `null` with `suppressed: true`.** Applies to the overall summary, every weekly bucket, and every per-reviewer row.
- **A window is `[since, until)`** on the metric's closing event. Default: last 90 days ending now. `since >= until` or a window longer than 2 years (730 days) → 422.
- **Durations are seconds** in the API. Formatting is the web's job.
- **Weeks are ISO weeks starting Monday, in UTC.**
- **Bots are excluded** from every people-based metric: `github_actors.is_bot`, plus `BOT_LOGINS` (comma-separated, case-insensitive). PRs and issues *authored* by a bot are excluded from all PR/issue metrics and counted as `bot_authored`.
- **A repository the user can't see is a 404, not a 403** — use the existing access check.
- **Python 3.14, mypy strict, ruff line length 100.** No new Python or npm dependencies.
- **No SQLite, no Docker.** Tests use the Postgres at `TEST_DATABASE_URL`.
- Every commit message ends with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Any test that asserts something is **excluded or absent** gets the sabotage check from `docs/test-plan.md`: break the guard, watch the test go red, restore it.

**Two interpretations this plan fixes, where the spec was silent:**
1. A review or request whose reviewer account was deleted (`reviewer_id` null on a review) is **excluded** — we can't show it isn't the author or a bot. A PR whose *author* was deleted (`author_id` null) is **kept**.
2. Issues closed for any reason other than `completed` (or null) are excluded and counted **by reason**. The recorded fixture has `duplicate` as well as `not_planned`.

## Review Focus

1. **Issue closed reasons beyond the two the spec names** — the fixture's 90-day window has 4 `duplicate` closes. Expected: excluded from lead time, counted as `closed_duplicate`. Test in Task 7.
2. **Bot commits with no linked account** (`49699333+dependabot[bot]@users.noreply.github.com`) — `is_bot` can't catch them because there is no actor row. Expected: excluded. Test in Task 7.
3. **Deleted accounts** — a PR with `author_id` null and a review with `reviewer_id` null must not crash `IS DISTINCT FROM` logic or silently count as self-review. Expected: PR kept, review excluded. Test in Task 5.
4. **Timezones on input and week edges** — `?since=2026-08-01T00:00:00` (naive) and `-05:00` offsets; a commit at Sunday 23:30 `-05:00` is Monday in UTC. Expected: naive = UTC; weeks bucket in UTC. Tests in Task 1 and Task 9.
5. **A repository that was never synced** — every table empty for it. Expected: 200, all seven metrics `n = 0` and suppressed, share `null`, no division by zero. Tests in Task 8 and Task 9.

---

## File Structure

```
api/app/config.py                    MODIFY  BOT_LOGINS setting; shared list parser
api/app/fixture_replay.py            CREATE  replay the recorded bundle through real ingestion
api/scripts/seed_demo.py             MODIFY  use fixture_replay
api/app/metrics/__init__.py          CREATE  empty
api/app/metrics/window.py            CREATE  Window, week_start, weeks_in
api/app/metrics/stats.py             CREATE  percentile, summarize, Summary
api/app/metrics/bots.py              CREATE  is_human(), human_author(), BOT_EMAIL_LIKE
api/app/metrics/samples.py           CREATE  Sample, MetricSamples
api/app/metrics/queries_pr.py        CREATE  cycle_time, pr_size, review_participation, time_to_first_review
api/app/metrics/turnaround.py        CREATE  pair_requests (pure) + review_turnaround (SQL)
api/app/metrics/queries_other.py     CREATE  commit_frequency, issue_lead_time
api/app/metrics/service.py           CREATE  compute_all → list[MetricResult]
api/app/routers/metrics.py           CREATE  GET /api/repositories/{id}/metrics
api/app/routers/repositories.py      MODIFY  rename _authorized_repository → authorized_repository
api/app/main.py                      MODIFY  include metrics router
api/tests/metrics_factory.py         CREATE  tiny builders for hand-made datasets
api/tests/test_metrics_stats.py      CREATE
api/tests/test_metrics_bots.py       CREATE
api/tests/test_fixture_replay.py     CREATE
api/tests/test_metrics_pr.py         CREATE
api/tests/test_metrics_first_review.py CREATE
api/tests/test_metrics_turnaround.py CREATE
api/tests/test_metrics_other.py      CREATE
api/tests/test_metrics_service.py    CREATE
api/tests/test_metrics_endpoint.py   CREATE
api/tests/golden_support.py          CREATE  build_golden(session) → dict
api/tests/test_metrics_golden.py     CREATE
api/tests/golden/pydantic-metrics.json CREATE (generated)
api/scripts/update_golden.py         CREATE
web/src/lib/api.ts                   MODIFY  metrics types + fetchMetrics
web/src/lib/time.ts                  MODIFY  formatDuration
web/src/lib/metrics.ts               CREATE  labels, formatValue, toChartPoints, count labels
web/src/hooks/useMetrics.ts          CREATE
web/src/components/MetricCard.tsx    CREATE
web/src/components/MetricsView.tsx   CREATE
web/src/components/RepositoryRow.tsx MODIFY  "View metrics" link
web/src/App.tsx                      MODIFY  ?repo=<id> opens MetricsView
web/src/test/render.tsx              MODIFY  metrics route in mockApi
docs/metrics.md                      REWRITE stub → reference
docs/adr/0011-samples-in-sql-summaries-in-python.md CREATE
docs/test-plan.md                    MODIFY  Phase 3 section
.env.example                         MODIFY  BOT_LOGINS
```

Run all API commands from `api/` with the environment loaded:
`cd api && set -a && . ../.env && set +a`. Then `uv run pytest ...`.
Web commands run from `web/`: `pnpm test`, `pnpm typecheck`, `pnpm lint`.

---

### Task 1: Window and statistics

**Files:**
- Create: `api/app/metrics/__init__.py`, `api/app/metrics/window.py`, `api/app/metrics/stats.py`
- Test: `api/tests/test_metrics_stats.py`

**Interfaces:**
- Produces:
  - `class WindowError(ValueError)`
  - `@dataclass(frozen=True) class Window(since: datetime, until: datetime)` with `Window.build(since: datetime | None, until: datetime | None, *, now: datetime | None = None) -> Window`
  - `week_start(moment: datetime) -> date` (Monday, UTC)
  - `weeks_in(window: Window) -> list[date]`
  - `MIN_SAMPLES = 5`
  - `@dataclass(frozen=True) class Summary(n: int, median: float | None, p75: float | None, suppressed: bool)`
  - `percentile(sorted_values: Sequence[float], p: float) -> float`
  - `summarize(values: Iterable[float]) -> Summary`

- [ ] **Step 1: Write the failing tests**

`api/tests/test_metrics_stats.py`:

```python
"""Percentiles, suppression, and the window every metric is measured in.

One percentile implementation serves the summary, every weekly bucket, and every
per-reviewer row, so it is checked against Postgres's own `percentile_cont` --
the definition the docs promise -- rather than against numbers worked out here.
"""

from datetime import UTC, date, datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.metrics.stats import MIN_SAMPLES, Summary, percentile, summarize
from app.metrics.window import Window, WindowError, week_start, weeks_in

NOW = datetime(2026, 8, 31, 12, 0, tzinfo=UTC)


def test_percentile_interpolates_linearly() -> None:
    assert percentile([1.0, 2.0, 3.0, 4.0], 0.5) == 2.5
    assert percentile([1.0, 2.0, 3.0, 4.0], 0.75) == 3.25
    assert percentile([7.0], 0.75) == 7.0


def test_percentile_rejects_nonsense() -> None:
    with pytest.raises(ValueError):
        percentile([], 0.5)
    with pytest.raises(ValueError):
        percentile([1.0], 1.5)


async def test_percentile_matches_postgres_percentile_cont(db_session: AsyncSession) -> None:
    values = [3.0, 1.0, 40.0, 7.0, 7.0, 2.5, 1000.0, 12.0]
    row = (
        await db_session.execute(
            text(
                "SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY v),"
                " percentile_cont(0.75) WITHIN GROUP (ORDER BY v)"
                " FROM unnest(CAST(:vals AS double precision[])) AS t(v)"
            ),
            {"vals": values},
        )
    ).one()
    ordered = sorted(values)
    assert percentile(ordered, 0.5) == pytest.approx(row[0])
    assert percentile(ordered, 0.75) == pytest.approx(row[1])


def test_four_items_are_suppressed_and_five_are_not() -> None:
    assert MIN_SAMPLES == 5
    assert summarize([1, 2, 3, 4]) == Summary(n=4, median=None, p75=None, suppressed=True)
    five = summarize([5, 1, 4, 2, 3])
    assert five == Summary(n=5, median=3.0, p75=4.0, suppressed=False)


def test_no_items_is_suppressed_not_an_error() -> None:
    assert summarize([]) == Summary(n=0, median=None, p75=None, suppressed=True)


def test_default_window_is_ninety_days_ending_now() -> None:
    window = Window.build(None, None, now=NOW)
    assert window.until == NOW
    assert window.since == NOW - timedelta(days=90)


def test_naive_datetimes_are_read_as_utc_and_offsets_normalised() -> None:
    window = Window.build(
        datetime(2026, 8, 1),
        datetime(2026, 8, 31, 7, 0, tzinfo=timezone(timedelta(hours=-5))),
        now=NOW,
    )
    assert window.since == datetime(2026, 8, 1, tzinfo=UTC)
    assert window.until == datetime(2026, 8, 31, 12, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("since", "until"),
    [
        (NOW, NOW),
        (NOW, NOW - timedelta(days=1)),
        (NOW - timedelta(days=731), NOW),
    ],
)
def test_bad_windows_are_refused(since: datetime, until: datetime) -> None:
    with pytest.raises(WindowError):
        Window.build(since, until, now=NOW)


def test_exactly_two_years_is_allowed() -> None:
    Window.build(NOW - timedelta(days=730), NOW, now=NOW)


def test_weeks_start_on_monday_in_utc() -> None:
    # Sunday 23:30 at -05:00 is Monday 04:30 UTC.
    sunday_evening_east_coast = datetime(2026, 8, 30, 23, 30, tzinfo=timezone(timedelta(hours=-5)))
    assert week_start(sunday_evening_east_coast) == date(2026, 8, 31)
    assert week_start(datetime(2026, 8, 30, 23, 30, tzinfo=UTC)) == date(2026, 8, 24)


def test_weeks_in_covers_every_week_touched_by_the_window() -> None:
    window = Window.build(
        datetime(2026, 8, 5, tzinfo=UTC), datetime(2026, 8, 24, tzinfo=UTC), now=NOW
    )
    # until is exclusive: 2026-08-24 00:00 is not inside, so that week is not listed.
    assert weeks_in(window) == [date(2026, 8, 3), date(2026, 8, 10), date(2026, 8, 17)]
```

- [ ] **Step 2: Run them and watch them fail**

Run: `uv run pytest tests/test_metrics_stats.py -q`
Expected: collection error, `ModuleNotFoundError: No module named 'app.metrics'`.

- [ ] **Step 3: Implement**

`api/app/metrics/__init__.py`:

```python
"""Phase 3: delivery metrics computed from ingested rows. See docs/metrics.md."""
```

`api/app/metrics/window.py`:

```python
"""The time window a metric is measured in.

`[since, until)` on each metric's *closing* event: merged_at for cycle time,
closed_at for lead time, the review for turnaround. Weeks are ISO weeks in UTC,
because a team spread over time zones has no other week everyone agrees on.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

DEFAULT_DAYS = 90
MAX_SPAN = timedelta(days=730)


class WindowError(ValueError):
    """The requested window cannot be measured. The message is shown to the caller."""


def _utc(moment: datetime) -> datetime:
    # A naive datetime from a query string has no zone; UTC is the only reading
    # that does not depend on where the server happens to run.
    if moment.tzinfo is None:
        return moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC)


@dataclass(frozen=True)
class Window:
    since: datetime
    until: datetime

    @classmethod
    def build(
        cls, since: datetime | None, until: datetime | None, *, now: datetime | None = None
    ) -> Window:
        end = _utc(until) if until is not None else _utc(now or datetime.now(UTC))
        start = _utc(since) if since is not None else end - timedelta(days=DEFAULT_DAYS)
        if start >= end:
            raise WindowError("since must be earlier than until")
        if end - start > MAX_SPAN:
            raise WindowError("the window may be at most two years long")
        return cls(since=start, until=end)


def week_start(moment: datetime) -> date:
    """The Monday (UTC) of the ISO week containing `moment`."""
    day = _utc(moment).date()
    return day - timedelta(days=day.weekday())


def weeks_in(window: Window) -> list[date]:
    """Every week the window touches, in order -- including weeks with no data."""
    first = week_start(window.since)
    last = week_start(window.until - timedelta(microseconds=1))
    weeks = []
    current = first
    while current <= last:
        weeks.append(current)
        current += timedelta(days=7)
    return weeks
```

`api/app/metrics/stats.py`:

```python
"""Median and p75 with a sample size, or nothing.

Percentiles use linear interpolation between closest ranks -- the definition of
Postgres `percentile_cont`, which a test checks this against. Fewer than
MIN_SAMPLES items gives no number at all: a median of three pull requests is an
anecdote, and a tile showing it would look exactly like a fact.
"""

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

MIN_SAMPLES = 5


@dataclass(frozen=True)
class Summary:
    n: int
    median: float | None
    p75: float | None
    suppressed: bool


def percentile(sorted_values: Sequence[float], p: float) -> float:
    if not sorted_values:
        raise ValueError("percentile of no values")
    if not 0.0 <= p <= 1.0:
        raise ValueError(f"percentile {p} is outside [0, 1]")
    position = p * (len(sorted_values) - 1)
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return float(sorted_values[lower])
    weight = position - lower
    return float(sorted_values[lower] + (sorted_values[upper] - sorted_values[lower]) * weight)


def summarize(values: Iterable[float]) -> Summary:
    ordered = sorted(float(v) for v in values)
    n = len(ordered)
    if n < MIN_SAMPLES:
        return Summary(n=n, median=None, p75=None, suppressed=True)
    return Summary(
        n=n, median=percentile(ordered, 0.5), p75=percentile(ordered, 0.75), suppressed=False
    )
```

- [ ] **Step 4: Run the tests**

Run: `uv run pytest tests/test_metrics_stats.py -q`
Expected: all pass.

- [ ] **Step 5: Sabotage check**

In `summarize`, change `n < MIN_SAMPLES` to `n < 4`. Run the file: `test_four_items_are_suppressed_and_five_are_not` must fail. Restore it. In `_utc`, return `moment` unchanged for naive input. `test_naive_datetimes_are_read_as_utc_and_offsets_normalised` must fail. Restore it. Write both results down; Task 11 records them.

- [ ] **Step 6: Lint, typecheck, commit**

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy app tests
git add app/metrics tests/test_metrics_stats.py
git commit -m "feat(api): add the metrics window and percentile summaries

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 2: The bot rule and the BOT_LOGINS setting

**Files:**
- Modify: `api/app/config.py`
- Create: `api/app/metrics/bots.py`
- Modify: `.env.example`
- Test: `api/tests/test_metrics_bots.py`, and add a case to `api/tests/test_config.py`

**Interfaces:**
- Consumes: `GithubActor` from `app.models`.
- Produces:
  - `Settings.bot_logins: list[str]` (lower-cased; default `["pre-commit-ci", "codecov"]`)
  - `bot_logins() -> frozenset[str]` — reads settings
  - `is_human(actor: Any, logins: frozenset[str]) -> ColumnElement[bool]` — `actor` is `GithubActor` or an `aliased(GithubActor)`
  - `human_author(author: Any, author_id: Any, logins: frozenset[str]) -> ColumnElement[bool]` — true when the author is deleted (null id) or human
  - `BOT_EMAIL_LIKE = "%[bot]@%"`

- [ ] **Step 1: Write the failing tests**

Append to `api/tests/test_config.py`:

```python
def test_bot_logins_are_comma_separated_and_case_insensitive(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.config import get_settings

    monkeypatch.setenv("BOT_LOGINS", " Pre-Commit-CI , renovate ,,")
    get_settings.cache_clear()
    assert get_settings().bot_logins == ["pre-commit-ci", "renovate"]


def test_bot_logins_default_names_the_untyped_bots(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.config import get_settings

    monkeypatch.delenv("BOT_LOGINS", raising=False)
    get_settings.cache_clear()
    assert get_settings().bot_logins == ["pre-commit-ci", "codecov"]
```

(If `test_config.py` does not already import `pytest`, add `import pytest` at the top.)

`api/tests/test_metrics_bots.py`:

```python
"""The one bot predicate every metric uses.

GitHub types most bots as Bot, and `is_bot` catches those. A few run under
ordinary user accounts and only the configured list catches them. Both halves
are tested, because either one alone passes a suite that only checks the other.
"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.metrics.bots import human_author, is_human
from app.models import GithubActor, PullRequest
from tests.metrics_factory import Builder

LOGINS = frozenset({"pre-commit-ci"})


async def test_typed_bots_and_listed_logins_are_not_human(db_session: AsyncSession) -> None:
    b = Builder(db_session)
    await b.actor("alice")
    await b.actor("dependabot[bot]", bot=True)
    await b.actor("Pre-Commit-CI")  # typed as a user by GitHub, listed by us

    humans = await db_session.scalars(
        select(GithubActor.login).where(is_human(GithubActor, LOGINS)).order_by(GithubActor.login)
    )
    assert list(humans) == ["alice"]


async def test_a_deleted_author_counts_as_human_and_a_bot_author_does_not(
    db_session: AsyncSession,
) -> None:
    b = Builder(db_session)
    repo = await b.repo()
    bot = await b.actor("renovate[bot]", bot=True)
    await b.pr(repo, 1, author=None)
    await b.pr(repo, 2, author=bot)

    author = aliased(GithubActor)
    numbers = await db_session.scalars(
        select(PullRequest.number)
        .outerjoin(author, author.id == PullRequest.author_id)
        .where(human_author(author, PullRequest.author_id, LOGINS))
    )
    assert list(numbers) == [1]
```

- [ ] **Step 2: Write the shared test builder**

This builder is used by every metrics test from here on. `api/tests/metrics_factory.py`:

```python
"""Tiny builders for hand-made metric datasets.

Each test states the rows that matter and nothing else. Node IDs are generated,
because uniqueness on them is ingestion's concern, not the metric's.
"""

import itertools
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Commit,
    GithubActor,
    Issue,
    PullRequest,
    Repository,
    Review,
    ReviewRequest,
)

#: A fixed clock for hand-made data. Windows in tests are built around it.
T0 = datetime(2026, 8, 3, 9, 0, tzinfo=UTC)  # a Monday

_ids = itertools.count(1)


def _node(prefix: str) -> str:
    return f"{prefix}_{next(_ids)}"


class Builder:
    def __init__(self, session: AsyncSession) -> None:
        self.s = session

    async def _add[T](self, row: T) -> T:
        self.s.add(row)
        await self.s.flush()
        return row

    async def repo(self, name: str = "demo") -> Repository:
        return await self._add(
            Repository(github_node_id=_node("R"), owner="acme", name=name, default_branch="main")
        )

    async def actor(self, login: str, *, bot: bool = False) -> GithubActor:
        return await self._add(GithubActor(github_node_id=_node("U"), login=login, is_bot=bot))

    async def pr(
        self,
        repo: Repository,
        number: int,
        *,
        author: GithubActor | None,
        created: datetime = T0,
        ready: datetime | None = None,
        merged: datetime | None = None,
        closed: datetime | None = None,
        state: str | None = None,
        draft: bool = False,
        additions: int | None = None,
        deletions: int | None = None,
    ) -> PullRequest:
        if state is None:
            state = "MERGED" if merged else ("CLOSED" if closed else "OPEN")
        return await self._add(
            PullRequest(
                github_node_id=_node("PR"),
                repository_id=repo.id,
                number=number,
                author_id=author.id if author else None,
                state=state,
                is_draft=draft,
                created_at=created,
                ready_for_review_at=ready,
                merged_at=merged,
                closed_at=closed or merged,
                github_updated_at=merged or closed or created,
                additions=additions,
                deletions=deletions,
            )
        )

    async def review(
        self,
        pr: PullRequest,
        reviewer: GithubActor | None,
        submitted: datetime | None,
        *,
        state: str = "APPROVED",
    ) -> Review:
        return await self._add(
            Review(
                github_node_id=_node("PRR"),
                pull_request_id=pr.id,
                reviewer_id=reviewer.id if reviewer else None,
                state=state,
                submitted_at=submitted,
            )
        )

    async def request(
        self,
        pr: PullRequest,
        reviewer: GithubActor | None,
        requested: datetime,
        *,
        removed: datetime | None = None,
    ) -> ReviewRequest:
        return await self._add(
            ReviewRequest(
                github_node_id=_node("RR"),
                pull_request_id=pr.id,
                reviewer_id=reviewer.id if reviewer else None,
                requested_at=requested,
                removed_at=removed,
            )
        )

    async def issue(
        self,
        repo: Repository,
        number: int,
        *,
        author: GithubActor | None = None,
        created: datetime = T0,
        closed: datetime | None = None,
        reason: str | None = None,
    ) -> Issue:
        return await self._add(
            Issue(
                github_node_id=_node("I"),
                repository_id=repo.id,
                number=number,
                author_id=author.id if author else None,
                state="closed" if closed else "open",
                created_at=created,
                closed_at=closed,
                closed_reason=reason,
                github_updated_at=closed or created,
            )
        )

    async def commit(
        self,
        repo: Repository,
        authored: datetime,
        *,
        author: GithubActor | None = None,
        email: str | None = None,
        merge: bool = False,
    ) -> Commit:
        sha = f"{next(_ids):040x}"
        return await self._add(
            Commit(
                repository_id=repo.id,
                sha=sha,
                author_id=author.id if author else None,
                author_email=email,
                authored_at=authored,
                committed_at=authored,
                is_merge=merge,
            )
        )
```

- [ ] **Step 3: Run the tests and watch them fail**

Run: `uv run pytest tests/test_metrics_bots.py tests/test_config.py -q`
Expected: `ModuleNotFoundError: No module named 'app.metrics.bots'`, and the config tests fail with `AttributeError: 'Settings' object has no attribute 'bot_logins'`.

- [ ] **Step 4: Implement the setting**

In `api/app/config.py`, replace the body of `_parse_origins` with a call to a module-level helper, and add the new field and validators. The `cors_origins` behaviour must not change.

```python
def _split_list(value: Any) -> Any:
    """Accept a comma-separated list as well as a JSON array.

    A .env file is read by the shell as often as by pydantic, and the shell
    strips the quotes off `CORS_ORIGINS=["http://localhost:5173"]`, leaving
    `[http://localhost:5173]` -- which is not JSON, so startup fails with a
    parse error that points at the wrong thing. Comma-separated survives both
    readers, so that is the documented form.
    """
    if not isinstance(value, str):
        return value
    text = value.strip()
    if text.startswith("["):
        return json.loads(text)
    return [item.strip() for item in text.split(",") if item.strip()]
```

Inside `Settings`, after `github_retry_cap_seconds`:

```python
    # Bots GitHub types as ordinary users, so `is_bot` cannot catch them.
    # Matched case-insensitively against login. Typed bots need no entry.
    bot_logins: list[str] = ["pre-commit-ci", "codecov"]
```

Replace the existing validator and add one for bot logins:

```python
    @field_validator("cors_origins", mode="before")
    @classmethod
    def _parse_origins(cls, value: Any) -> Any:
        return _split_list(value)

    @field_validator("bot_logins", mode="before")
    @classmethod
    def _parse_bot_logins(cls, value: Any) -> Any:
        return _split_list(value)

    @field_validator("bot_logins", mode="after")
    @classmethod
    def _lower_bot_logins(cls, value: list[str]) -> list[str]:
        return [login.lower() for login in value]
```

Append to `.env.example`:

```
# --- Phase 3 (metrics) -------------------------------------------------------
# Bots that GitHub reports as ordinary users. Comma-separated, case-insensitive.
# Bots GitHub types as Bot (dependabot[bot], github-actions[bot]) need no entry.
BOT_LOGINS=pre-commit-ci,codecov
```

- [ ] **Step 5: Implement the predicate**

`api/app/metrics/bots.py`:

```python
"""Who counts as a person.

Two sources, combined in one place so no metric can apply only half: GitHub's
own typing (`github_actors.is_bot`) and BOT_LOGINS for bots that run under
ordinary accounts. Commits add a third: an unlinked commit has no actor row at
all, so its email is the only evidence -- GitHub's bot noreply addresses end in
`[bot]@users.noreply.github.com`.
"""

from typing import Any

from sqlalchemy import ColumnElement, and_, func, or_

from app.config import get_settings

BOT_EMAIL_LIKE = "%[bot]@%"


def bot_logins() -> frozenset[str]:
    return frozenset(get_settings().bot_logins)


def is_human(actor: Any, logins: frozenset[str]) -> ColumnElement[bool]:
    """`actor` is GithubActor or an alias of it, joined into the query."""
    condition: ColumnElement[bool] = actor.is_bot.is_(False)
    if logins:
        condition = and_(condition, func.lower(actor.login).not_in(sorted(logins)))
    return condition


def human_author(author: Any, author_id: Any, logins: frozenset[str]) -> ColumnElement[bool]:
    """A deleted author (null id) is kept: deleted accounts are people, not bots."""
    return or_(author_id.is_(None), is_human(author, logins))
```

- [ ] **Step 6: Run the tests**

Run: `uv run pytest tests/test_metrics_bots.py tests/test_config.py -q`
Expected: all pass.

- [ ] **Step 7: Sabotage check**

Delete the `if logins:` block in `is_human`. `test_typed_bots_and_listed_logins_are_not_human` must fail. Restore it. Write the result down.

- [ ] **Step 8: Full suite, lint, typecheck, commit**

```bash
uv run pytest -q && uv run ruff check . && uv run ruff format --check . && uv run mypy app tests
git add app/config.py app/metrics/bots.py tests/metrics_factory.py tests/test_metrics_bots.py tests/test_config.py ../.env.example
git commit -m "feat(api): add the bot rule every metric shares, and BOT_LOGINS

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 3: Replaying the recorded fixture from app code

The golden test (Task 10) needs to load the pydantic recording through real ingestion, which today only `scripts/seed_demo.py` can do. Move that code into the app so the script, the golden test, and the golden-update script share it.

**Files:**
- Create: `api/app/fixture_replay.py`
- Modify: `api/scripts/seed_demo.py`
- Test: `api/tests/test_fixture_replay.py`

**Interfaces:**
- Produces:
  - `FIXTURE_PATH: pathlib.Path` → `api/tests/fixtures/pydantic-pydantic.json.gz`
  - `load_bundle(path: pathlib.Path = FIXTURE_PATH) -> dict[str, Any]`
  - `@dataclass class ReplayStats(pull_requests: int, reviews: int, review_requests: int, issues: int, pull_requests_skipped: int, commits: int, merges: int)`
  - `async def ingest_bundle(session: AsyncSession, bundle: dict[str, Any], *, added_by: int | None) -> tuple[Repository, ReplayStats]`

- [ ] **Step 1: Write the failing test**

`api/tests/test_fixture_replay.py`:

```python
"""The recording replays through real ingestion from app code.

Demo mode and the golden metric file both depend on this path. If it drifted
from what the recording contains, the golden file would be pinned to the drift.
"""

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.fixture_replay import ingest_bundle, load_bundle
from app.models import Commit, Issue, PullRequest


async def test_replaying_the_recording_ingests_every_kind_of_row(
    db_session: AsyncSession,
) -> None:
    repository, stats = await ingest_bundle(db_session, load_bundle(), added_by=None)

    assert (repository.owner, repository.name) == ("pydantic", "pydantic")
    assert stats.pull_requests == 200
    assert stats.issues == 69
    assert stats.commits == 100

    async def count(model: type) -> int:
        total = await db_session.scalar(
            select(func.count()).select_from(model).where(model.repository_id == repository.id)
        )
        return int(total or 0)

    assert await count(PullRequest) == 200
    assert await count(Issue) == 69
    assert await count(Commit) == 100
```

- [ ] **Step 2: Run it and watch it fail**

Run: `uv run pytest tests/test_fixture_replay.py -q`
Expected: `ModuleNotFoundError: No module named 'app.fixture_replay'`.

- [ ] **Step 3: Implement**

`api/app/fixture_replay.py`:

```python
"""Replay the recorded repository through real ingestion, with no network.

The recording (`tests/fixtures/pydantic-pydantic.json.gz`, written by
`scripts/record_fixture.py`) goes in through the same parsers and upserts a live
sync uses. Demo mode, the golden metric file, and its update script all load
data this way, so if ingestion is wrong, all three are wrong the same way --
which is the point of sharing it.
"""

import gzip
import json
import pathlib
from dataclasses import dataclass
from typing import Any, cast

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.github.graphql import GraphqlClient, GraphqlResult
from app.github.rest import FetchResult, RestFetcher
from app.models import Repository
from app.services.commits import sync_commits
from app.services.issues import sync_issues
from app.services.pull_requests import sync_pull_requests
from app.services.repositories import parse_facts, upsert_repository

FIXTURE_PATH = (
    pathlib.Path(__file__).resolve().parents[1] / "tests/fixtures/pydantic-pydantic.json.gz"
)


def load_bundle(path: pathlib.Path = FIXTURE_PATH) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(gzip.decompress(path.read_bytes()))
    return loaded


class _FixtureFetcher:
    """Answers like RestFetcher, from the recording instead of the network."""

    def __init__(self, bundle: dict[str, Any]) -> None:
        self._bundle = bundle

    async def get(self, path: str, *, params: Any = None, interactive: bool = False) -> FetchResult:
        payload: Any = []
        if path.endswith("/issues"):
            payload = self._bundle["issues"]
        elif path.endswith("/commits"):
            payload = self._bundle["commits"]
        return FetchResult(200, False, payload, httpx.Headers({}), 1)


class _FixtureGraphql:
    """Answers like GraphqlClient, page by recorded page."""

    def __init__(self, bundle: dict[str, Any]) -> None:
        # Deep-copied so marking the last page does not mutate the caller's bundle.
        self._pages: list[dict[str, Any]] = json.loads(json.dumps(bundle["pull_request_pages"]))
        self._index = 0

    async def execute(
        self, query: str, variables: Any = None, *, interactive: bool = False
    ) -> GraphqlResult:
        if self._index >= len(self._pages):
            empty = {
                "repository": {"pullRequests": {"pageInfo": {"hasNextPage": False}, "nodes": []}}
            }
            return GraphqlResult(data=empty, cost=0, remaining=None, attempts=1)
        page = self._pages[self._index]["data"]
        self._index += 1
        # The recording is a slice; tell the walker to stop at its end.
        if self._index >= len(self._pages):
            page["repository"]["pullRequests"]["pageInfo"]["hasNextPage"] = False
        return GraphqlResult(data=page, cost=page["rateLimit"]["cost"], remaining=None, attempts=1)


@dataclass
class ReplayStats:
    pull_requests: int
    reviews: int
    review_requests: int
    issues: int
    pull_requests_skipped: int
    commits: int
    merges: int


async def ingest_bundle(
    session: AsyncSession, bundle: dict[str, Any], *, added_by: int | None
) -> tuple[Repository, ReplayStats]:
    repository = await upsert_repository(
        session, parse_facts(bundle["repository"]), added_by=added_by
    )
    # The fakes match the real clients' call shapes, not their classes.
    gql = cast(GraphqlClient, _FixtureGraphql(bundle))
    rest = cast(RestFetcher, _FixtureFetcher(bundle))
    prs = await sync_pull_requests(session, gql, repository, since=None, max_pages=10)
    issues = await sync_issues(session, rest, repository, since=None, max_pages=1)
    commits = await sync_commits(session, rest, repository, since=None, max_pages=1)
    stats = ReplayStats(
        pull_requests=prs.pull_requests,
        reviews=prs.reviews,
        review_requests=prs.review_requests,
        issues=issues.issues,
        pull_requests_skipped=issues.pull_requests_skipped,
        commits=commits.commits,
        merges=commits.merges,
    )
    return repository, stats
```

If `GraphqlResult` is not importable from `app.github.graphql` at module level, check with `grep -n "class GraphqlResult" app/github/graphql.py`. The current seed script imports it from there.

- [ ] **Step 4: Point the seed script at it**

In `api/scripts/seed_demo.py`:
- Delete the `FixtureFetcher` and `FixtureGraphql` classes, the `FIXTURE` constant, and the now-unused imports (`gzip`, `json`, `httpx`, `FetchResult`, `sync_commits`, `sync_issues`, `sync_pull_requests`, `parse_facts`, `upsert_repository`).
- Add `from app.fixture_replay import FIXTURE_PATH, ingest_bundle, load_bundle`.
- In `main()`, replace `if not FIXTURE.exists()` / `bundle = json.loads(...)` with:

```python
    if not FIXTURE_PATH.exists():
        sys.exit(f"fixture missing: {FIXTURE_PATH}")
    bundle = load_bundle()
```

- Replace everything from `repository = await upsert_repository(` through `commits = await sync_commits(...)` with:

```python
        print(f"ingesting {bundle['recorded_from']} from the recording ...")
        repository, stats = await ingest_bundle(session, bundle, added_by=user.id)
        session.add(RepositoryAccess(user_id=user.id, repository_id=repository.id, has_access=True))
```

- Replace the three summary `print` calls at the end with:

```python
    print(
        f"  {stats.pull_requests} pull requests, {stats.reviews} reviews, "
        f"{stats.review_requests} review requests"
    )
    print(f"  {stats.issues} issues ({stats.pull_requests_skipped} pull requests filtered out)")
    print(f"  {stats.commits} commits ({stats.merges} merges)")
```

- [ ] **Step 5: Run the tests and the seed script**

```bash
uv run pytest tests/test_fixture_replay.py tests/test_fixture_sync.py -q
uv run python scripts/seed_demo.py
```

Expected: the tests pass. The seed prints `200 pull requests`, `69 issues (131 pull requests filtered out)`, `100 commits`, and a session cookie. It runs against `DATABASE_URL` (`sp29_dev`), which the script empties by design.

- [ ] **Step 6: Lint, typecheck, commit**

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy app tests
git add app/fixture_replay.py scripts/seed_demo.py tests/test_fixture_replay.py
git commit -m "refactor(api): replay the recorded fixture from app code

Demo seeding, the golden metric file, and its update script all need it.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 4: Pull-request metrics — cycle time, size, participation

**Files:**
- Create: `api/app/metrics/samples.py`, `api/app/metrics/queries_pr.py`
- Test: `api/tests/test_metrics_pr.py`

**Interfaces:**
- Consumes: `Window` (Task 1); `is_human`, `human_author` (Task 2); `Builder`, `T0` (Task 2).
- Produces:
  - `@dataclass(frozen=True) class Sample(key: str, at: datetime, value: float, group: str | None = None)`
  - `@dataclass class MetricSamples(samples: list[Sample], counts: dict[str, int])`
  - `qualifying_reviews(repo_id: int, logins: frozenset[str]) -> Subquery` with columns `pull_request_id`, `reviewer_id`, `submitted_at`
  - `async def cycle_time(session, repo_id: int, window: Window, logins: frozenset[str]) -> MetricSamples` — counts `closed_unmerged`, `bot_authored`
  - `async def pr_size(...) -> MetricSamples` — same signature; counts `size_unknown`, `bot_authored`
  - `async def review_participation(...) -> MetricSamples` — same signature; one sample per merged PR, value = distinct qualifying reviewers (0 included); counts `bot_authored`

Every sample `key` is `f"#{number}"`. `at` is `merged_at`.

- [ ] **Step 1: Write the failing tests**

`api/tests/test_metrics_pr.py`:

```python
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
```

- [ ] **Step 2: Run them and watch them fail**

Run: `uv run pytest tests/test_metrics_pr.py -q`
Expected: `ModuleNotFoundError: No module named 'app.metrics.queries_pr'`.

- [ ] **Step 3: Implement**

`api/app/metrics/samples.py`:

```python
"""What a metric query returns: the items it counted, not a statistic.

Returning samples rather than a percentile means a test can pin *which* pull
requests were counted -- where edge-case bugs actually hide -- and the weekly
trend is the same summary applied to samples grouped by week. See ADR 0011.
"""

from dataclasses import dataclass, field
from datetime import datetime


@dataclass(frozen=True)
class Sample:
    key: str  # what was counted, e.g. "#123" or "#123 @alice"
    at: datetime  # the closing event; decides the window and the week
    value: float  # seconds, lines, commits, or reviewers
    group: str | None = None  # reviewer login, for per-reviewer turnaround


@dataclass
class MetricSamples:
    samples: list[Sample]
    counts: dict[str, int] = field(default_factory=dict)
```

`api/app/metrics/queries_pr.py`:

```python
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
        select(func.count())
        .select_from(PullRequest)
        .where(
            PullRequest.repository_id == repo_id,
            PullRequest.merged_at.is_(None),
            PullRequest.closed_at.is_not(None),
            _in(PullRequest.closed_at, window),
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
    unknown = await session.scalar(
        _human_prs(and_(merged, ~known), logins, func.count())
    )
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
```

- [ ] **Step 4: Run the tests**

Run: `uv run pytest tests/test_metrics_pr.py -q`
Expected: all pass.

- [ ] **Step 5: Sabotage checks, one at a time**

Restore after each:
1. Replace `_start()`'s body with `return PullRequest.created_at`. `test_cycle_time_starts_at_ready_for_review_when_there_is_one` fails.
2. In `_human_prs`, drop the `human_author(...)` condition. `test_bot_authored_prs_are_excluded_and_counted` fails.
3. In `qualifying_reviews`, drop `Review.reviewer_id.is_distinct_from(PullRequest.author_id)`. `test_participation_counts_distinct_people_and_keeps_zero` fails.
4. In `_merged_in`, change `<` in `_in` to `<=`. `test_window_is_inclusive_at_since_and_exclusive_at_until` fails.

Write each result down.

- [ ] **Step 6: Lint, typecheck, commit**

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy app tests
git add app/metrics/samples.py app/metrics/queries_pr.py tests/test_metrics_pr.py
git commit -m "feat(api): measure cycle time, PR size, and review participation

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 5: Time to first review

**Files:**
- Modify: `api/app/metrics/queries_pr.py`
- Test: `api/tests/test_metrics_first_review.py`

**Interfaces:**
- Consumes: `qualifying_reviews`, `_human_prs`, `_bot_authored`, `_start`, `_in` (Task 4).
- Produces: `async def time_to_first_review(session, repo_id: int, window: Window, logins: frozenset[str]) -> MetricSamples`. One sample per PR whose **first qualifying review** falls in the window; key `#n`, `at` = that review's `submitted_at`. Counts: `merged_unreviewed` (merged in window, no qualifying review ever), `awaiting_first_review` (open, not draft, no qualifying review — current state, not windowed), `bot_authored`.

- [ ] **Step 1: Write the failing tests**

`api/tests/test_metrics_first_review.py`:

```python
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
```

- [ ] **Step 2: Run them and watch them fail**

Run: `uv run pytest tests/test_metrics_first_review.py -q`
Expected: `ImportError: cannot import name 'time_to_first_review'`.

- [ ] **Step 3: Implement**

Append to `api/app/metrics/queries_pr.py`:

```python
async def time_to_first_review(
    session: AsyncSession, repo_id: int, window: Window, logins: frozenset[str]
) -> MetricSamples:
    reviews = qualifying_reviews(repo_id, logins)
    first = (
        select(reviews.c.pull_request_id, func.min(reviews.c.submitted_at).label("first_at"))
        .group_by(reviews.c.pull_request_id)
        .subquery("first_review")
    )
    # Reviewed while still a draft: the reviewer responded before the clock
    # started, which is a wait of zero, not a negative one.
    seconds = func.greatest(extract("epoch", first.c.first_at - _start()), 0)
    in_repo = PullRequest.repository_id == repo_id
    rows = await session.execute(
        _human_prs(
            and_(in_repo, _in(first.c.first_at, window)),
            logins,
            PullRequest.number,
            first.c.first_at,
            seconds,
        )
        .join(first, first.c.pull_request_id == PullRequest.id)
        .order_by(PullRequest.number)
    )
    samples = [Sample(f"#{n}", at, float(s)) for n, at, s in rows.all()]

    never_reviewed = PullRequest.id.not_in(select(first.c.pull_request_id))
    merged = _merged_in(repo_id, window)
    merged_unreviewed = await session.scalar(
        _human_prs(and_(merged, never_reviewed), logins, func.count())
    )
    waiting = await session.scalar(
        _human_prs(
            and_(
                in_repo,
                PullRequest.state == "OPEN",
                PullRequest.is_draft.is_(False),
                never_reviewed,
            ),
            logins,
            func.count(),
        )
    )
    return MetricSamples(
        samples,
        {
            "merged_unreviewed": int(merged_unreviewed or 0),
            "awaiting_first_review": int(waiting or 0),
            # Bot PRs merged in the window: the same population as merged_unreviewed.
            "bot_authored": await _bot_authored(session, merged, logins),
        },
    )
```


- [ ] **Step 4: Run the tests**

Run: `uv run pytest tests/test_metrics_first_review.py tests/test_metrics_pr.py -q`
Expected: all pass.

- [ ] **Step 5: Sabotage checks, one at a time**

Restore after each:
1. Remove `func.greatest(..., 0)` so the bare `extract` is used. `test_a_review_while_draft_clamps_to_zero` fails with a negative value.
2. Remove `PullRequest.is_draft.is_(False)`. `test_open_prs_waiting_on_a_first_review_are_counted` fails (2, not 1).
3. In `qualifying_reviews`, change the reviewer `join` to `outerjoin`. `test_deleted_accounts_neither_crash_nor_count_as_self_review` fails, because the deleted reviewer's 1 h review becomes the first.

- [ ] **Step 6: Lint, typecheck, commit**

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy app tests
git add app/metrics/queries_pr.py tests/test_metrics_first_review.py
git commit -m "feat(api): measure time to first review

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 6: Review turnaround

The pairing rules (re-request, removal, team requests) are a pure function, so they're tested without a database. A thin SQL layer feeds it.

**Files:**
- Create: `api/app/metrics/turnaround.py`
- Test: `api/tests/test_metrics_turnaround.py`

**Interfaces:**
- Consumes: `Sample`, `MetricSamples` (Task 4); `is_human` (Task 2); `Window` (Task 1).
- Produces:
  - `@dataclass(frozen=True) class RequestRow(pull_request_id: int, number: int, reviewer_id: int, login: str, requested_at: datetime, removed_at: datetime | None, pr_open: bool)`
  - `@dataclass(frozen=True) class Answered(request: RequestRow, answered_at: datetime)`
  - `def pair_requests(requests: list[RequestRow], reviews: dict[tuple[int, int], list[datetime]]) -> tuple[list[Answered], int]`. The second value is the outstanding count.
  - `async def review_turnaround(session, repo_id: int, window: Window, logins: frozenset[str]) -> MetricSamples` — sample key `f"#{number} @{login}"`, `group=login`, `at=answered_at`; counts `outstanding`, `team_requests`.

**The rules** (copy them into the module docstring):
- A request's answer is the reviewer's first review on that PR at or after `requested_at`, and before that reviewer's **next** request on the same PR, if there is one. A re-request starts a new clock, and an earlier unanswered request is superseded.
- A request removed at or before its answer, or removed with no answer, is excluded.
- Outstanding means no answer, not removed, not superseded, and the PR is still open.
- Team requests (`reviewer_id` null) are excluded and counted as `team_requests` when `requested_at` falls in the window.
- Bot reviewers are excluded entirely.

- [ ] **Step 1: Write the failing tests**

`api/tests/test_metrics_turnaround.py`:

```python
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
    assert result.counts == {"outstanding": 0, "team_requests": 1}
```

- [ ] **Step 2: Run them and watch them fail**

Run: `uv run pytest tests/test_metrics_turnaround.py -q`
Expected: `ModuleNotFoundError: No module named 'app.metrics.turnaround'`.

- [ ] **Step 3: Implement**

`api/app/metrics/turnaround.py`:

```python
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

from app.metrics.bots import is_human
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
        .where(PullRequest.repository_id == repo_id, is_human(reviewer, logins))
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

    team = await session.scalar(
        select(func.count())
        .select_from(ReviewRequest)
        .join(PullRequest, PullRequest.id == ReviewRequest.pull_request_id)
        .where(
            PullRequest.repository_id == repo_id,
            ReviewRequest.reviewer_id.is_(None),
            and_(
                ReviewRequest.requested_at >= window.since,
                ReviewRequest.requested_at < window.until,
            ),
        )
    )
    return MetricSamples(samples, {"outstanding": outstanding, "team_requests": int(team or 0)})
```

- [ ] **Step 4: Run the tests**

Run: `uv run pytest tests/test_metrics_turnaround.py -q`
Expected: all pass.

- [ ] **Step 5: Sabotage checks, one at a time**

Restore after each:
1. Delete the `if answer is not None and next_at is not None and answer >= next_at:` block. `test_a_re_request_starts_a_new_clock` and `test_an_unanswered_request_is_superseded_by_the_next_one` fail.
2. Delete the `removed_at <= answer` check. `test_a_request_removed_before_any_review_is_excluded` fails.
3. Remove `is_human(reviewer, logins)` from the request query. `test_turnaround_from_the_database` fails.

- [ ] **Step 6: Lint, typecheck, commit**

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy app tests
git add app/metrics/turnaround.py tests/test_metrics_turnaround.py
git commit -m "feat(api): measure review turnaround per request and reviewer

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 7: Commit frequency and issue lead time

**Files:**
- Create: `api/app/metrics/queries_other.py`
- Test: `api/tests/test_metrics_other.py`

**Interfaces:**
- Consumes: `Sample`, `MetricSamples`; `is_human`, `human_author`, `BOT_EMAIL_LIKE`; `Window`.
- Produces:
  - `async def commit_frequency(session, repo_id: int, window: Window, logins: frozenset[str]) -> MetricSamples` — one sample per (author, ISO week). Key is `f"{who} {week_monday_iso}"`, where `who` is the login if the commit is linked to an account and the lower-cased email otherwise. `at` is the week's Monday 00:00 UTC; value is the number of commits. Counts: `unattributed`.
  - `async def issue_lead_time(...) -> MetricSamples` — key `#n`, `at` = `closed_at`. Counts: `open`, `bot_authored`, and `closed_<reason>` for every non-completed reason present (e.g. `closed_not_planned`, `closed_duplicate`).

- [ ] **Step 1: Write the failing tests**

`api/tests/test_metrics_other.py`:

```python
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
```

- [ ] **Step 2: Run them and watch them fail**

Run: `uv run pytest tests/test_metrics_other.py -q`
Expected: `ModuleNotFoundError: No module named 'app.metrics.queries_other'`.

- [ ] **Step 3: Implement**

`api/app/metrics/queries_other.py`:

```python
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
from app.metrics.window import Window
from app.models import Commit, GithubActor, Issue


async def commit_frequency(
    session: AsyncSession, repo_id: int, window: Window, logins: frozenset[str]
) -> MetricSamples:
    author = aliased(GithubActor)
    email = func.lower(Commit.author_email)
    identity = func.coalesce(cast(Commit.author_id, String), email)
    label = func.coalesce(author.login, email)
    week = func.date_trunc("week", func.timezone("UTC", Commit.authored_at))
    scope = and_(
        Commit.repository_id == repo_id,
        Commit.is_merge.is_(False),
        Commit.authored_at >= window.since,
        Commit.authored_at < window.until,
    )
    rows = await session.execute(
        select(label, week, func.count())
        .select_from(Commit)
        .outerjoin(author, author.id == Commit.author_id)
        .where(
            scope,
            identity.is_not(None),
            or_(Commit.author_id.is_(None), is_human(author, logins)),
            or_(Commit.author_email.is_(None), ~email.like(BOT_EMAIL_LIKE)),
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
        .where(scope, Commit.author_id.is_(None), Commit.author_email.is_(None))
    )
    return MetricSamples(samples, {"unattributed": int(unattributed or 0)})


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
```

- [ ] **Step 4: Run the tests**

Run: `uv run pytest tests/test_metrics_other.py -q`
Expected: all pass. If `test_lead_time_counts_completed_issues_only` fails only on dict *order*, note that dict equality ignores order; look for a missing or extra key instead.

- [ ] **Step 5: Sabotage checks, one at a time**

Restore after each:
1. Remove `Commit.is_merge.is_(False)`. `test_commits_per_author_per_week_skipping_merges` fails (4, not 3).
2. Remove the `~email.like(BOT_EMAIL_LIKE)` condition. `test_bot_commits_are_excluded_linked_or_not` fails.
3. Replace `completed` with `Issue.closed_reason != "not_planned"`, the spec's narrower reading. `test_lead_time_counts_completed_issues_only` fails, because the duplicates leak in.
4. Replace `func.timezone("UTC", Commit.authored_at)` with `Commit.authored_at`. Run the Sunday test with `PGTZ=America/New_York uv run pytest tests/test_metrics_other.py -q -k sunday`. If it still passes because the test DB session is in UTC, record "not separable at this layer; the UTC conversion is pinned by the explicit timezone() call" instead.

- [ ] **Step 6: Lint, typecheck, commit**

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy app tests
git add app/metrics/queries_other.py tests/test_metrics_other.py
git commit -m "feat(api): measure commit frequency and issue lead time

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 8: The service — seven metrics, summaries, weekly trends

**Files:**
- Create: `api/app/metrics/service.py`
- Test: `api/tests/test_metrics_service.py`

**Interfaces:**
- Consumes: every query from Tasks 4–7; `summarize`, `Summary` (Task 1); `weeks_in`, `week_start` (Task 1).
- Produces:
  - `METRIC_KEYS = ("cycle_time", "time_to_first_review", "review_turnaround", "pr_size", "commit_frequency", "issue_lead_time", "review_participation")`
  - `UNITS: dict[str, str]` — `seconds` for the four durations, `lines` for size, `commits` for frequency, `reviewers` for participation
  - `@dataclass(frozen=True) class WeekSummary(week: date, summary: Summary)`
  - `@dataclass(frozen=True) class GroupSummary(name: str, summary: Summary)`
  - `@dataclass(frozen=True) class Share(n: int, value: float | None, suppressed: bool)`
  - `@dataclass(frozen=True) class MetricResult(key: str, unit: str, summary: Summary, weekly: list[WeekSummary], counts: dict[str, int], samples: list[Sample], by_reviewer: list[GroupSummary] | None, share: Share | None)`
  - `def summarize_metric(key: str, data: MetricSamples, window: Window) -> MetricResult`
  - `async def compute_all(session, repo_id: int, window: Window, logins: frozenset[str]) -> list[MetricResult]` — in `METRIC_KEYS` order.

- [ ] **Step 1: Write the failing tests**

`api/tests/test_metrics_service.py`:

```python
"""From samples to the report: summaries, weekly buckets, shares, per reviewer."""

from datetime import UTC, date, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.metrics.samples import MetricSamples, Sample
from app.metrics.service import METRIC_KEYS, compute_all, summarize_metric
from app.metrics.window import Window
from tests.metrics_factory import Builder

WINDOW = Window.build(
    datetime(2026, 8, 3, tzinfo=UTC), datetime(2026, 8, 17, tzinfo=UTC)
)  # two whole weeks


def at(day: int) -> datetime:
    return datetime(2026, 8, day, 12, tzinfo=UTC)


def test_weekly_buckets_cover_every_week_and_suppress_thin_ones() -> None:
    # Six samples in the first week, one in the second.
    samples = [Sample(f"#{i}", at(4), float(i)) for i in range(1, 7)] + [
        Sample("#7", at(11), 7.0)
    ]
    result = summarize_metric("cycle_time", MetricSamples(samples), WINDOW)

    assert [w.week for w in result.weekly] == [date(2026, 8, 3), date(2026, 8, 10)]
    assert result.weekly[0].summary.n == 6 and not result.weekly[0].summary.suppressed
    assert result.weekly[1].summary.n == 1 and result.weekly[1].summary.suppressed
    assert result.summary.n == 7 and result.summary.median == 4.0
    assert result.unit == "seconds"


def test_participation_reports_the_share_with_at_least_one_reviewer() -> None:
    values = [0, 1, 2, 0, 3, 1, 1, 0]
    samples = [Sample(f"#{i}", at(4), float(v)) for i, v in enumerate(values)]
    result = summarize_metric("review_participation", MetricSamples(samples), WINDOW)
    assert result.share is not None
    assert (result.share.n, result.share.value, result.share.suppressed) == (8, 5 / 8, False)


def test_a_share_of_nothing_is_suppressed_not_a_division_by_zero() -> None:
    result = summarize_metric("review_participation", MetricSamples([]), WINDOW)
    assert result.share is not None
    assert (result.share.n, result.share.value, result.share.suppressed) == (0, None, True)


def test_turnaround_is_also_summarised_per_reviewer_busiest_first() -> None:
    samples = [Sample(f"#{i} @bob", at(4), 60.0, group="bob") for i in range(6)] + [
        Sample("#9 @carol", at(4), 30.0, group="carol")
    ]
    result = summarize_metric("review_turnaround", MetricSamples(samples), WINDOW)
    assert result.by_reviewer is not None
    assert [(g.name, g.summary.n, g.summary.suppressed) for g in result.by_reviewer] == [
        ("bob", 6, False),
        ("carol", 1, True),
    ]


async def test_a_repository_never_synced_reports_seven_suppressed_metrics(
    db_session: AsyncSession,
) -> None:
    repo = await Builder(db_session).repo()
    results = await compute_all(db_session, repo.id, WINDOW, frozenset())

    assert [r.key for r in results] == list(METRIC_KEYS)
    for result in results:
        assert result.summary.n == 0 and result.summary.suppressed, result.key
        assert all(w.summary.suppressed for w in result.weekly), result.key
    participation = next(r for r in results if r.key == "review_participation")
    assert participation.share is not None and participation.share.value is None


async def test_compute_all_puts_samples_in_their_closing_week(db_session: AsyncSession) -> None:
    b = Builder(db_session)
    repo = await b.repo()
    alice = await b.actor("alice")
    for n in range(1, 6):
        await b.pr(
            repo,
            n,
            author=alice,
            created=at(4) - timedelta(hours=n),
            merged=at(11),
        )

    results = await compute_all(db_session, repo.id, WINDOW, frozenset())
    cycle = next(r for r in results if r.key == "cycle_time")
    assert [w.summary.n for w in cycle.weekly] == [0, 5]
```

- [ ] **Step 2: Run them and watch them fail**

Run: `uv run pytest tests/test_metrics_service.py -q`
Expected: `ModuleNotFoundError: No module named 'app.metrics.service'`.

- [ ] **Step 3: Implement**

`api/app/metrics/service.py`:

```python
"""All seven metrics for one repository and window.

Every figure -- the summary, each week, each reviewer -- goes through the same
`summarize`, so there is one percentile implementation and one suppression
rule rather than fourteen.
"""

from collections import defaultdict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date

from sqlalchemy.ext.asyncio import AsyncSession

from app.metrics.queries_other import commit_frequency, issue_lead_time
from app.metrics.queries_pr import cycle_time, pr_size, review_participation, time_to_first_review
from app.metrics.samples import MetricSamples, Sample
from app.metrics.stats import MIN_SAMPLES, Summary, summarize
from app.metrics.turnaround import review_turnaround
from app.metrics.window import Window, week_start, weeks_in

Query = Callable[[AsyncSession, int, Window, frozenset[str]], Awaitable[MetricSamples]]

QUERIES: dict[str, Query] = {
    "cycle_time": cycle_time,
    "time_to_first_review": time_to_first_review,
    "review_turnaround": review_turnaround,
    "pr_size": pr_size,
    "commit_frequency": commit_frequency,
    "issue_lead_time": issue_lead_time,
    "review_participation": review_participation,
}
METRIC_KEYS = tuple(QUERIES)

UNITS = {
    "cycle_time": "seconds",
    "time_to_first_review": "seconds",
    "review_turnaround": "seconds",
    "pr_size": "lines",
    "commit_frequency": "commits",
    "issue_lead_time": "seconds",
    "review_participation": "reviewers",
}


@dataclass(frozen=True)
class WeekSummary:
    week: date
    summary: Summary


@dataclass(frozen=True)
class GroupSummary:
    name: str
    summary: Summary


@dataclass(frozen=True)
class Share:
    n: int
    value: float | None
    suppressed: bool


@dataclass(frozen=True)
class MetricResult:
    key: str
    unit: str
    summary: Summary
    weekly: list[WeekSummary]
    counts: dict[str, int]
    samples: list[Sample]
    by_reviewer: list[GroupSummary] | None
    share: Share | None


def _weekly(samples: list[Sample], window: Window) -> list[WeekSummary]:
    buckets: dict[date, list[float]] = defaultdict(list)
    for sample in samples:
        buckets[week_start(sample.at)].append(sample.value)
    return [WeekSummary(week, summarize(buckets.get(week, []))) for week in weeks_in(window)]


def _by_reviewer(samples: list[Sample]) -> list[GroupSummary]:
    groups: dict[str, list[float]] = defaultdict(list)
    for sample in samples:
        if sample.group is not None:
            groups[sample.group].append(sample.value)
    summaries = [GroupSummary(name, summarize(values)) for name, values in groups.items()]
    return sorted(summaries, key=lambda g: (-g.summary.n, g.name))


def _share(samples: list[Sample]) -> Share:
    n = len(samples)
    if n < MIN_SAMPLES:
        return Share(n=n, value=None, suppressed=True)
    reviewed = sum(1 for s in samples if s.value >= 1)
    return Share(n=n, value=reviewed / n, suppressed=False)


def summarize_metric(key: str, data: MetricSamples, window: Window) -> MetricResult:
    return MetricResult(
        key=key,
        unit=UNITS[key],
        summary=summarize(s.value for s in data.samples),
        weekly=_weekly(data.samples, window),
        counts=dict(data.counts),
        samples=list(data.samples),
        by_reviewer=_by_reviewer(data.samples) if key == "review_turnaround" else None,
        share=_share(data.samples) if key == "review_participation" else None,
    )


async def compute_all(
    session: AsyncSession, repo_id: int, window: Window, logins: frozenset[str]
) -> list[MetricResult]:
    # Sequential on purpose: one AsyncSession cannot run queries concurrently.
    results = []
    for key, query in QUERIES.items():
        results.append(summarize_metric(key, await query(session, repo_id, window, logins), window))
    return results
```

- [ ] **Step 4: Run the tests**

Run: `uv run pytest tests/test_metrics_service.py -q`
Expected: all pass.

- [ ] **Step 5: Sabotage check**

In `_share`, delete the `if n < MIN_SAMPLES` block. `test_a_share_of_nothing_is_suppressed_not_a_division_by_zero` fails with `ZeroDivisionError`. Restore it.

- [ ] **Step 6: Lint, typecheck, commit**

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy app tests
git add app/metrics/service.py tests/test_metrics_service.py
git commit -m "feat(api): compute all seven metrics with weekly trends

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 9: The endpoint

**Files:**
- Create: `api/app/routers/metrics.py`
- Modify: `api/app/routers/repositories.py` (rename `_authorized_repository` → `authorized_repository` and update its two callers in that file)
- Modify: `api/app/main.py`
- Test: `api/tests/test_metrics_endpoint.py`

**Interfaces:**
- Consumes: `compute_all`, `MetricResult`, `METRIC_KEYS` (Task 8); `Window`, `WindowError` (Task 1); `bot_logins` (Task 2); `authorized_repository(repository_id, user_session, db, http) -> tuple[Repository, str]`.
- Produces: `GET /api/repositories/{repository_id}/metrics?since=&until=`, returning JSON:

```json
{
  "repository_id": 1, "owner": "pydantic", "name": "pydantic",
  "since": "2026-06-02T00:00:00+00:00", "until": "2026-08-31T00:00:00+00:00",
  "last_synced_at": "2026-08-31T10:00:00+00:00",
  "metrics": [
    {
      "key": "cycle_time", "unit": "seconds",
      "summary": {"n": 100, "median": 86400.0, "p75": 300000.0, "suppressed": false},
      "weekly": [{"week": "2026-06-01", "n": 7, "median": 1.0, "p75": 2.0, "suppressed": false}],
      "counts": {"closed_unmerged": 3, "bot_authored": 2},
      "by_reviewer": null,
      "share": null
    }
  ]
}
```

`by_reviewer` items are `{"login", "n", "median", "p75", "suppressed"}`. `share` is `{"n", "value", "suppressed"}`. Samples are **not** returned; they exist for the golden file.

- [ ] **Step 1: Write the failing tests**

`api/tests/test_metrics_endpoint.py`:

```python
"""GET /api/repositories/{id}/metrics: access, validation, and shape."""

from datetime import UTC, datetime, timedelta

import httpx
import respx
from sqlalchemy.ext.asyncio import AsyncSession

from app.crypto import encrypt_token
from app.models import GithubActor, Repository, User
from tests.metrics_factory import Builder
from tests.test_repositories import TOKEN, limits, mock_sign_in, repo_payload, sign_in


async def _signed_in_with_repo(client: httpx.AsyncClient) -> int:
    mock_sign_in()
    await sign_in(client)
    respx.get("https://api.github.com/repos/encode/httpx").mock(
        return_value=httpx.Response(200, json=repo_payload(), headers=limits())
    )
    created = await client.post("/api/repositories", json={"owner": "encode", "name": "httpx"})
    return int(created.json()["id"])


async def test_metrics_require_a_session(client: httpx.AsyncClient) -> None:
    assert (await client.get("/api/repositories/1/metrics")).status_code == 401


@respx.mock
async def test_an_unknown_repository_is_a_404(client: httpx.AsyncClient) -> None:
    await _signed_in_with_repo(client)
    assert (await client.get("/api/repositories/999999/metrics")).status_code == 404


@respx.mock
async def test_someone_elses_repository_is_a_404_not_a_403(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    await _signed_in_with_repo(client)
    other = GithubActor(github_node_id="U_other", login="someone-else")
    db_session.add(other)
    await db_session.flush()
    db_session.add(User(github_actor_id=other.id, access_token_encrypted=encrypt_token(TOKEN)))
    theirs = Repository(github_node_id="R_theirs", owner="them", name="hidden")
    db_session.add(theirs)
    await db_session.flush()
    respx.get("https://api.github.com/repos/them/hidden").mock(
        return_value=httpx.Response(404, json={"message": "Not Found"})
    )

    assert (await client.get(f"/api/repositories/{theirs.id}/metrics")).status_code == 404


@respx.mock
async def test_bad_windows_are_a_422(client: httpx.AsyncClient) -> None:
    repo_id = await _signed_in_with_repo(client)
    same = "2026-08-01T00:00:00Z"
    for params in (
        {"since": same, "until": same},
        {"since": "2026-08-02T00:00:00Z", "until": "2026-08-01T00:00:00Z"},
        {"since": "2020-01-01T00:00:00Z", "until": "2026-08-01T00:00:00Z"},
        {"since": "not-a-date"},
    ):
        response = await client.get(f"/api/repositories/{repo_id}/metrics", params=params)
        assert response.status_code == 422, params


@respx.mock
async def test_a_never_synced_repository_answers_with_seven_suppressed_metrics(
    client: httpx.AsyncClient,
) -> None:
    repo_id = await _signed_in_with_repo(client)
    body = (await client.get(f"/api/repositories/{repo_id}/metrics")).json()

    assert body["owner"] == "encode" and body["name"] == "httpx"
    assert body["last_synced_at"] is None
    assert [m["key"] for m in body["metrics"]] == [
        "cycle_time",
        "time_to_first_review",
        "review_turnaround",
        "pr_size",
        "commit_frequency",
        "issue_lead_time",
        "review_participation",
    ]
    for metric in body["metrics"]:
        assert metric["summary"] == {"n": 0, "median": None, "p75": None, "suppressed": True}
    participation = body["metrics"][-1]
    assert participation["share"] == {"n": 0, "value": None, "suppressed": True}


@respx.mock
async def test_numbers_come_back_in_seconds_with_the_window_echoed(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    repo_id = await _signed_in_with_repo(client)
    repo = await db_session.get(Repository, repo_id)
    assert repo is not None
    b = Builder(db_session)
    alice = await b.actor("alice")
    merged = datetime(2026, 8, 20, 12, tzinfo=UTC)
    for n in range(1, 6):
        await b.pr(repo, n, author=alice, created=merged - timedelta(hours=n), merged=merged)

    body = (
        await client.get(
            f"/api/repositories/{repo_id}/metrics",
            # Naive: read as UTC.
            params={"since": "2026-08-01T00:00:00", "until": "2026-08-31T00:00:00"},
        )
    ).json()

    assert body["since"] == "2026-08-01T00:00:00Z"
    cycle = body["metrics"][0]
    assert cycle["unit"] == "seconds"
    assert cycle["summary"] == {"n": 5, "median": 3 * 3600.0, "p75": 4 * 3600.0, "suppressed": False}
    assert [w["week"] for w in cycle["weekly"]][:2] == ["2026-07-27", "2026-08-03"]
```

The `since` assertion depends on how pydantic serializes an aware UTC datetime. If it renders `+00:00` rather than `Z`, change the assertion to whatever the serializer produces. Either form identifies UTC; what matters is that the naive input came back as UTC.

- [ ] **Step 2: Run them and watch them fail**

Run: `uv run pytest tests/test_metrics_endpoint.py -q`
Expected: 404s and failures, because the route doesn't exist.

- [ ] **Step 3: Rename the shared access helper**

In `api/app/routers/repositories.py`, rename `_authorized_repository` to `authorized_repository`, including the two call sites in `trigger_sync` and `list_syncs`. Leave its docstring unchanged; it already says every data endpoint goes through it.

- [ ] **Step 4: Implement the router**

`api/app/routers/metrics.py`:

```python
"""Delivery metrics for one repository.

One call returns all seven, because the page shows all seven and seven round
trips would each pay for the access check. The window is validated before the
access check runs: a malformed request is the caller's error whichever
repository it names, and answering it first leaks nothing.
"""

from datetime import date, datetime
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import RequiredSession
from app.db import get_session
from app.github.deps import get_http
from app.metrics.bots import bot_logins
from app.metrics.service import MetricResult, compute_all
from app.metrics.stats import Summary
from app.metrics.window import Window, WindowError
from app.routers.repositories import authorized_repository

router = APIRouter(prefix="/api/repositories", tags=["metrics"])


class SummaryOut(BaseModel):
    n: int
    median: float | None
    p75: float | None
    suppressed: bool

    @classmethod
    def of(cls, s: Summary) -> SummaryOut:
        return cls(n=s.n, median=s.median, p75=s.p75, suppressed=s.suppressed)


class WeekOut(SummaryOut):
    week: date


class ReviewerOut(SummaryOut):
    login: str


class ShareOut(BaseModel):
    n: int
    value: float | None
    suppressed: bool


class MetricOut(BaseModel):
    key: str
    unit: str
    summary: SummaryOut
    weekly: list[WeekOut]
    counts: dict[str, int]
    by_reviewer: list[ReviewerOut] | None
    share: ShareOut | None

    @classmethod
    def of(cls, r: MetricResult) -> MetricOut:
        return cls(
            key=r.key,
            unit=r.unit,
            summary=SummaryOut.of(r.summary),
            weekly=[WeekOut(week=w.week, **SummaryOut.of(w.summary).model_dump()) for w in r.weekly],
            counts=r.counts,
            by_reviewer=(
                [
                    ReviewerOut(login=g.name, **SummaryOut.of(g.summary).model_dump())
                    for g in r.by_reviewer
                ]
                if r.by_reviewer is not None
                else None
            ),
            share=(
                ShareOut(n=r.share.n, value=r.share.value, suppressed=r.share.suppressed)
                if r.share is not None
                else None
            ),
        )


class MetricsReportOut(BaseModel):
    repository_id: int
    owner: str
    name: str
    since: datetime
    until: datetime
    last_synced_at: datetime | None
    metrics: list[MetricOut]


@router.get("/{repository_id}/metrics", response_model=MetricsReportOut)
async def get_metrics(
    repository_id: int,
    user_session: RequiredSession,
    db: Annotated[AsyncSession, Depends(get_session)],
    http: Annotated[httpx.AsyncClient, Depends(get_http)],
    since: datetime | None = None,
    until: datetime | None = None,
) -> MetricsReportOut:
    try:
        window = Window.build(since, until)
    except WindowError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc

    repository, _ = await authorized_repository(repository_id, user_session, db, http)
    results = await compute_all(db, repository.id, window, bot_logins())
    return MetricsReportOut(
        repository_id=repository.id,
        owner=repository.owner,
        name=repository.name,
        since=window.since,
        until=window.until,
        last_synced_at=repository.last_synced_at,
        metrics=[MetricOut.of(r) for r in results],
    )
```

If `status.HTTP_422_UNPROCESSABLE_CONTENT` doesn't exist in the installed Starlette, use `status.HTTP_422_UNPROCESSABLE_ENTITY`. Check with `uv run python -c "from fastapi import status; print(hasattr(status,'HTTP_422_UNPROCESSABLE_CONTENT'))"`.

In `api/app/main.py`, change the import to `from app.routers import auth, health, me, metrics, repositories` and add `app.include_router(metrics.router)` after `app.include_router(repositories.router)`.

- [ ] **Step 5: Run the tests**

Run: `uv run pytest tests/test_metrics_endpoint.py tests/test_repositories.py -q`
Expected: all pass.

- [ ] **Step 6: Sabotage check**

Replace `authorized_repository(...)` with `await db.get(Repository, repository_id)` (skipping the access check, and importing `Repository` temporarily). `test_someone_elses_repository_is_a_404_not_a_403` must fail. Restore it.

- [ ] **Step 7: Full suite, lint, typecheck, commit**

```bash
uv run pytest -q && uv run ruff check . && uv run ruff format --check . && uv run mypy app tests
git add app/routers/metrics.py app/routers/repositories.py app/main.py tests/test_metrics_endpoint.py
git commit -m "feat(api): serve all seven metrics from one endpoint

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 10: The golden file over the recorded repository

**Files:**
- Create: `api/tests/golden_support.py`, `api/tests/test_metrics_golden.py`, `api/scripts/update_golden.py`
- Create (generated): `api/tests/golden/pydantic-metrics.json`

**Interfaces:**
- Consumes: `ingest_bundle`, `load_bundle` (Task 3); `compute_all` (Task 8); `Window` (Task 1).
- Produces:
  - `GOLDEN_PATH`
  - `GOLDEN_WINDOW = Window(since=2026-06-02T00:00Z, until=2026-08-31T00:00Z)`
  - `GOLDEN_LOGINS = frozenset({"pre-commit-ci", "codecov"})`
  - `async def build_golden(session: AsyncSession) -> dict[str, Any]`

- [ ] **Step 1: Write the support module and the test**

`api/tests/golden_support.py`:

```python
"""The golden metrics for the recorded pydantic/pydantic slice.

Fixed window and fixed bot list, so the file changes only when a formula does.
It stores *samples* (which items were counted, and their values) as well as
summaries: a percentile can come out right by accident, a list of PR numbers
cannot.
"""

import pathlib
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.fixture_replay import ingest_bundle, load_bundle
from app.metrics.service import compute_all
from app.metrics.window import Window

GOLDEN_PATH = pathlib.Path(__file__).parent / "golden/pydantic-metrics.json"
GOLDEN_WINDOW = Window(
    since=datetime(2026, 6, 2, tzinfo=UTC), until=datetime(2026, 8, 31, tzinfo=UTC)
)
GOLDEN_LOGINS = frozenset({"pre-commit-ci", "codecov"})


def _summary(s: Any) -> dict[str, Any]:
    return {"n": s.n, "median": s.median, "p75": s.p75, "suppressed": s.suppressed}


async def build_golden(session: AsyncSession) -> dict[str, Any]:
    repository, _ = await ingest_bundle(session, load_bundle(), added_by=None)
    results = await compute_all(session, repository.id, GOLDEN_WINDOW, GOLDEN_LOGINS)
    return {
        "window": {
            "since": GOLDEN_WINDOW.since.isoformat(),
            "until": GOLDEN_WINDOW.until.isoformat(),
        },
        "bot_logins": sorted(GOLDEN_LOGINS),
        "metrics": {
            r.key: {
                "summary": _summary(r.summary),
                "counts": dict(sorted(r.counts.items())),
                "share": (
                    {"n": r.share.n, "value": r.share.value, "suppressed": r.share.suppressed}
                    if r.share
                    else None
                ),
                "samples": [
                    {"key": s.key, "at": s.at.isoformat(), "value": s.value} for s in r.samples
                ],
            }
            for r in results
        },
    }
```

`api/tests/test_metrics_golden.py`:

```python
"""Every metric over the recorded repository, against a reviewed golden file.

The golden file is regenerated only by `scripts/update_golden.py`, never by
this test. A golden file that writes itself proves nothing.
"""

import json

from sqlalchemy.ext.asyncio import AsyncSession

from tests.golden_support import GOLDEN_PATH, build_golden


async def test_metrics_over_the_recording_match_the_golden_file(
    db_session: AsyncSession,
) -> None:
    expected = json.loads(GOLDEN_PATH.read_text())
    actual = json.loads(json.dumps(await build_golden(db_session)))
    for key, metric in expected["metrics"].items():
        assert actual["metrics"][key]["samples"] == metric["samples"], key
        assert actual["metrics"][key]["counts"] == metric["counts"], key
        assert actual["metrics"][key]["summary"] == metric["summary"], key
        assert actual["metrics"][key]["share"] == metric["share"], key
    assert actual == expected
```

`api/scripts/update_golden.py`:

```python
"""Regenerate tests/golden/pydantic-metrics.json.

    cd api && uv run python scripts/update_golden.py

Runs inside a transaction against TEST_DATABASE_URL and rolls it back, so it
leaves no rows behind. Review the diff before committing it: a changed golden
file means a formula changed, and the diff is the evidence of what moved.
"""

import asyncio
import json
import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from tests.golden_support import GOLDEN_PATH, build_golden


async def main() -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        sys.exit("set TEST_DATABASE_URL (source .env first)")
    engine = create_async_engine(url)
    async with engine.connect() as connection:
        transaction = await connection.begin()
        session = AsyncSession(bind=connection, join_transaction_mode="create_savepoint")
        try:
            golden = await build_golden(session)
        finally:
            await session.close()
            await transaction.rollback()
    await engine.dispose()

    GOLDEN_PATH.parent.mkdir(exist_ok=True)
    GOLDEN_PATH.write_text(json.dumps(golden, indent=2, sort_keys=False) + "\n")
    summary = {k: v["summary"]["n"] for k, v in golden["metrics"].items()}
    print(f"wrote {GOLDEN_PATH}")
    print(f"  n per metric: {summary}")


asyncio.run(main())
```

- [ ] **Step 2: Run the test and watch it fail**

Run: `uv run pytest tests/test_metrics_golden.py -q`
Expected: `FileNotFoundError` for `golden/pydantic-metrics.json`.

- [ ] **Step 3: Generate the golden file**

Run: `uv run python scripts/update_golden.py`
Expected: the n-per-metric line shows `cycle_time` close to 100 (the fixture has 100 merged PRs in the window, minus any bot-authored ones), and `issue_lead_time` close to 22 (completed issues). `counts.closed_duplicate` for issues is 4 and `closed_not_planned` is 2. If the numbers are far from these, stop and find out why before going on.

- [ ] **Step 4: Spot-check against github.com before committing**

Pick **three samples per metric** from the golden file and check each by hand with `gh api`. The repo is `pydantic/pydantic`. Useful commands:

```bash
# cycle time / size: created, merged, additions, deletions
gh api repos/pydantic/pydantic/pulls/NUMBER --jq '{created_at, merged_at, additions, deletions}'
# when it was marked ready (cycle time and first review start here if present)
gh api repos/pydantic/pydantic/issues/NUMBER/timeline --paginate \
  --jq '.[] | select(.event=="ready_for_review" or .event=="review_requested") | {event, created_at, requested_reviewer: .requested_reviewer.login}'
# reviews: who and when
gh api repos/pydantic/pydantic/pulls/NUMBER/reviews --jq '.[] | {user: .user.login, type: .user.type, submitted_at, state}'
# issue lead time
gh api repos/pydantic/pydantic/issues/NUMBER --jq '{created_at, closed_at, state_reason}'
# commit frequency: commits by one author in one week
gh api "repos/pydantic/pydantic/commits?author=LOGIN&since=WEEK_MONDAY&until=NEXT_MONDAY" --jq 'length'
```

For each check, compute the expected value by hand (seconds = difference of the two timestamps) and compare it with the golden value. Commit frequency can legitimately differ from GitHub's `author=` filter, because the recording holds only 100 commits. If so, count within the recording instead and note that. Write the 21 checks (metric, item, golden value, github value, match?) into a scratch list; Task 11 puts them in `docs/test-plan.md`. **Any mismatch is a bug to fix before committing the golden file.**

- [ ] **Step 5: Run the test**

Run: `uv run pytest tests/test_metrics_golden.py -q`
Expected: pass.

- [ ] **Step 6: Sabotage check**

Remove `or_(Commit.author_id.is_(None), is_human(author, logins))` from `commit_frequency`. The golden test must fail on `commit_frequency`: the recording has **9 bot commits** (dependabot and friends, linked to Bot-typed accounts) and **0 merge commits**, so a merge-commit sabotage would *not* go red here. That one is pinned by the hand-built test in Task 7. Restore it.

- [ ] **Step 7: Lint, typecheck, commit**

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy app tests
git add tests/golden_support.py tests/test_metrics_golden.py tests/golden/pydantic-metrics.json scripts/update_golden.py
git commit -m "test(api): pin every metric over the recorded repository

Spot-checked three samples per metric against github.com before committing.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 11: Documentation — metrics reference, ADR 0011, test plan

**Files:**
- Rewrite: `docs/metrics.md`
- Create: `docs/adr/0011-samples-in-sql-summaries-in-python.md`
- Modify: `docs/test-plan.md`

- [ ] **Step 1: Rewrite `docs/metrics.md`**

Replace the opening blockquote and the table with the content below. Keep the existing "What ingestion fixes, and what it leaves open (Phase 2)" section unchanged at the end.

```markdown
# Metrics

Every metric is reported as a **median and p75**, never a mean: cycle time
distributions are heavily right-skewed and one stale pull request makes a mean
meaningless. Percentiles use linear interpolation, the definition of Postgres
`percentile_cont` (checked by `test_percentile_matches_postgres_percentile_cont`).
Every figure carries its sample size `n`, and any figure from fewer than five
items is `null` with `suppressed: true` -- the summary, each weekly bucket, and
each per-reviewer row alike.

Served by `GET /api/repositories/{id}/metrics?since=&until=`. The window is
`[since, until)` on each metric's **closing event**, defaulting to the last 90
days; it may not be empty or longer than two years (422). Naive datetimes are
read as UTC. Weeks are ISO weeks (Monday) in UTC. Durations are seconds.

## Who counts

- **Bots** are excluded everywhere people are counted: `github_actors.is_bot`,
  plus `BOT_LOGINS` (default `pre-commit-ci,codecov`) for bots GitHub types as
  users. Unlinked commits from `…[bot]@users.noreply.github.com` are bots too.
- **Pull requests and issues authored by a bot** leave every PR/issue metric and
  are counted as `bot_authored`. A **deleted author** is kept.
- A **qualifying review** is submitted, by a known human who is not the PR's
  author, in any state (a COMMENTED review is a response). A review whose
  reviewer account was deleted is excluded: we cannot show it was not the
  author or a bot.

## The seven

| Metric | Formula | Closing event | Excluded, and counted as | Tests |
|---|---|---|---|---|
| PR cycle time | `merged_at − coalesce(ready_for_review_at, created_at)` | `merged_at` | closed unmerged → `closed_unmerged`; bot-authored → `bot_authored` | `test_metrics_pr.py` |
| Time to first review | first qualifying review − `coalesce(ready_for_review_at, created_at)`, clamped at 0 | first qualifying review | merged with none → `merged_unreviewed`; open, not draft, none yet → `awaiting_first_review` | `test_metrics_first_review.py` |
| Review turnaround | per (request, reviewer): answering review − `requested_at` | the answering review | team requests → `team_requests`; unanswered on open PRs → `outstanding`; withdrawn and superseded requests are dropped | `test_metrics_turnaround.py` |
| PR size | `additions + deletions`, all files | `merged_at` | unknown size → `size_unknown` | `test_metrics_pr.py` |
| Commit frequency | commits per author per ISO week, default branch, merges excluded | `authored_at` | no account and no email → `unattributed` | `test_metrics_other.py` |
| Issue lead time | `closed_at − created_at`, closed as `completed` (or null) | `closed_at` | every other reason → `closed_<reason>` (`closed_not_planned`, `closed_duplicate`, …); still open → `open` | `test_metrics_other.py` |
| Review participation | (a) distinct qualifying reviewers per merged PR, zeros included; (b) share of merged PRs with ≥ 1 | `merged_at` | bot-authored → `bot_authored` | `test_metrics_pr.py`, `test_metrics_service.py` |

**Which review answers which request.** A request's answer is the reviewer's
first review at or after the request, and before that reviewer's next request
on the same PR. A re-request starts a new clock. A request removed at or before
its answer is dropped, and so is one superseded by a later request before
anyone answered it. Turnaround is also reported per reviewer, busiest first.

**Commit identity** is the linked account, else the lower-cased email.
Co-author trailers and aliasing between someone's emails are not handled.
Commit messages aren't stored.

**What is measured imperfectly, on purpose:**
- Only the first `ready_for_review` event is stored, so a PR re-drafted later
  keeps its second draft period in cycle time.
- Issue lead time uses the final `closed_at`; reopen history is not stored.
- PR size counts every file, lockfiles and generated code included; ignoring
  them needs per-file data (Phase 4 candidate).

## Golden file

`api/tests/golden/pydantic-metrics.json` pins every sample and summary over the
recorded pydantic/pydantic slice, window 2026-06-02 → 2026-08-31. Regenerate it
with `cd api && uv run python scripts/update_golden.py` and review the diff:
a changed golden file means a formula changed.
```

- [ ] **Step 2: Write ADR 0011**

`docs/adr/0011-samples-in-sql-summaries-in-python.md`:

```markdown
# 0011. Samples in SQL, summaries in Python; median/p75 with n ≥ 5

Date: 2026-10-07
Status: Accepted

## Context

Phase 3 computes seven metrics, each as an overall figure, a weekly trend, and
(for review turnaround) a per-reviewer breakdown: dozens of percentiles per page.
Postgres can compute them directly with `percentile_cont`. The repositories in
scope hold thousands of items, not millions. The edge-case rules -- self-reviews,
bots, re-requested reviews, draft periods, issues closed as duplicate -- are
where these metrics go wrong, and a wrong rule can still produce a plausible
median.

## Decision

Each metric's SQL returns **one row per counted item** (a pull request, a
request/review pair, an author-week) with its value and closing timestamp.
Python summarises: one `percentile` (linear interpolation, matching
`percentile_cont`, checked against it by a test) and one `summarize` that
suppresses anything under five items. The weekly trend and the per-reviewer rows
are the same `summarize` over subsets. Review turnaround's request/review
pairing is pure Python, because its rules are the hard part and they are
testable without a database that way.

Medians and p75s only, never means: these distributions are right-skewed, and
one PR left open for a year moves a mean further than a month of normal work.

## Alternatives Considered

- **Percentiles in SQL** (`percentile_cont` per metric, grouped by week). Fewer
  rows over the wire, but fourteen-plus percentile expressions to keep in step,
  and a test could assert only the final number, not which items produced it.
- **Means with a caveat.** Rejected: see above, and a caveat on a dashboard
  tile is not read.
- **No suppression; show n beside every number.** Rejected: a median of two is
  displayed with the same weight as a median of two hundred.

## Consequences

The golden file can pin which items were counted, which is where bugs hide.
Fetching samples costs memory proportional to the item count; acceptable for
the repositories in scope, revisit for the Phase 5 large-repository target
(astral-sh/ruff). Metrics are recomputed per request; caching is deferred until
measured to be needed.
```

- [ ] **Step 3: Add the Phase 3 section to `docs/test-plan.md`**

Append after the Phase 2 section. Fill the sabotage table with the results you wrote down in Tasks 1, 2 and 4–10, and the spot-check table with the 21 checks from Task 10.

```markdown
## Phase 3

| Level | Tests | Notes |
|---|---|---|
| Unit | `test_metrics_stats.py` | Percentile vs Postgres `percentile_cont`; n=4 suppressed, n=5 not; window validation; UTC weeks |
| Unit | `test_metrics_turnaround.py` | Request/review pairing: re-request, superseded, removed before/after answer, outstanding |
| Integration | `test_metrics_bots.py`, `test_metrics_pr.py`, `test_metrics_first_review.py`, `test_metrics_other.py` | One hand-built dataset per edge rule, expected values worked out in the test |
| Integration | `test_metrics_service.py` | Weekly buckets, shares, per-reviewer, a never-synced repository |
| HTTP | `test_metrics_endpoint.py` | 401, 404 (unknown and someone else's), 422 windows, response shape |
| Golden | `test_metrics_golden.py` | Every sample and summary over the recorded pydantic slice |
| Component | `web/src/components/MetricsView.test.tsx`, `web/src/lib/metrics.test.ts` | Tile formatting, suppressed state, chart gaps |

### Guards verified by sabotage

| Guard | Test that goes red when it is removed |
|---|---|
| n < 5 suppression | `test_four_items_are_suppressed_and_five_are_not` |
| Naive datetime → UTC | `test_naive_datetimes_are_read_as_utc_and_offsets_normalised` |
| BOT_LOGINS applied | `test_typed_bots_and_listed_logins_are_not_human` |
| Clock starts at ready_for_review | `test_cycle_time_starts_at_ready_for_review_when_there_is_one` |
| Bot-authored PRs excluded | `test_bot_authored_prs_are_excluded_and_counted` |
| Self-review excluded | `test_participation_counts_distinct_people_and_keeps_zero` |
| Window end exclusive | `test_window_is_inclusive_at_since_and_exclusive_at_until` |
| Review-while-draft clamps to 0 | `test_a_review_while_draft_clamps_to_zero` |
| Drafts not "awaiting review" | `test_open_prs_waiting_on_a_first_review_are_counted` |
| Deleted reviewer excluded | `test_deleted_accounts_neither_crash_nor_count_as_self_review` |
| Re-request starts a new clock | `test_a_re_request_starts_a_new_clock`, `test_an_unanswered_request_is_superseded_by_the_next_one` |
| Removed request excluded | `test_a_request_removed_before_any_review_is_excluded` |
| Bot reviewers excluded from turnaround | `test_turnaround_from_the_database` |
| Merge commits excluded | `test_commits_per_author_per_week_skipping_merges` (the recording has none, so the golden file cannot pin this) |
| Bot commits excluded | `test_bot_commits_are_excluded_linked_or_not`, golden (9 bot commits in the recording) |
| Unlinked bot commits excluded | `test_bot_commits_are_excluded_linked_or_not` |
| Only completed issues | `test_lead_time_counts_completed_issues_only` |
| Share of nothing suppressed | `test_a_share_of_nothing_is_suppressed_not_a_division_by_zero` |
| Access check on metrics | `test_someone_elses_repository_is_a_404_not_a_403` |

(Edit the right-hand column to match what actually went red, and record any
guard that was not separable, with the reason.)

### Golden file spot-checks against github.com

| Metric | Item | Golden | GitHub | Match |
|---|---|---|---|---|
| (21 rows, three per metric, from Task 10 Step 4) | | | | |

### Still not tested, deliberately

- Per-file PR size (ignored globs): not ingested; the metric says "all files".
- Co-author trailers and email aliasing: commit messages are not stored.
- Metric performance on a large repository: measured in Phase 5 against astral-sh/ruff.
```

Replace the placeholder spot-check row with the 21 real rows. Leave no placeholder row in the committed file.

- [ ] **Step 4: Commit**

```bash
git add docs/metrics.md docs/adr/0011-samples-in-sql-summaries-in-python.md docs/test-plan.md
git commit -m "docs: metrics reference, ADR 0011, and the phase 3 test plan

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 12: Web — types, fetch, and formatting

**Files:**
- Modify: `web/src/lib/api.ts`, `web/src/lib/time.ts`, `web/src/lib/time.test.ts`
- Create: `web/src/lib/metrics.ts`, `web/src/lib/metrics.test.ts`, `web/src/hooks/useMetrics.ts`

**Interfaces:**
- Consumes: the JSON shape from Task 9.
- Produces:
  - `api.ts` types: `MetricKey`, `MetricUnit`, `Summary`, `WeekSummary`, `ReviewerSummary`, `Share`, `Metric`, `MetricsReport`. Also `fetchMetrics(id: number, days: number, now?: Date): Promise<MetricsReport>`
  - `time.ts`: `formatDuration(seconds: number): string`
  - `metrics.ts`: `METRIC_LABELS: Record<MetricKey, {title: string; description: string}>`, `COUNT_LABELS: Record<string, string>`, `countLabel(key: string): string`, `formatValue(unit: MetricUnit, value: number): string`, `toChartPoints(weekly: WeekSummary[]): {week: string; median: number | null}[]`, `WINDOW_CHOICES = [30, 90, 180] as const`
  - `useMetrics(id: number, days: number)`

- [ ] **Step 1: Write the failing tests**

Append to `web/src/lib/time.test.ts` (and add `formatDuration` to its import):

```ts
describe('formatDuration', () => {
  it.each([
    [20, '<1 min'],
    [45 * 60, '45 min'],
    [3.2 * 3600, '3.2 h'],
    [4.1 * 86400, '4.1 d'],
    [0, '<1 min'],
  ])('renders %s seconds as %s', (seconds, expected) => {
    expect(formatDuration(seconds)).toBe(expected)
  })
})
```

`web/src/lib/metrics.test.ts`:

```ts
import { describe, expect, it } from 'vitest'

import { countLabel, formatValue, toChartPoints } from './metrics'

describe('formatValue', () => {
  it('formats each unit for a tile', () => {
    expect(formatValue('seconds', 7200)).toBe('2.0 h')
    expect(formatValue('lines', 1234.4)).toBe('1,234 lines')
    expect(formatValue('commits', 2.5)).toBe('2.5 / week')
    expect(formatValue('reviewers', 1)).toBe('1.0 reviewers')
  })
})

describe('toChartPoints', () => {
  it('draws suppressed weeks as gaps, not zeros', () => {
    const points = toChartPoints([
      { week: '2026-08-03', n: 6, median: 10, p75: 20, suppressed: false },
      { week: '2026-08-10', n: 2, median: null, p75: null, suppressed: true },
    ])
    expect(points).toEqual([
      { week: '2026-08-03', median: 10 },
      { week: '2026-08-10', median: null },
    ])
  })
})

describe('countLabel', () => {
  it('names known counts and falls back for closed reasons it has not seen', () => {
    expect(countLabel('closed_unmerged')).toBe('closed without merging')
    expect(countLabel('closed_duplicate')).toBe('closed as duplicate')
    expect(countLabel('closed_something_new')).toBe('closed as something new')
  })
})
```

- [ ] **Step 2: Run them and watch them fail**

Run: `pnpm test src/lib`
Expected: failures for the missing `formatDuration` and the missing `./metrics` module.

- [ ] **Step 3: Implement**

Append to `web/src/lib/time.ts`:

```ts
/**
 * A duration from the metrics API (always seconds) in the largest sensible unit.
 *
 * One decimal for hours and days: "3.2 h" and "4.1 d" are what a reader compares
 * at a glance, and more precision than that is false confidence in a median.
 */
export function formatDuration(seconds: number): string {
  if (seconds < 60) return '<1 min'
  if (seconds < 3600) return `${Math.round(seconds / 60)} min`
  if (seconds < 86400) return `${(seconds / 3600).toFixed(1)} h`
  return `${(seconds / 86400).toFixed(1)} d`
}
```

Append to `web/src/lib/api.ts`:

```ts
export type MetricKey =
  | 'cycle_time'
  | 'time_to_first_review'
  | 'review_turnaround'
  | 'pr_size'
  | 'commit_frequency'
  | 'issue_lead_time'
  | 'review_participation'

export type MetricUnit = 'seconds' | 'lines' | 'commits' | 'reviewers'

export interface Summary {
  n: number
  median: number | null
  p75: number | null
  suppressed: boolean
}

export interface WeekSummary extends Summary {
  week: string
}

export interface ReviewerSummary extends Summary {
  login: string
}

export interface Share {
  n: number
  value: number | null
  suppressed: boolean
}

export interface Metric {
  key: MetricKey
  unit: MetricUnit
  summary: Summary
  weekly: WeekSummary[]
  counts: Record<string, number>
  by_reviewer: ReviewerSummary[] | null
  share: Share | null
}

export interface MetricsReport {
  repository_id: number
  owner: string
  name: string
  since: string
  until: string
  last_synced_at: string | null
  metrics: Metric[]
}

/** The last `days` days, ending now. The server echoes the window it used. */
export async function fetchMetrics(
  id: number,
  days: number,
  now: Date = new Date()
): Promise<MetricsReport> {
  const since = new Date(now.getTime() - days * 86400_000).toISOString()
  const url = new URL(`/api/repositories/${id}/metrics`, API_BASE_URL)
  url.searchParams.set('since', since)
  const response = await fetch(url.toString(), { credentials: 'include' })
  return json<MetricsReport>(response, 'Could not load metrics')
}
```

`web/src/lib/metrics.ts`:

```ts
import type { MetricKey, MetricUnit, WeekSummary } from './api'
import { formatDuration } from './time'

export const WINDOW_CHOICES = [30, 90, 180] as const

export const METRIC_LABELS: Record<MetricKey, { title: string; description: string }> = {
  cycle_time: {
    title: 'PR cycle time',
    description: 'Ready for review to merged, for merged pull requests.',
  },
  time_to_first_review: {
    title: 'Time to first review',
    description: 'Ready for review to the first review by someone other than the author.',
  },
  review_turnaround: {
    title: 'Review turnaround',
    description: 'From a reviewer being asked to that reviewer answering.',
  },
  pr_size: {
    title: 'PR size',
    description: 'Lines added plus deleted, all files, for merged pull requests.',
  },
  commit_frequency: {
    title: 'Commit frequency',
    description: 'Commits per active author per week on the default branch, merges excluded.',
  },
  issue_lead_time: {
    title: 'Issue lead time',
    description: 'Opened to closed, for issues closed as completed.',
  },
  review_participation: {
    title: 'Review participation',
    description: 'Distinct reviewers per merged pull request.',
  },
}

export const COUNT_LABELS: Record<string, string> = {
  closed_unmerged: 'closed without merging',
  bot_authored: 'opened by bots (excluded)',
  merged_unreviewed: 'merged with no review',
  awaiting_first_review: 'open and waiting for a first review',
  outstanding: 'review requests still unanswered',
  team_requests: 'team review requests (excluded)',
  size_unknown: 'size unknown',
  unattributed: 'commits with no author',
  open: 'still open',
  closed_not_planned: 'closed as not planned',
  closed_duplicate: 'closed as duplicate',
}

export function countLabel(key: string): string {
  const known = COUNT_LABELS[key] // tsconfig has noUncheckedIndexedAccess: may be undefined
  if (known !== undefined) return known
  if (key.startsWith('closed_')) return `closed as ${key.slice('closed_'.length).replace(/_/g, ' ')}`
  return key.replace(/_/g, ' ')
}

export function formatValue(unit: MetricUnit, value: number): string {
  switch (unit) {
    case 'seconds':
      return formatDuration(value)
    case 'lines':
      return `${Math.round(value).toLocaleString('en-US')} lines`
    case 'commits':
      return `${value.toFixed(1)} / week`
    case 'reviewers':
      return `${value.toFixed(1)} reviewers`
  }
}

/** Suppressed weeks become null so the line breaks there instead of dropping to zero. */
export function toChartPoints(weekly: WeekSummary[]): { week: string; median: number | null }[] {
  return weekly.map((w) => ({ week: w.week, median: w.suppressed ? null : w.median }))
}
```

`web/src/hooks/useMetrics.ts`:

```ts
import { useQuery } from '@tanstack/react-query'

import { fetchMetrics } from '../lib/api'

export function useMetrics(id: number, days: number) {
  return useQuery({
    queryKey: ['metrics', id, days],
    queryFn: () => fetchMetrics(id, days),
    retry: false,
  })
}
```

- [ ] **Step 4: Run the tests, typecheck, lint, format**

Run: `pnpm test && pnpm typecheck && pnpm lint && pnpm format:check`
Expected: all pass. If prettier complains, run `pnpm prettier --write src` and re-check.

- [ ] **Step 5: Commit**

```bash
git add src/lib src/hooks/useMetrics.ts
git commit -m "feat(web): add metrics types, fetching, and formatting

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 13: Web — the metrics view

**Files:**
- Create: `web/src/components/MetricCard.tsx`, `web/src/components/MetricsView.tsx`, `web/src/components/MetricsView.test.tsx`
- Modify: `web/src/App.tsx`, `web/src/components/RepositoryRow.tsx`, `web/src/test/render.tsx`

**Interfaces:**
- Consumes: everything from Task 12; `timeAgo`, `isStale` from `lib/time.ts`.
- Produces:
  - `MetricsView({ repositoryId }: { repositoryId: number })`
  - `MetricCard({ metric }: { metric: Metric })`
  - `mockApi({ metrics?: Response | (() => Response) })`
  - The `METRICS_REPORT` test constant

- [ ] **Step 1: Teach the test harness the metrics route**

In `web/src/test/render.tsx`, add `metrics?: Response | (() => Response)` to `RouteResponses`. Add this branch **before** the `/sync` branch, because `/metrics` URLs also contain `/api/repositories`:

```ts
    if (url.includes('/metrics')) {
      return pick(routes.metrics, new Response(JSON.stringify(METRICS_REPORT)))
    }
```

Append the constant:

```ts
const week = (w: string, n: number, median: number | null) => ({
  week: w,
  n,
  median,
  p75: median === null ? null : median * 2,
  suppressed: median === null,
})

const metric = (key: string, unit: string, median: number | null, n: number) => ({
  key,
  unit,
  summary: { n, median, p75: median === null ? null : median * 2, suppressed: median === null },
  weekly: [week('2026-08-17', 6, median), week('2026-08-24', 2, null)],
  counts: {} as Record<string, number>,
  by_reviewer: null as unknown,
  share: null as unknown,
})

export const METRICS_REPORT = {
  repository_id: 1,
  owner: 'pydantic',
  name: 'pydantic',
  since: '2026-06-02T00:00:00Z',
  until: '2026-08-31T00:00:00Z',
  last_synced_at: new Date(Date.now() - 3600_000).toISOString(),
  metrics: [
    { ...metric('cycle_time', 'seconds', 7200, 100), counts: { closed_unmerged: 3 } },
    metric('time_to_first_review', 'seconds', 1800, 90),
    {
      ...metric('review_turnaround', 'seconds', 3600, 40),
      by_reviewer: [
        { login: 'bob', n: 12, median: 3600, p75: 7200, suppressed: false },
        { login: 'carol', n: 2, median: null, p75: null, suppressed: true },
      ],
    },
    metric('pr_size', 'lines', 150, 100),
    metric('commit_frequency', 'commits', 3, 30),
    {
      ...metric('issue_lead_time', 'seconds', null, 3),
      counts: { closed_duplicate: 4 },
    },
    {
      ...metric('review_participation', 'reviewers', 1, 100),
      share: { n: 100, value: 0.62, suppressed: false },
    },
  ],
}
```

- [ ] **Step 2: Write the failing tests**

`web/src/components/MetricsView.test.tsx`:

```tsx
import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'

import App from '../App'
import { METRICS_REPORT, REPOSITORY, SIGNED_IN, mockApi, renderWithClient } from '../test/render'

const signedIn = () => new Response(JSON.stringify(SIGNED_IN))

afterEach(() => {
  vi.unstubAllGlobals()
  window.history.replaceState({}, '', '/')
})

function openMetrics() {
  window.history.replaceState({}, '', '/?repo=1')
}

describe('metrics view', () => {
  it('is reachable from the repository list', async () => {
    mockApi({ me: signedIn, repositories: new Response(JSON.stringify([REPOSITORY])) })
    renderWithClient(<App />)
    const link = await screen.findByRole('link', { name: /view metrics/i })
    expect(link).toHaveAttribute('href', '?repo=1')
  })

  it('shows seven cards with median, p75 and n', async () => {
    openMetrics()
    mockApi({ me: signedIn })
    renderWithClient(<App />)

    expect(await screen.findByRole('heading', { name: 'pydantic/pydantic' })).toBeInTheDocument()
    expect(screen.getAllByRole('article')).toHaveLength(7)
    const cycle = screen.getByRole('article', { name: /pr cycle time/i })
    expect(within(cycle).getByText('2.0 h')).toBeInTheDocument()
    expect(within(cycle).getByText(/p75 4\.0 h · n = 100/)).toBeInTheDocument()
    expect(within(cycle).getByText(/3 closed without merging/)).toBeInTheDocument()
  })

  it('says "not enough data" instead of a number when suppressed', async () => {
    openMetrics()
    mockApi({ me: signedIn })
    renderWithClient(<App />)

    const lead = await screen.findByRole('article', { name: /issue lead time/i })
    expect(within(lead).getByText('Not enough data (n = 3)')).toBeInTheDocument()
    expect(within(lead).getByText(/4 closed as duplicate/)).toBeInTheDocument()
  })

  it('shows the participation share and per-reviewer turnaround', async () => {
    openMetrics()
    mockApi({ me: signedIn })
    renderWithClient(<App />)

    const participation = await screen.findByRole('article', { name: /review participation/i })
    expect(within(participation).getByText(/62% of merged pull requests/)).toBeInTheDocument()
    const turnaround = screen.getByRole('article', { name: /review turnaround/i })
    expect(within(turnaround).getByText('bob')).toBeInTheDocument()
    expect(within(turnaround).getByText(/1 reviewer with fewer than 5 reviews/)).toBeInTheDocument()
  })

  it('asks for a different window when one is picked', async () => {
    openMetrics()
    const user = userEvent.setup()
    const { calls } = mockApi({ me: signedIn })
    renderWithClient(<App />)

    await screen.findByRole('heading', { name: 'pydantic/pydantic' })
    await user.click(screen.getByRole('button', { name: '30 days' }))

    expect(screen.getByRole('button', { name: '30 days' })).toHaveAttribute('aria-pressed', 'true')
    const metricCalls = calls.filter((c) => c.includes('/metrics'))
    expect(metricCalls.length).toBeGreaterThanOrEqual(2)
  })

  it('says plainly when the repository is not visible', async () => {
    openMetrics()
    mockApi({
      me: signedIn,
      metrics: () => new Response(JSON.stringify({ detail: 'Unknown repository' }), { status: 404 }),
    })
    renderWithClient(<App />)
    expect(await screen.findByRole('alert')).toHaveTextContent(/not found, or not visible to you/i)
  })
})
```

- [ ] **Step 3: Run them and watch them fail**

Run: `pnpm test src/components/MetricsView.test.tsx`
Expected: failures. There's no "View metrics" link and no metrics view.

- [ ] **Step 4: Implement the card**

`web/src/components/MetricCard.tsx`:

```tsx
import { Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'

import type { Metric } from '../lib/api'
import { METRIC_LABELS, countLabel, formatValue, toChartPoints } from '../lib/metrics'

/**
 * One metric: the figure, its spread and sample size, what was left out, and the trend.
 *
 * A suppressed figure is never drawn as a number, not even a greyed one -- a
 * greyed "2.1 h" still reads as 2.1 hours. Suppressed weeks are gaps in the
 * line, not zeros, for the same reason.
 */
export default function MetricCard({ metric }: { metric: Metric }) {
  const label = METRIC_LABELS[metric.key]
  const { summary } = metric
  const titleId = `metric-${metric.key}`
  const counts = Object.entries(metric.counts).filter(([, n]) => n > 0)
  const thinReviewers = metric.by_reviewer?.filter((r) => r.suppressed).length ?? 0

  return (
    <article
      aria-labelledby={titleId}
      className="flex flex-col gap-3 rounded-lg border border-slate-200 bg-white p-5"
    >
      <div>
        <h3 id={titleId} className="text-sm font-medium text-slate-900">
          {label.title}
        </h3>
        <p className="mt-0.5 text-xs text-slate-500">{label.description}</p>
      </div>

      {summary.suppressed || summary.median === null || summary.p75 === null ? (
        <p className="text-sm text-slate-600">Not enough data (n = {summary.n})</p>
      ) : (
        <div>
          <p className="text-2xl font-semibold tabular-nums">
            {formatValue(metric.unit, summary.median)}
          </p>
          <p className="text-xs text-slate-500 tabular-nums">
            median · p75 {formatValue(metric.unit, summary.p75)} · n = {summary.n}
          </p>
        </div>
      )}

      {metric.share && (
        <p className="text-sm text-slate-700">
          {metric.share.suppressed || metric.share.value === null
            ? `Share reviewed: not enough data (n = ${metric.share.n})`
            : `${Math.round(metric.share.value * 100)}% of merged pull requests had a review (n = ${metric.share.n})`}
        </p>
      )}

      <div className="h-24" aria-hidden="true">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={toChartPoints(metric.weekly)}>
            <XAxis dataKey="week" hide />
            <YAxis hide domain={[0, 'auto']} />
            <Tooltip
              formatter={(value) => formatValue(metric.unit, Number(value))}
              labelFormatter={(week) => `Week of ${String(week)}`}
            />
            <Line
              type="monotone"
              dataKey="median"
              stroke="#0f172a"
              strokeWidth={1.5}
              dot={false}
              connectNulls={false}
              isAnimationActive={false}
            />
          </LineChart>
        </ResponsiveContainer>
      </div>

      {metric.by_reviewer && metric.by_reviewer.some((r) => !r.suppressed) && (
        <table className="text-xs">
          <caption className="sr-only">Turnaround per reviewer</caption>
          <tbody>
            {metric.by_reviewer
              .filter((r) => !r.suppressed && r.median !== null)
              .slice(0, 5)
              .map((r) => (
                <tr key={r.login}>
                  <td className="py-0.5 text-slate-700">{r.login}</td>
                  <td className="py-0.5 text-right tabular-nums text-slate-500">
                    {formatValue(metric.unit, r.median as number)} · n = {r.n}
                  </td>
                </tr>
              ))}
          </tbody>
        </table>
      )}
      {thinReviewers > 0 && (
        <p className="text-xs text-slate-500">
          {thinReviewers} reviewer{thinReviewers === 1 ? '' : 's'} with fewer than 5 reviews not
          shown.
        </p>
      )}

      {counts.length > 0 && (
        <ul className="text-xs text-slate-500">
          {counts.map(([key, n]) => (
            <li key={key}>
              {n} {countLabel(key)}
            </li>
          ))}
        </ul>
      )}
    </article>
  )
}
```

- [ ] **Step 5: Implement the view**

`web/src/components/MetricsView.tsx`:

```tsx
import { useState } from 'react'

import { useMetrics } from '../hooks/useMetrics'
import { ApiError } from '../lib/api'
import { WINDOW_CHOICES } from '../lib/metrics'
import { isStale, timeAgo } from '../lib/time'
import MetricCard from './MetricCard'

export default function MetricsView({ repositoryId }: { repositoryId: number }) {
  const [days, setDays] = useState<number>(90)
  const { data, isPending, isError, error } = useMetrics(repositoryId, days)

  return (
    <div className="space-y-6">
      <a href="/" className="text-sm text-slate-600 hover:underline">
        &larr; All repositories
      </a>

      {isPending && (
        <p role="status" className="text-slate-600">
          Computing metrics…
        </p>
      )}

      {isError && (
        <p role="alert" className="rounded-md bg-red-50 px-4 py-3 text-sm text-red-800">
          {error instanceof ApiError && error.status === 404
            ? 'Repository not found, or not visible to you.'
            : error.message}
        </p>
      )}

      {data && (
        <>
          <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
            <div>
              <h2 className="text-xl font-semibold">
                {data.owner}/{data.name}
              </h2>
              <p
                className={`text-sm ${isStale(data.last_synced_at) ? 'text-amber-700' : 'text-slate-500'}`}
              >
                {data.last_synced_at === null
                  ? 'Never synced — sync this repository to see its metrics'
                  : `Data from ${timeAgo(data.last_synced_at)}`}
              </p>
            </div>
            <div role="group" aria-label="Window" className="flex gap-1">
              {WINDOW_CHOICES.map((choice) => (
                <button
                  key={choice}
                  type="button"
                  aria-pressed={days === choice}
                  onClick={() => setDays(choice)}
                  className={`rounded-md border px-3 py-1 text-sm ${
                    days === choice
                      ? 'border-slate-900 bg-slate-900 text-white'
                      : 'border-slate-300 hover:bg-slate-100'
                  }`}
                >
                  {choice} days
                </button>
              ))}
            </div>
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            {data.metrics.map((metric) => (
              <MetricCard key={metric.key} metric={metric} />
            ))}
          </div>

          <p className="text-xs text-slate-500">
            Medians and 75th percentiles; figures from fewer than five items are not shown. Bots
            are excluded. See docs/metrics.md for every rule.
          </p>
        </>
      )}
    </div>
  )
}
```

- [ ] **Step 6: Wire it into the app and the list**

In `web/src/App.tsx`:
- Import `MetricsView`.
- Inside `App`, before `return`, add:

```tsx
  const repoParam = new URLSearchParams(window.location.search).get('repo')
  const metricsFor = repoParam !== null && /^\d+$/.test(repoParam) ? Number(repoParam) : null
```

- Replace the `{me && (<div className="space-y-6">…</div>)}` block with:

```tsx
        {me && metricsFor !== null && <MetricsView repositoryId={metricsFor} />}

        {me && metricsFor === null && (
          <div className="space-y-6">
            <RepositoryList />
            <AddRepository />
            <p className="text-xs text-slate-500">
              Syncing reads pull requests, reviews, issues, and commits into this
              application&rsquo;s own database. Open a repository&rsquo;s metrics to see what they
              say.
            </p>
          </div>
        )}
```

- Update the component's doc comment to say "Phase 3 shell" and that a repository's metrics open from `?repo=<id>`.

In `web/src/components/RepositoryRow.tsx`, change the button container to hold both actions:

```tsx
      <div className="flex gap-2 self-start sm:self-auto">
        <a
          href={`?repo=${repository.id}`}
          className="rounded-md border border-slate-300 px-3 py-1.5 text-sm hover:bg-slate-100"
        >
          View metrics
        </a>
        <button
          type="button"
          onClick={() => sync.mutate(repository.id)}
          disabled={sync.isPending}
          className="rounded-md border border-slate-300 px-3 py-1.5 text-sm hover:bg-slate-100 disabled:opacity-50"
        >
          {sync.isPending ? 'Syncing…' : 'Sync now'}
        </button>
      </div>
```

This replaces the existing `<button …>` element, whose `self-start … sm:self-auto` classes move to the wrapper.

- [ ] **Step 7: Run everything**

Run: `pnpm test && pnpm typecheck && pnpm lint && pnpm format:check && pnpm build`
Expected: all pass. Recharts may log a `width(0) and height(0)` warning in jsdom. That's expected and not a failure.

- [ ] **Step 8: Sabotage check**

In `toChartPoints`, return `w.median ?? 0` for suppressed weeks. `src/lib/metrics.test.ts` must fail. Restore it. In `MetricCard`, render `summary.median ?? 0` instead of the suppressed message. The "not enough data" test must fail. Restore it.

- [ ] **Step 9: Commit**

```bash
git add src
git commit -m "feat(web): show the seven metrics with weekly trends

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 14: End-to-end check in the browser

No new code unless the check finds something.

- [ ] **Step 1: Full suites**

```bash
cd api && set -a && . ../.env && set +a && uv run pytest -q && uv run ruff check . && uv run ruff format --check . && uv run mypy app tests
cd ../web && pnpm test && pnpm typecheck && pnpm lint && pnpm format:check && pnpm build
```

Expected: all green. API test count = 266 + the new tests, and web = 34 + the new tests. Write both numbers down.

- [ ] **Step 2: Run the app on the demo data**

```bash
cd api && uv run python scripts/seed_demo.py      # prints sp29_session=<token>
make dev                                           # from the repo root; API :8000, web :5173
```

The API refuses to boot without `GITHUB_CLIENT_ID`/`GITHUB_CLIENT_SECRET`, which is the outstanding OAuth App step. If they're still unset, start it with placeholder values for this local check only: `GITHUB_CLIENT_ID=demo GITHUB_CLIENT_SECRET=demo make dev`. Nothing in the demo talks to GitHub.

In the browser, set the cookie `sp29_session=<token>` for `localhost` (DevTools → Application → Cookies), open `http://localhost:5173`, and click **View metrics** on pydantic/pydantic. Then check:
- Seven cards render with numbers that match `tests/golden/pydantic-metrics.json` summaries. The default window is the last 90 days *from today*, not the golden window, so expect different n. Pick **180 days** if 90 shows little, because the recording ends 2026-08-31.
- Suppressed weeks show as gaps in the lines.
- The window buttons refetch.
- A narrow window (resize to ~375 px) stacks the cards in one column without horizontal scroll.

Fix anything broken with a test first, then commit.

- [ ] **Step 3: Push the branch and open a PR, or merge**

Follow superpowers:finishing-a-development-branch.

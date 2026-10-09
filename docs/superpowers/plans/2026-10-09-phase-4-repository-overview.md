# Phase 4 — Repository overview Implementation Plan

**Goal:** Close the three SRS-required gaps — repository summary (3.2.1/3.4.1), contributors (3.2.5/3.4.4), languages (3.2.6/3.4.5) — from GitHub through sync, storage, API and dashboard.

**Architecture:** Summary fields ride on the `/repos` payload the sync already reads. Languages and contributors are *snapshots* — replaced whole each sync through the existing `RestFetcher` (ETag cache, budget, retries) — stored in two new tables with a per-resource status row recording why data is unavailable. Per-window contributor activity is computed at request time from tables already synced, as Phase 3's metrics are. The web repository page becomes four independent sections.

**Tech Stack:** FastAPI, SQLAlchemy 2 async + Alembic on Postgres (psycopg 3), respx, pytest; React 18 + TanStack Query + Tailwind, Vitest + Testing Library. Python 3.14 via `uv`; web via `pnpm`.

**Spec:** `docs/superpowers/specs/2026-10-09-phase-4-repository-overview-design.md` (read it first; findings it rests on are `docs/github-api-findings.md` §11).

## Global Constraints

- Read-only GitHub access, `read:user` scope only (ADR 0003). No new scopes, no new dependencies (API or web).
- Every GitHub REST call goes through `RestFetcher`; no direct `httpx` calls to GitHub from services.
- Postgres only; every schema change is an Alembic revision with a working `downgrade()`.
- Bots: the one rule in `app/metrics/bots.py` (`is_human` + `BOT_LOGINS` + `BOT_EMAIL_LIKE`) — never a second definition.
- Windows: `Window.build` only — 90-day default, two-year cap, `[since, until)`, 422 with its message.
- **An anonymous contributor's or unlinked committer's email is never returned by the API.** It is stored only for bot detection and grouping.
- `unavailable` reasons are exactly: `not_synced`, `empty_repository`, `too_large`, `none_detected` (languages: synced, repository not empty, GitHub detected no language).
- `open_issues_count` is presented as "open issues + PRs", never as "open issues".
- Commands: API tests `make test-api` (or `cd api && set -a && . ../.env && set +a && PYTHONDONTWRITEBYTECODE=1 uv run pytest -q <path>`); web tests `cd web && pnpm test -- --run <path>`; lint `make lint`; everything `make check`.
- Commit messages: conventional (`feat(api): …`, `fix(web): …`, `test: …`, `docs: …`) — no attribution lines.

## Review Focus

1. **A repository synced before this phase** — its `/repos` ETag is cached, so the next sync gets 304 and the new summary columns stay null forever. Expected: summary fills on the next sync. Pinned by the migration clearing `etag_cache` (Task 1) and its test.
2. **The access check eats the `/repos` body** — `check_access` stores the ETag from a 200 and discards the payload; the next sync's 304 then keeps stale stars/forks. Expected: whatever 200 the access check reads is written. Pinned in Task 2.
3. **A contributor read that fails after some pages returned 200** — their ETags would be committed by the failed run's `finish_run` commit while the rows were never replaced, so every later sync sees all-304 and keeps the stale list. Expected: a failed snapshot leaves no ETags behind. Pinned by the savepoint test in Task 4.
4. **A new one-commit contributor on the last page** — page one is 304. Expected: they appear after the next sync. Pinned in Task 4.
5. **A person whose commits use two emails while linked to one account** — Expected: one row, not two. Pinned in Task 6 (grouping by actor id first, email only when unlinked).

---

## File Structure

**API — create**
- `api/alembic/versions/20261009_0004_repository_overview.py` — columns, three tables, one-time ETag reset.
- `api/app/models/snapshot.py` — `RepositoryLanguage`, `RepositoryContributor`, `RepositorySnapshotStatus`.
- `api/app/services/snapshot.py` — `sync_languages`, `sync_contributors`, `SnapshotStats`.
- `api/app/metrics/contributors.py` — all-time and in-window contributor queries.
- `api/app/routers/overview.py` — `GET /overview`, `GET /contributors`.
- Tests: `api/tests/test_repository_facts.py`, `api/tests/test_snapshot_sync.py`, `api/tests/test_contributors.py`, `api/tests/test_overview_endpoint.py`.

**API — modify**
- `api/app/models/repository.py`, `api/app/models/__init__.py` — new columns / exports.
- `api/app/services/repositories.py` — `RepositoryFacts`, `parse_facts`, `upsert_repository`, `check_access`.
- `api/app/github/errors.py`, `api/app/github/rest.py`, `api/app/github/pagination.py` — `ResourceTooLargeError`, 204, `conditional=`.
- `api/app/services/sync.py` — call the snapshot step.
- `api/app/fixture_replay.py`, `api/scripts/record_fixture.py`, `api/tests/fixtures/pydantic-pydantic.json.gz` — fixture support.
- `api/tests/github_mocks.py`, `api/tests/metrics_factory.py`, `api/tests/golden_support.py`, `api/tests/golden/pydantic-metrics.json`, `api/tests/test_fixture_replay.py`, `api/tests/test_github_rest.py`, `api/tests/test_migrations.py`.
- `api/app/main.py` — register router.

**Web — create**
- `web/src/hooks/useOverview.ts`, `web/src/hooks/useContributors.ts`
- `web/src/components/RepositoryView.tsx`, `RepoSummary.tsx`, `LanguageBar.tsx`, `ContributorsPanel.tsx`
- `web/src/components/RepositoryView.test.tsx`, `ContributorsPanel.test.tsx`, `web/src/lib/overview.test.ts`
- `web/src/lib/overview.ts` — language grouping and fact formatting.

**Web — modify**
- `web/src/lib/api.ts` (types + two fetchers), `web/src/test/render.tsx` (routes + fixtures), `web/src/components/MetricsView.tsx` (cards only), `web/src/components/MetricsView.test.tsx`, `web/src/App.tsx`.

**Docs** — `docs/metrics.md`, `docs/test-plan.md`, `README.md`, the spec's status line.

---

### Task 1: Schema — repository columns, snapshot tables, ETag reset

**Files:**
- Create: `api/alembic/versions/20261009_0004_repository_overview.py`
- Create: `api/app/models/snapshot.py`
- Modify: `api/app/models/repository.py`, `api/app/models/__init__.py`
- Test: `api/tests/test_migrations.py`, `api/tests/test_models_ingestion.py`

**Interfaces:**
- Produces: `Repository.{description, homepage, stars, forks, watchers, open_issues_and_prs, license_spdx, topics, archived, primary_language, github_created_at, pushed_at}`; models `RepositoryLanguage(repository_id, language, bytes)`, `RepositoryContributor(repository_id, position, actor_id, anonymous_name, anonymous_email, contributions)`, `RepositorySnapshotStatus(repository_id, resource, unavailable_reason, fetched_at)`; constants `SNAPSHOT_RESOURCES = ("languages", "contributors")`, `UNAVAILABLE_REASONS = ("empty_repository", "too_large", "none_detected")`.

- [ ] **Step 1: Write the failing tests**

Append to `api/tests/test_migrations.py`:

```python
def test_overview_revision_adds_its_tables_and_columns(alembic_config: Config) -> None:
    _drop_everything()
    command.upgrade(alembic_config, "head")
    engine = create_engine(SYNC_URL)
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    assert {"repository_languages", "repository_contributors", "repository_snapshot_status"} <= tables
    columns = {c["name"] for c in inspector.get_columns("repositories")}
    assert {
        "description", "homepage", "stars", "forks", "watchers", "open_issues_and_prs",
        "license_spdx", "topics", "archived", "primary_language", "github_created_at", "pushed_at",
    } <= columns
    engine.dispose()


def test_overview_revision_empties_the_etag_cache(alembic_config: Config) -> None:
    """A repository synced before this revision has its /repos ETag cached. Kept,
    the next sync gets 304 and the new summary columns stay null forever."""
    _drop_everything()
    command.upgrade(alembic_config, "0003_ingestion_tables")
    engine = create_engine(SYNC_URL)
    with engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO repositories (github_node_id, owner, name, default_branch) "
            "VALUES ('R_1', 'a', 'b', 'main')"
        ))
        repo_id = connection.execute(text("SELECT id FROM repositories")).scalar_one()
        connection.execute(
            text("INSERT INTO etag_cache (repository_id, url_hash, etag) VALUES (:r, 'h', 'W/\"x\"')"),
            {"r": repo_id},
        )
    command.upgrade(alembic_config, "head")
    with engine.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM etag_cache")).scalar_one() == 0
    engine.dispose()


def test_overview_revision_downgrades_cleanly(alembic_config: Config) -> None:
    _drop_everything()
    command.upgrade(alembic_config, "head")
    command.downgrade(alembic_config, "0003_ingestion_tables")
    engine = create_engine(SYNC_URL)
    tables = set(inspect(engine).get_table_names())
    assert "repository_contributors" not in tables
    assert "stars" not in {c["name"] for c in inspect(engine).get_columns("repositories")}
    engine.dispose()
```

Check the real `etag_cache` column names first (`grep -n mapped_column api/app/models/etag.py`) and adjust the INSERT if they differ (e.g. extra NOT NULL columns such as `last_used_at` need a value).

Append to `api/tests/test_models_ingestion.py`:

```python
async def test_snapshot_rows_cascade_with_their_repository(db_session: AsyncSession) -> None:
    from sqlalchemy import func, select

    from app.models import RepositoryContributor, RepositoryLanguage, RepositorySnapshotStatus

    repo = Repository(github_node_id="R_snap", owner="a", name="b")
    db_session.add(repo)
    await db_session.flush()
    db_session.add_all([
        RepositoryLanguage(repository_id=repo.id, language="Python", bytes=10),
        RepositoryContributor(
            repository_id=repo.id, position=1, anonymous_name="Ann",
            anonymous_email="ann@example.com", contributions=3,
        ),
        RepositorySnapshotStatus(repository_id=repo.id, resource="contributors",
                                 unavailable_reason="too_large"),
    ])
    await db_session.flush()
    await db_session.delete(repo)
    await db_session.flush()
    for model in (RepositoryLanguage, RepositoryContributor, RepositorySnapshotStatus):
        assert await db_session.scalar(select(func.count()).select_from(model)) == 0


async def test_topics_default_to_an_empty_list(db_session: AsyncSession) -> None:
    repo = Repository(github_node_id="R_topics", owner="a", name="b")
    db_session.add(repo)
    await db_session.flush()
    await db_session.refresh(repo)
    assert repo.topics == []
    assert repo.stars is None
```

(If `Repository`/`AsyncSession` are not already imported at the top of that file, add the imports.)

- [ ] **Step 2: Run them to verify they fail**

Run: `cd api && set -a && . ../.env && set +a && uv run pytest -q tests/test_migrations.py tests/test_models_ingestion.py`
Expected: FAIL — `ImportError: cannot import name 'RepositoryContributor'` and missing tables.

- [ ] **Step 3: Add the columns to `Repository`**

In `api/app/models/repository.py`, extend the imports and add, after `is_private`:

```python
from sqlalchemy import Boolean, DateTime, ForeignKey, Identity, Index, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import ARRAY
```

```python
    # Summary facts, read from the same /repos payload as the fields above. All
    # nullable: "GitHub did not say" must stay distinguishable from zero.
    description: Mapped[str | None] = mapped_column(Text, default=None)
    homepage: Mapped[str | None] = mapped_column(String(1024), default=None)
    stars: Mapped[int | None] = mapped_column(Integer, default=None)
    forks: Mapped[int | None] = mapped_column(Integer, default=None)
    # subscribers_count. GitHub's `watchers_count` is a legacy alias for stars.
    watchers: Mapped[int | None] = mapped_column(Integer, default=None)
    # open_issues_count, named for what it counts: GitHub includes open PRs.
    open_issues_and_prs: Mapped[int | None] = mapped_column(Integer, default=None)
    license_spdx: Mapped[str | None] = mapped_column(String(100), default=None)
    topics: Mapped[list[str]] = mapped_column(
        ARRAY(String(100)), default=list, server_default="{}"
    )
    archived: Mapped[bool | None] = mapped_column(Boolean, default=None)
    primary_language: Mapped[str | None] = mapped_column(String(100), default=None)
    github_created_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), default=None
    )
    pushed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
```

- [ ] **Step 4: Create `api/app/models/snapshot.py`**

```python
"""What GitHub says about a repository as a whole, replaced on every sync.

Languages and contributors have no "updated since", so they are not synced by
watermark like pull requests: each sync replaces the repository's rows whole.
`repository_snapshot_status` records the last answer per resource, including
*why* there is no data -- an empty repository and one GitHub refuses to list are
different facts, and both differ from "never synced".
"""

from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

SNAPSHOT_RESOURCES = ("languages", "contributors")
UNAVAILABLE_REASONS = ("empty_repository", "too_large", "none_detected")


class RepositoryLanguage(Base):
    __tablename__ = "repository_languages"

    repository_id: Mapped[int] = mapped_column(
        ForeignKey("repositories.id", ondelete="CASCADE"), primary_key=True
    )
    language: Mapped[str] = mapped_column(String(100), primary_key=True)
    # Bytes of code, as GitHub's linguist counts them. BigInteger: monorepos pass 2 GiB.
    bytes: Mapped[int] = mapped_column(BigInteger)


class RepositoryContributor(Base):
    __tablename__ = "repository_contributors"

    repository_id: Mapped[int] = mapped_column(
        ForeignKey("repositories.id", ondelete="CASCADE"), primary_key=True
    )
    #: GitHub's rank, 1-based, in response order. The ordering is what is reported.
    position: Mapped[int] = mapped_column(Integer, primary_key=True)
    #: Null for an anonymous entry: a commit email GitHub could not match to an account.
    actor_id: Mapped[int | None] = mapped_column(
        ForeignKey("github_actors.id", ondelete="SET NULL"), default=None
    )
    anonymous_name: Mapped[str | None] = mapped_column(String(255), default=None)
    #: Stored for bot detection only. Never returned by the API.
    anonymous_email: Mapped[str | None] = mapped_column(String(320), default=None)
    contributions: Mapped[int] = mapped_column(Integer)


class RepositorySnapshotStatus(Base):
    __tablename__ = "repository_snapshot_status"
    __table_args__ = (
        CheckConstraint(
            "resource IN ('languages', 'contributors')", name="repository_snapshot_status_resource"
        ),
        CheckConstraint(
            "unavailable_reason IS NULL OR unavailable_reason IN "
            "('empty_repository', 'too_large', 'none_detected')",
            name="repository_snapshot_status_reason",
        ),
    )

    repository_id: Mapped[int] = mapped_column(
        ForeignKey("repositories.id", ondelete="CASCADE"), primary_key=True
    )
    resource: Mapped[str] = mapped_column(String(20), primary_key=True)
    unavailable_reason: Mapped[str | None] = mapped_column(String(30), default=None)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
```

Add to `api/app/models/__init__.py`:

```python
from app.models.snapshot import RepositoryContributor, RepositoryLanguage, RepositorySnapshotStatus
```

and the three names to `__all__` (alphabetical).

- [ ] **Step 5: Write the migration**

Create `api/alembic/versions/20261009_0004_repository_overview.py`. Copy the naming style of `0003` (`op.f(...)` names). Generate a draft with `make revision m="repository overview"` only to compare against — the committed file is this one:

```python
"""Repository overview: summary columns, languages, contributors.

Also empties etag_cache, once. A repository synced before this revision has its
/repos ETag stored; the next sync would get 304 and the new summary columns would
stay null until the repository happened to change. Every other cached ETag goes
too -- the cost is one unconditional read per resource on the next sync, and the
watermarks keep those reads incremental.

Revision ID: 0004_repository_overview
Revises: 0003_ingestion_tables
Create Date: 2026-10-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004_repository_overview"
down_revision: str | None = "0003_ingestion_tables"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_COLUMNS = [
    sa.Column("description", sa.Text(), nullable=True),
    sa.Column("homepage", sa.String(length=1024), nullable=True),
    sa.Column("stars", sa.Integer(), nullable=True),
    sa.Column("forks", sa.Integer(), nullable=True),
    sa.Column("watchers", sa.Integer(), nullable=True),
    sa.Column("open_issues_and_prs", sa.Integer(), nullable=True),
    sa.Column("license_spdx", sa.String(length=100), nullable=True),
    sa.Column(
        "topics", postgresql.ARRAY(sa.String(length=100)), server_default="{}", nullable=False
    ),
    sa.Column("archived", sa.Boolean(), nullable=True),
    sa.Column("primary_language", sa.String(length=100), nullable=True),
    sa.Column("github_created_at", sa.DateTime(timezone=True), nullable=True),
    sa.Column("pushed_at", sa.DateTime(timezone=True), nullable=True),
]


def upgrade() -> None:
    for column in _COLUMNS:
        op.add_column("repositories", column)

    op.create_table(
        "repository_languages",
        sa.Column("repository_id", sa.Integer(), nullable=False),
        sa.Column("language", sa.String(length=100), nullable=False),
        sa.Column("bytes", sa.BigInteger(), nullable=False),
        sa.ForeignKeyConstraint(
            ["repository_id"], ["repositories.id"],
            name=op.f("fk_repository_languages_repository_id_repositories"), ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("repository_id", "language", name=op.f("pk_repository_languages")),
    )
    op.create_table(
        "repository_contributors",
        sa.Column("repository_id", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("actor_id", sa.Integer(), nullable=True),
        sa.Column("anonymous_name", sa.String(length=255), nullable=True),
        sa.Column("anonymous_email", sa.String(length=320), nullable=True),
        sa.Column("contributions", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["repository_id"], ["repositories.id"],
            name=op.f("fk_repository_contributors_repository_id_repositories"), ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["actor_id"], ["github_actors.id"],
            name=op.f("fk_repository_contributors_actor_id_github_actors"), ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint(
            "repository_id", "position", name=op.f("pk_repository_contributors")
        ),
    )
    op.create_table(
        "repository_snapshot_status",
        sa.Column("repository_id", sa.Integer(), nullable=False),
        sa.Column("resource", sa.String(length=20), nullable=False),
        sa.Column("unavailable_reason", sa.String(length=30), nullable=True),
        sa.Column(
            "fetched_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "resource IN ('languages', 'contributors')",
            name=op.f("ck_repository_snapshot_status_repository_snapshot_status_resource"),
        ),
        sa.CheckConstraint(
            "unavailable_reason IS NULL OR unavailable_reason IN "
            "('empty_repository', 'too_large', 'none_detected')",
            name=op.f("ck_repository_snapshot_status_repository_snapshot_status_reason"),
        ),
        sa.ForeignKeyConstraint(
            ["repository_id"], ["repositories.id"],
            name=op.f("fk_repository_snapshot_status_repository_id_repositories"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "repository_id", "resource", name=op.f("pk_repository_snapshot_status")
        ),
    )

    op.execute("DELETE FROM etag_cache")


def downgrade() -> None:
    op.drop_table("repository_snapshot_status")
    op.drop_table("repository_contributors")
    op.drop_table("repository_languages")
    for column in reversed(_COLUMNS):
        op.drop_column("repositories", column.name)
```

Constraint names: the project's naming convention (see `api/app/models/base.py`) decides how the ORM names CHECK constraints. Run `make revision m=draft` after Step 4, compare the autogenerated names with the ones above, use the autogenerated ones if they differ, then delete the draft file. `alembic check` (or the existing model-vs-migration test, if `test_migrations.py` has one) must report no drift.

- [ ] **Step 6: Run the tests to verify they pass**

Run: `cd api && set -a && . ../.env && set +a && uv run pytest -q tests/test_migrations.py tests/test_models_ingestion.py`
Expected: PASS. Then `make migrate` so the dev database is at head.

- [ ] **Step 7: Commit**

```bash
git add api/alembic/versions/20261009_0004_repository_overview.py api/app/models api/tests/test_migrations.py api/tests/test_models_ingestion.py
git commit -m "feat(api): schema for repository summary, languages and contributors"
```

---

### Task 2: Summary facts from `/repos`, and the access check that stops discarding them

**Files:**
- Modify: `api/app/services/repositories.py:29-80` (`RepositoryFacts`, `parse_facts`, `upsert_repository`) and `check_access`
- Test: `api/tests/test_repository_facts.py` (create)

**Interfaces:**
- Consumes: Task 1 columns.
- Produces: `RepositoryFacts` with the fields `node_id, owner, name, default_branch, is_private, description, homepage, stars, forks, watchers, open_issues_and_prs, license_spdx, topics: tuple[str, ...], archived, primary_language, github_created_at, pushed_at`; `parse_facts(payload) -> RepositoryFacts` (unchanged signature); `check_access` now upserts facts on a 200.

- [ ] **Step 1: Write the failing tests**

Create `api/tests/test_repository_facts.py`:

```python
"""The summary facts read from GET /repos, and every place that reads them."""

from datetime import UTC, datetime

import httpx
import respx
from sqlalchemy.ext.asyncio import AsyncSession

from app.github.budget import RateLimitBudget
from app.github.cache import EtagStore
from app.github.rest import RestFetcher
from app.models import GithubActor, Repository, User
from app.services.repositories import check_access, parse_facts, upsert_repository
from tests.github_mocks import rate_limit_headers

FULL = {
    "node_id": "R_kgDOAbc",
    "name": "pydantic",
    "owner": {"login": "pydantic"},
    "default_branch": "main",
    "private": False,
    "description": "Data validation using Python type hints",
    "homepage": "https://docs.pydantic.dev",
    "stargazers_count": 25000,
    "watchers_count": 25000,
    "subscribers_count": 140,
    "forks_count": 2200,
    "open_issues_count": 480,
    "license": {"spdx_id": "MIT"},
    "topics": ["python", "validation"],
    "archived": False,
    "language": "Python",
    "created_at": "2017-05-03T21:23:58Z",
    "pushed_at": "2026-08-30T10:00:00Z",
}


def test_every_summary_field_is_read() -> None:
    facts = parse_facts(FULL)
    assert facts.description == "Data validation using Python type hints"
    assert facts.homepage == "https://docs.pydantic.dev"
    assert facts.stars == 25000
    assert facts.watchers == 140  # subscribers, not the legacy alias for stars
    assert facts.forks == 2200
    assert facts.open_issues_and_prs == 480
    assert facts.license_spdx == "MIT"
    assert facts.topics == ("python", "validation")
    assert facts.archived is False
    assert facts.primary_language == "Python"
    assert facts.github_created_at == datetime(2017, 5, 3, 21, 23, 58, tzinfo=UTC)
    assert facts.pushed_at == datetime(2026, 8, 30, 10, tzinfo=UTC)


def test_missing_and_placeholder_values_become_null() -> None:
    minimal = {"node_id": "R_x", "name": "n", "owner": {"login": "o"}}
    facts = parse_facts(minimal)
    assert facts.stars is None and facts.license_spdx is None and facts.topics == ()
    assert facts.github_created_at is None and facts.archived is None

    odd = parse_facts({**minimal, "homepage": "", "license": {"spdx_id": "NOASSERTION"}})
    assert odd.homepage is None
    assert odd.license_spdx is None

    no_license = parse_facts({**minimal, "license": None})
    assert no_license.license_spdx is None


async def test_upsert_writes_and_refreshes_the_summary(db_session: AsyncSession) -> None:
    repo = await upsert_repository(db_session, parse_facts(FULL), added_by=None)
    assert repo.stars == 25000 and repo.topics == ["python", "validation"]

    starred = await upsert_repository(
        db_session, parse_facts({**FULL, "stargazers_count": 25001, "topics": []}), added_by=None
    )
    assert starred.id == repo.id
    assert starred.stars == 25001
    assert starred.topics == []


@respx.mock
async def test_the_access_check_keeps_what_it_read(db_session: AsyncSession) -> None:
    """It shares the repository's ETag store with the sync. A 200 it discarded
    would leave the next sync a 304 and the stale stars on the page."""
    actor = GithubActor(github_node_id="U_1", login="octocat")
    db_session.add(actor)
    await db_session.flush()
    user = User(github_actor_id=actor.id, access_token_encrypted=b"x")
    repo = Repository(github_node_id="R_kgDOAbc", owner="pydantic", name="pydantic")
    db_session.add_all([user, repo])
    await db_session.flush()
    respx.get("https://api.github.com/repos/pydantic/pydantic").mock(
        return_value=httpx.Response(
            200, json=FULL, headers={"etag": 'W/"v2"', **rate_limit_headers()}
        )
    )

    async with httpx.AsyncClient() as http:
        fetcher = RestFetcher(
            http=http, token="t", budget=RateLimitBudget(floor=500),
            store=EtagStore(db_session, repo.id),
        )
        assert await check_access(db_session, fetcher, user=user, repository=repo) is True

    refreshed = await db_session.get(Repository, repo.id, populate_existing=True)
    assert refreshed is not None and refreshed.stars == 25000
```

Check `User`'s required columns (`grep -n mapped_column api/app/models/user.py`); if `access_token_encrypted` is not the name or other columns are required, copy how `test_metrics_endpoint.py` builds a `User` (it uses `encrypt_token(TOKEN)`).

- [ ] **Step 2: Run them to verify they fail**

Run: `cd api && set -a && . ../.env && set +a && uv run pytest -q tests/test_repository_facts.py`
Expected: FAIL — `AttributeError: 'RepositoryFacts' object has no attribute 'description'`.

- [ ] **Step 3: Implement**

In `api/app/services/repositories.py` replace `RepositoryFacts` and `parse_facts`:

```python
@dataclass(frozen=True)
class RepositoryFacts:
    node_id: str
    owner: str
    name: str
    default_branch: str
    is_private: bool
    description: str | None = None
    homepage: str | None = None
    stars: int | None = None
    forks: int | None = None
    watchers: int | None = None
    open_issues_and_prs: int | None = None
    license_spdx: str | None = None
    topics: tuple[str, ...] = ()
    archived: bool | None = None
    primary_language: str | None = None
    github_created_at: datetime | None = None
    pushed_at: datetime | None = None


def _int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _moment(value: Any) -> datetime | None:
    return datetime.fromisoformat(value) if isinstance(value, str) and value else None


def parse_facts(payload: dict[str, Any]) -> RepositoryFacts:
    license_block = payload.get("license") or {}
    spdx = license_block.get("spdx_id") if isinstance(license_block, dict) else None
    archived = payload.get("archived")
    return RepositoryFacts(
        node_id=payload["node_id"],
        owner=payload["owner"]["login"],
        name=payload["name"],
        default_branch=payload.get("default_branch") or "main",
        is_private=bool(payload.get("private")),
        description=payload.get("description") or None,
        # GitHub sends "" for "no homepage set".
        homepage=payload.get("homepage") or None,
        stars=_int(payload.get("stargazers_count")),
        forks=_int(payload.get("forks_count")),
        # subscribers_count: `watchers_count` is a legacy alias for stars.
        watchers=_int(payload.get("subscribers_count")),
        open_issues_and_prs=_int(payload.get("open_issues_count")),
        # NOASSERTION is GitHub's "a license file exists but we could not tell which".
        license_spdx=spdx if spdx and spdx != "NOASSERTION" else None,
        topics=tuple(str(t) for t in payload.get("topics") or ()),
        archived=archived if isinstance(archived, bool) else None,
        primary_language=payload.get("language") or None,
        github_created_at=_moment(payload.get("created_at")),
        pushed_at=_moment(payload.get("pushed_at")),
    )
```

In `upsert_repository`, build one dict and use it for both `values` and `set_`:

```python
    summary = {
        "description": facts.description,
        "homepage": facts.homepage,
        "stars": facts.stars,
        "forks": facts.forks,
        "watchers": facts.watchers,
        "open_issues_and_prs": facts.open_issues_and_prs,
        "license_spdx": facts.license_spdx,
        "topics": list(facts.topics),
        "archived": facts.archived,
        "primary_language": facts.primary_language,
        "github_created_at": facts.github_created_at,
        "pushed_at": facts.pushed_at,
    }
    statement = (
        insert(Repository)
        .values(
            github_node_id=facts.node_id,
            owner=facts.owner,
            name=facts.name,
            default_branch=facts.default_branch,
            is_private=facts.is_private,
            added_by_user_id=added_by,
            **summary,
        )
        .on_conflict_do_update(
            index_elements=[Repository.github_node_id],
            set_={
                "owner": facts.owner,
                "name": facts.name,
                "default_branch": facts.default_branch,
                "is_private": facts.is_private,
                **summary,
            },
        )
        .returning(Repository.id)
    )
```

In `check_access`, keep the result and write it:

```python
    try:
        result = await fetcher.get(
            f"/repos/{repository.owner}/{repository.name}", interactive=True
        )
        allowed = True
    except ResourceNotFoundError:
        # 404 is GitHub's answer for both "gone" and "not yours". Either way this
        # token may not read it.
        allowed = False
        result = None

    # The fetch shares the repository's ETag store with the sync. Discarding a
    # 200 here would leave the next sync a 304 and the page the stale facts.
    if result is not None and not result.not_modified and isinstance(result.payload, dict):
        await upsert_repository(
            session, parse_facts(result.payload), added_by=repository.added_by_user_id
        )
```

- [ ] **Step 4: Run the tests**

Run: `cd api && set -a && . ../.env && set +a && uv run pytest -q tests/test_repository_facts.py tests/test_repositories.py tests/test_sync.py`
Expected: PASS. If an existing access-check test mocks `/repos` with a payload lacking `node_id`, the `isinstance(..., dict)` guard is not enough — make the mock payload a full `repo_payload()` rather than weakening the guard.

- [ ] **Step 5: Commit**

```bash
git add api/app/services/repositories.py api/tests/test_repository_facts.py
git commit -m "feat(api): read the repository summary from /repos; the access check keeps what it reads"
```

---

### Task 3: `RestFetcher` — 204, too-large, and unconditional reads

**Files:**
- Modify: `api/app/github/errors.py`, `api/app/github/rest.py:90-160`, `api/app/github/pagination.py:47-95`
- Test: `api/tests/test_github_rest.py`, `api/tests/test_github_pagination.py`

**Interfaces:**
- Produces: `class ResourceTooLargeError(GithubError)`; `RestFetcher.get(path, *, params=None, interactive=False, conditional=True) -> FetchResult` (204 → `payload=None`, `not_modified=False`); `paginate(fetcher, path, *, params=None, max_pages, interactive=False, conditional=True)`.

- [ ] **Step 1: Write the failing tests** (append to `api/tests/test_github_rest.py`; add `ResourceTooLargeError` to its errors import)

```python
@respx.mock
async def test_a_204_is_an_empty_answer_not_a_crash(db_session: AsyncSession) -> None:
    """GitHub answers /contributors on an empty repository with 204 and no body."""
    repo = await make_repo(db_session)
    respx.get("https://api.github.com/repos/encode/httpx/contributors").mock(
        return_value=httpx.Response(204, headers=limit_headers())
    )
    async with httpx.AsyncClient() as http:
        fetcher = RestFetcher(
            http=http, token="t", budget=RateLimitBudget(floor=500),
            store=EtagStore(db_session, repo.id),
        )
        result = await fetcher.get("/repos/encode/httpx/contributors")
    assert result.status_code == 204
    assert result.payload is None
    assert result.not_modified is False


@respx.mock
async def test_too_large_is_its_own_error_and_is_not_retried(db_session: AsyncSession) -> None:
    repo = await make_repo(db_session)
    sleeper = RecordingSleeper()
    route = respx.get("https://api.github.com/repos/torvalds/linux/contributors").mock(
        return_value=httpx.Response(
            403,
            json={
                "message": "The history or contributor list is too large to list "
                "contributors for this repository via the API."
            },
            headers=limit_headers(4975),
        )
    )
    async with httpx.AsyncClient() as http:
        fetcher = RestFetcher(
            http=http, token="t", budget=RateLimitBudget(floor=500),
            store=EtagStore(db_session, repo.id), sleeper=sleeper,
        )
        with pytest.raises(ResourceTooLargeError):
            await fetcher.get("/repos/torvalds/linux/contributors")
    assert route.call_count == 1
    assert sleeper.slept == []


@respx.mock
async def test_a_secondary_rate_limit_403_is_still_retried(db_session: AsyncSession) -> None:
    """The regression the too-large check could cause: every 403 is not 'too large'."""
    repo = await make_repo(db_session)
    sleeper = RecordingSleeper()
    route = respx.get("https://api.github.com/x").mock(
        side_effect=[
            httpx.Response(
                403,
                json={"message": "You have exceeded a secondary rate limit."},
                headers=limit_headers(4900),
            ),
            httpx.Response(200, json={"ok": True}, headers=limit_headers(4899)),
        ]
    )
    async with httpx.AsyncClient() as http:
        fetcher = RestFetcher(
            http=http, token="t", budget=RateLimitBudget(floor=500),
            store=EtagStore(db_session, repo.id), sleeper=sleeper,
        )
        result = await fetcher.get("/x")
    assert result.payload == {"ok": True}
    assert route.call_count == 2


@respx.mock
async def test_an_unconditional_read_sends_no_etag_but_stores_the_new_one(
    db_session: AsyncSession,
) -> None:
    repo = await make_repo(db_session)
    store = EtagStore(db_session, repo.id)
    url = "https://api.github.com/repos/encode/httpx/contributors"
    await store.remember(url_cache_key(url), WEAK)
    route = respx.get(url).mock(
        return_value=httpx.Response(200, json=[], headers={"etag": STRONG, **limit_headers()})
    )
    async with httpx.AsyncClient() as http:
        fetcher = RestFetcher(http=http, token="t", budget=RateLimitBudget(floor=500), store=store)
        await fetcher.get("/repos/encode/httpx/contributors", conditional=False)
    assert "if-none-match" not in route.calls[0].request.headers
    assert await store.get(url_cache_key(url)) == STRONG
```

Append to `api/tests/test_github_pagination.py` (reuse that file's fetcher setup helpers; if none, construct as above):

```python
@respx.mock
async def test_pagination_can_read_unconditionally(db_session: AsyncSession) -> None:
    repo = Repository(github_node_id="R_pg_uncond", owner="encode", name="httpx")
    db_session.add(repo)
    await db_session.flush()
    store = EtagStore(db_session, repo.id)
    url = "https://api.github.com/repos/encode/httpx/contributors"
    await store.remember(url_cache_key(url), 'W/"old"')
    route = respx.get(url).mock(return_value=httpx.Response(200, json=[{"a": 1}]))
    async with httpx.AsyncClient() as http:
        fetcher = RestFetcher(http=http, token="t", budget=RateLimitBudget(floor=500), store=store)
        pages = [p async for p in paginate(fetcher, url, max_pages=5, conditional=False)]
    assert pages[0].items == [{"a": 1}]
    assert "if-none-match" not in route.calls[0].request.headers
```

- [ ] **Step 2: Run them to verify they fail**

Run: `cd api && set -a && . ../.env && set +a && uv run pytest -q tests/test_github_rest.py tests/test_github_pagination.py`
Expected: FAIL — `ImportError: cannot import name 'ResourceTooLargeError'`.

- [ ] **Step 3: Implement**

`api/app/github/errors.py`, after `ResourceNotFoundError`:

```python
class ResourceTooLargeError(GithubError):
    """GitHub refuses to list this resource for this repository: it is too large.

    A 403 with no Retry-After and budget remaining, so `classify()` already
    declines to retry it (github-api-findings §11). Distinct from a generic
    failure because it is an *answer* about the repository, and the sync records
    it and carries on rather than failing the run over one optional resource.
    """
```

`api/app/github/rest.py` — import it, add the helper above `class RestFetcher`:

```python
def _too_large(response: httpx.Response) -> bool:
    try:
        message = str(response.json().get("message", "")).lower()
    except ValueError, AttributeError:
        return False
    return "too large" in message
```

Change `get`:

```python
    async def get(
        self,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        interactive: bool = False,
        conditional: bool = True,
    ) -> FetchResult:
        url = path if path.startswith("http") else f"{API_BASE}{path}"
        key = url_cache_key(url, params)
        # Unconditional reads exist for snapshots: when one page of a list
        # changed, the pages that answered 304 have no body to rebuild from.
        etag = await self._store.get(key) if conditional else None
```

In the success branch:

```python
            if response.is_success:
                returned = response.headers.get("etag")
                if returned:
                    await self._store.remember(key, returned)
                # 204 No Content: /contributors on an empty repository.
                payload = response.json() if response.content else None
                return FetchResult(
                    response.status_code, False, payload, response.headers, attempt
                )

            if response.status_code == httpx.codes.FORBIDDEN and _too_large(response):
                raise ResourceTooLargeError(f"GET {url}: GitHub says it is too large to list")
```

(The `_too_large` check goes before `decision = classify(response)`.)

`api/app/github/pagination.py` — add `conditional: bool = True` to `paginate`'s keyword parameters and pass it: `await fetcher.get(url, params=page_params, interactive=interactive, conditional=conditional)`.

- [ ] **Step 4: Run the tests**

Run: `cd api && set -a && . ../.env && set +a && uv run pytest -q tests/test_github_rest.py tests/test_github_pagination.py tests/test_issue_commit_sync.py`
Expected: PASS. Fakes elsewhere that implement `get(...)` (e.g. `_FixtureFetcher`) are updated in Task 5; `mypy` will flag them then.

- [ ] **Step 5: Commit**

```bash
git add api/app/github api/tests/test_github_rest.py api/tests/test_github_pagination.py
git commit -m "feat(api): RestFetcher handles 204, names the too-large 403, and can read unconditionally"
```

---

### Task 4: The snapshot sync — languages and contributors

**Files:**
- Create: `api/app/services/snapshot.py`
- Modify: `api/tests/github_mocks.py`
- Test: `api/tests/test_snapshot_sync.py` (create)

**Interfaces:**
- Consumes: Task 1 models; Task 3 `conditional=`, `ResourceTooLargeError`, 204; `paginate`; `upsert_actors`, `parse_rest_actor` (`app.services.issues`).
- Produces:
  - `@dataclass class SnapshotStats: requests: int = 0; not_modified: int = 0; changed: bool = False; count: int | None = None; unavailable: str | None = None; truncated: list[str]` with `as_json() -> dict[str, Any]`.
  - `async def sync_languages(session: AsyncSession, fetcher: RestFetcher, repository: Repository) -> SnapshotStats`
  - `async def sync_contributors(session: AsyncSession, fetcher: RestFetcher, repository: Repository, *, max_pages: int) -> SnapshotStats`
  - `tests.github_mocks.mock_quiet_resources` additionally returns routes `"languages"` and `"contributors"`.

- [ ] **Step 1: Extend the shared mocks**

In `api/tests/github_mocks.py`, inside `mock_quiet_resources`, before `return`:

```python
    languages = respx.get(host="api.github.com", path=f"/repos/{owner}/{name}/languages").mock(
        return_value=httpx.Response(200, json={}, headers=rate_limit_headers())
    )
    contributors = respx.get(
        host="api.github.com", path=f"/repos/{owner}/{name}/contributors"
    ).mock(return_value=httpx.Response(204, headers=rate_limit_headers()))
    return {
        "graphql": graphql,
        "issues": issues,
        "commits": commits,
        "languages": languages,
        "contributors": contributors,
    }
```

and update the module docstring's "four endpoints" sentence to "every endpoint".

- [ ] **Step 2: Write the failing tests**

Create `api/tests/test_snapshot_sync.py`:

```python
"""Languages and contributors: snapshots, replaced whole.

The cases here are the ones github-api-findings §11 measured: anonymous entries
interleaved, 304 per page, 204 for an empty repository, 403 for one too large.
"""

from typing import Any

import httpx
import pytest
import respx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.github.budget import RateLimitBudget
from app.github.cache import EtagStore
from app.github.errors import GithubError
from app.github.rest import RestFetcher
from app.models import (
    EtagCache,
    GithubActor,
    Repository,
    RepositoryContributor,
    RepositoryLanguage,
    RepositorySnapshotStatus,
)
from app.services.snapshot import sync_contributors, sync_languages
from tests.github_mocks import rate_limit_headers

BASE = "https://api.github.com/repos/encode/httpx"


def user(n: int, contributions: int, *, bot: bool = False) -> dict[str, Any]:
    login = f"bot{n}[bot]" if bot else f"user{n}"
    return {
        "login": login,
        "id": n,
        "node_id": f"U_{n}",
        "avatar_url": f"https://avatars.githubusercontent.com/u/{n}",
        "type": "Bot" if bot else "User",
        "contributions": contributions,
    }


def anonymous(name: str, contributions: int) -> dict[str, Any]:
    return {
        "type": "Anonymous",
        "name": name,
        "email": f"{name.lower()}@example.com",
        "contributions": contributions,
    }


def page(items: list[Any], *, etag: str, next_page: int | None = None) -> httpx.Response:
    headers = {"etag": etag, **rate_limit_headers()}
    if next_page:
        headers["link"] = f'<{BASE}/contributors?anon=1&per_page=100&page={next_page}>; rel="next"'
    return httpx.Response(200, json=items, headers=headers)


async def make_repo(session: AsyncSession) -> Repository:
    repo = Repository(github_node_id="R_snapshot", owner="encode", name="httpx")
    session.add(repo)
    await session.flush()
    return repo


def fetcher_for(http: httpx.AsyncClient, session: AsyncSession, repo: Repository) -> RestFetcher:
    return RestFetcher(
        http=http, token="t", budget=RateLimitBudget(floor=500), store=EtagStore(session, repo.id)
    )


async def contributors_of(session: AsyncSession, repo: Repository) -> list[tuple[int, str | None]]:
    rows = await session.execute(
        select(RepositoryContributor.position, func.coalesce(GithubActor.login, RepositoryContributor.anonymous_name))
        .outerjoin(GithubActor, GithubActor.id == RepositoryContributor.actor_id)
        .where(RepositoryContributor.repository_id == repo.id)
        .order_by(RepositoryContributor.position)
    )
    return [(p, who) for p, who in rows.all()]


async def status_of(session: AsyncSession, repo: Repository, resource: str) -> RepositorySnapshotStatus | None:
    return await session.get(RepositorySnapshotStatus, (repo.id, resource))


# --- languages ----------------------------------------------------------------


@respx.mock
async def test_languages_are_stored_and_replaced(db_session: AsyncSession) -> None:
    repo = await make_repo(db_session)
    route = respx.get(f"{BASE}/languages").mock(
        side_effect=[
            httpx.Response(200, json={"Python": 900, "Rust": 100}, headers={"etag": 'W/"1"', **rate_limit_headers()}),
            httpx.Response(200, json={"Python": 950}, headers={"etag": 'W/"2"', **rate_limit_headers()}),
        ]
    )
    async with httpx.AsyncClient() as http:
        first = await sync_languages(db_session, fetcher_for(http, db_session, repo), repo)
        second = await sync_languages(db_session, fetcher_for(http, db_session, repo), repo)

    assert first.changed and first.count == 2
    assert second.count == 1
    rows = (await db_session.scalars(select(RepositoryLanguage).where(RepositoryLanguage.repository_id == repo.id))).all()
    assert [(r.language, r.bytes) for r in rows] == [("Python", 950)]
    assert route.call_count == 2
    status = await status_of(db_session, repo, "languages")
    assert status is not None and status.unavailable_reason is None


@respx.mock
async def test_unchanged_languages_cost_nothing_and_touch_nothing(db_session: AsyncSession) -> None:
    repo = await make_repo(db_session)
    respx.get(f"{BASE}/languages").mock(
        side_effect=[
            httpx.Response(200, json={"Python": 900}, headers={"etag": 'W/"1"', **rate_limit_headers()}),
            httpx.Response(304, headers=rate_limit_headers()),
        ]
    )
    async with httpx.AsyncClient() as http:
        await sync_languages(db_session, fetcher_for(http, db_session, repo), repo)
        again = await sync_languages(db_session, fetcher_for(http, db_session, repo), repo)
    assert again.not_modified == 1 and again.changed is False


@respx.mock
async def test_no_detected_language_is_recorded_as_such(db_session: AsyncSession) -> None:
    repo = await make_repo(db_session)
    respx.get(f"{BASE}/languages").mock(return_value=httpx.Response(200, json={}, headers=rate_limit_headers()))
    async with httpx.AsyncClient() as http:
        stats = await sync_languages(db_session, fetcher_for(http, db_session, repo), repo)
    assert stats.unavailable == "none_detected"
    status = await status_of(db_session, repo, "languages")
    assert status is not None and status.unavailable_reason == "none_detected"


# --- contributors ---------------------------------------------------------------


@respx.mock
async def test_anonymous_entries_keep_their_place_in_the_ranking(db_session: AsyncSession) -> None:
    repo = await make_repo(db_session)
    respx.get(f"{BASE}/contributors").mock(
        return_value=page([user(1, 50), anonymous("Ann", 6), user(2, 6), user(3, 1, bot=True)], etag='W/"p1"')
    )
    async with httpx.AsyncClient() as http:
        stats = await sync_contributors(db_session, fetcher_for(http, db_session, repo), repo, max_pages=10)

    assert stats.count == 4
    assert await contributors_of(db_session, repo) == [(1, "user1"), (2, "Ann"), (3, "user2"), (4, "bot3[bot]")]
    bot = await db_session.scalar(select(GithubActor).where(GithubActor.login == "bot3[bot]"))
    assert bot is not None and bot.is_bot is True
    anon = await db_session.scalar(select(RepositoryContributor).where(RepositoryContributor.position == 2))
    assert anon is not None and anon.actor_id is None and anon.anonymous_email == "ann@example.com"


@respx.mock
async def test_all_pages_304_changes_nothing(db_session: AsyncSession) -> None:
    repo = await make_repo(db_session)
    respx.get(f"{BASE}/contributors", params={"page": "2"}).mock(
        side_effect=[page([user(2, 1)], etag='W/"p2"'), httpx.Response(304, headers=rate_limit_headers())]
    )
    respx.get(f"{BASE}/contributors").mock(
        side_effect=[page([user(1, 9)], etag='W/"p1"', next_page=2), httpx.Response(304, headers={"link": f'<{BASE}/contributors?anon=1&per_page=100&page=2>; rel="next"', **rate_limit_headers()})]
    )
    async with httpx.AsyncClient() as http:
        await sync_contributors(db_session, fetcher_for(http, db_session, repo), repo, max_pages=10)
        again = await sync_contributors(db_session, fetcher_for(http, db_session, repo), repo, max_pages=10)

    assert again.changed is False
    assert again.not_modified == 2
    assert await contributors_of(db_session, repo) == [(1, "user1"), (2, "user2")]


@respx.mock
async def test_a_new_contributor_on_the_last_page_is_found(db_session: AsyncSession) -> None:
    """Page one 304, last page 200: the finding-§11 case. Page one's body is not
    cached, so the whole list is read again unconditionally."""
    repo = await make_repo(db_session)
    link2 = {"link": f'<{BASE}/contributors?anon=1&per_page=100&page=2>; rel="next"'}
    page_two = respx.get(f"{BASE}/contributors", params={"page": "2"}).mock(
        side_effect=[
            page([user(2, 1)], etag='W/"p2a"'),
            page([user(2, 1), user(3, 1)], etag='W/"p2b"'),  # conditional pass
            page([user(2, 1), user(3, 1)], etag='W/"p2b"'),  # unconditional re-read
        ]
    )
    page_one = respx.get(f"{BASE}/contributors").mock(
        side_effect=[
            page([user(1, 9)], etag='W/"p1"', next_page=2),
            httpx.Response(304, headers={**link2, **rate_limit_headers()}),
            page([user(1, 9)], etag='W/"p1"', next_page=2),
        ]
    )
    async with httpx.AsyncClient() as http:
        await sync_contributors(db_session, fetcher_for(http, db_session, repo), repo, max_pages=10)
        stats = await sync_contributors(db_session, fetcher_for(http, db_session, repo), repo, max_pages=10)

    assert stats.changed is True
    assert await contributors_of(db_session, repo) == [(1, "user1"), (2, "user2"), (3, "user3")]
    assert "if-none-match" not in page_one.calls[2].request.headers
    assert page_two.call_count == 3


@respx.mock
async def test_an_empty_repository_has_no_contributors(db_session: AsyncSession) -> None:
    repo = await make_repo(db_session)
    respx.get(f"{BASE}/contributors").mock(return_value=httpx.Response(204, headers=rate_limit_headers()))
    async with httpx.AsyncClient() as http:
        stats = await sync_contributors(db_session, fetcher_for(http, db_session, repo), repo, max_pages=10)
    assert stats.unavailable == "empty_repository" and stats.count == 0
    status = await status_of(db_session, repo, "contributors")
    assert status is not None and status.unavailable_reason == "empty_repository"


@respx.mock
async def test_too_large_clears_the_old_list_and_does_not_raise(db_session: AsyncSession) -> None:
    repo = await make_repo(db_session)
    respx.get(f"{BASE}/contributors").mock(
        side_effect=[
            page([user(1, 9)], etag='W/"p1"'),
            httpx.Response(
                403,
                json={"message": "The history or contributor list is too large to list contributors for this repository via the API."},
                headers=rate_limit_headers(),
            ),
        ]
    )
    async with httpx.AsyncClient() as http:
        await sync_contributors(db_session, fetcher_for(http, db_session, repo), repo, max_pages=10)
        stats = await sync_contributors(db_session, fetcher_for(http, db_session, repo), repo, max_pages=10)

    assert stats.unavailable == "too_large"
    assert await contributors_of(db_session, repo) == []
    status = await status_of(db_session, repo, "contributors")
    assert status is not None and status.unavailable_reason == "too_large"


@respx.mock
async def test_a_capped_read_keeps_the_previous_list(db_session: AsyncSession) -> None:
    repo = await make_repo(db_session)
    respx.get(f"{BASE}/contributors", params={"page": "2"}).mock(return_value=page([user(2, 1)], etag='W/"p2"'))
    respx.get(f"{BASE}/contributors").mock(
        side_effect=[page([user(1, 9)], etag='W/"one"'), page([user(5, 9)], etag='W/"p1"', next_page=2)]
    )
    async with httpx.AsyncClient() as http:
        await sync_contributors(db_session, fetcher_for(http, db_session, repo), repo, max_pages=10)
        stats = await sync_contributors(db_session, fetcher_for(http, db_session, repo), repo, max_pages=1)

    assert stats.truncated and stats.changed is False
    assert await contributors_of(db_session, repo) == [(1, "user1")]


@respx.mock
async def test_a_failed_read_leaves_no_etags_behind(db_session: AsyncSession) -> None:
    """A run that fails still commits (finish_run). ETags stored by the pages that
    did answer would make the next sync see all-304 and keep a stale list."""
    repo = await make_repo(db_session)
    respx.get(f"{BASE}/contributors", params={"page": "2"}).mock(
        return_value=httpx.Response(422, json={"message": "nope"}, headers=rate_limit_headers())
    )
    respx.get(f"{BASE}/contributors").mock(return_value=page([user(1, 9)], etag='W/"p1"', next_page=2))
    async with httpx.AsyncClient() as http:
        with pytest.raises(GithubError):
            await sync_contributors(db_session, fetcher_for(http, db_session, repo), repo, max_pages=10)

    stored = await db_session.scalar(select(func.count()).select_from(EtagCache).where(EtagCache.repository_id == repo.id))
    assert stored == 0
```

Respx route matching: a route registered with `params={"page": "2"}` must be registered **before** the catch-all for the same path (respx matches in registration order), exactly as written above. If respx in this repo's version matches the `page=2` URL against the param-less route first anyway, register both with explicit `params` (page one has no `page` param: match it with `respx.get(url__regex=rf"{BASE}/contributors\?anon=1&per_page=100$")`).

- [ ] **Step 3: Run them to verify they fail**

Run: `cd api && set -a && . ../.env && set +a && uv run pytest -q tests/test_snapshot_sync.py`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.services.snapshot'`.

- [ ] **Step 4: Implement `api/app/services/snapshot.py`**

```python
"""Languages and contributors: snapshots of the repository as a whole.

Neither endpoint has an "updated since", so neither can be synced by watermark.
Each is replaced whole, and `repository_snapshot_status` records the answer --
including the two ways there can be no data (findings §11): an empty repository
(204) and one GitHub refuses to list (403 "too large").

The contributor list is paged and each page carries its own ETag. A 304 on page
one says nothing about the last page, which is where a new one-commit contributor
lands, so only *every page* 304 means unchanged. When some page changed, the
pages that answered 304 have no body to rebuild from (the cache holds ETags, not
payloads), so the list is read again from the start, unconditionally.

Both reads run inside a savepoint. A sync that fails still commits its run row,
and ETags stored by the pages that did answer would otherwise survive the failure
-- leaving every later sync an all-304 answer and a stale list.
"""

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.github.errors import ResourceTooLargeError
from app.github.pagination import paginate
from app.github.rest import RestFetcher
from app.models import (
    Repository,
    RepositoryContributor,
    RepositoryLanguage,
    RepositorySnapshotStatus,
)
from app.services.actors import upsert_actors
from app.services.issues import parse_rest_actor

PER_PAGE = 100
LANGUAGES = "languages"
CONTRIBUTORS = "contributors"


@dataclass
class SnapshotStats:
    requests: int = 0
    not_modified: int = 0
    changed: bool = False
    count: int | None = None
    unavailable: str | None = None
    truncated: list[str] = field(default_factory=list)

    def as_json(self) -> dict[str, Any]:
        return {
            "requests": self.requests,
            "not_modified": self.not_modified,
            "changed": self.changed,
            "count": self.count,
            "unavailable": self.unavailable,
        }


async def _set_status(
    session: AsyncSession, repository_id: int, resource: str, reason: str | None
) -> None:
    from sqlalchemy import func

    await session.execute(
        insert(RepositorySnapshotStatus)
        .values(repository_id=repository_id, resource=resource, unavailable_reason=reason)
        .on_conflict_do_update(
            index_elements=[RepositorySnapshotStatus.repository_id, RepositorySnapshotStatus.resource],
            set_={"unavailable_reason": reason, "fetched_at": func.now()},
        )
    )


async def sync_languages(
    session: AsyncSession, fetcher: RestFetcher, repository: Repository
) -> SnapshotStats:
    stats = SnapshotStats()
    result = await fetcher.get(f"/repos/{repository.owner}/{repository.name}/languages")
    stats.requests += 1
    if result.not_modified:
        stats.not_modified += 1
        return stats

    payload = result.payload if isinstance(result.payload, dict) else {}
    rows = [
        {"repository_id": repository.id, "language": str(language), "bytes": count}
        for language, count in payload.items()
        if isinstance(count, int) and count > 0
    ]
    await session.execute(
        delete(RepositoryLanguage).where(RepositoryLanguage.repository_id == repository.id)
    )
    if rows:
        await session.execute(insert(RepositoryLanguage).values(rows))
    stats.changed = True
    stats.count = len(rows)
    stats.unavailable = None if rows else "none_detected"
    await _set_status(session, repository.id, LANGUAGES, stats.unavailable)
    return stats


@dataclass
class _Read:
    entries: list[dict[str, Any]] = field(default_factory=list)
    pages: int = 0
    not_modified_pages: int = 0
    truncated: bool = False


async def _read_contributors(
    fetcher: RestFetcher, repository: Repository, *, max_pages: int, conditional: bool
) -> _Read:
    read = _Read()
    async for page in paginate(
        fetcher,
        f"/repos/{repository.owner}/{repository.name}/contributors",
        params={"anon": "1", "per_page": PER_PAGE},
        max_pages=max_pages,
        conditional=conditional,
    ):
        read.pages += 1
        if page.not_modified:
            read.not_modified_pages += 1
        read.entries.extend(e for e in page.items if isinstance(e, dict))
        read.truncated = read.truncated or page.truncated
    return read


async def _replace_contributors(
    session: AsyncSession, repository: Repository, entries: list[dict[str, Any]]
) -> None:
    linked = [a for a in (parse_rest_actor(e) for e in entries if e.get("type") != "Anonymous") if a]
    actor_ids = await upsert_actors(session, linked)

    rows = []
    for position, entry in enumerate(entries, start=1):
        contributions = entry.get("contributions")
        row: dict[str, Any] = {
            "repository_id": repository.id,
            "position": position,
            "actor_id": None,
            "anonymous_name": None,
            "anonymous_email": None,
            "contributions": contributions if isinstance(contributions, int) else 0,
        }
        if entry.get("type") == "Anonymous":
            row["anonymous_name"] = entry.get("name") or None
            row["anonymous_email"] = entry.get("email") or None
        else:
            actor = parse_rest_actor(entry)
            row["actor_id"] = actor_ids.get(actor.node_id) if actor else None
        rows.append(row)

    await session.execute(
        delete(RepositoryContributor).where(RepositoryContributor.repository_id == repository.id)
    )
    if rows:
        await session.execute(insert(RepositoryContributor).values(rows))


async def sync_contributors(
    session: AsyncSession, fetcher: RestFetcher, repository: Repository, *, max_pages: int
) -> SnapshotStats:
    stats = SnapshotStats()
    try:
        async with session.begin_nested():
            read = await _read_contributors(fetcher, repository, max_pages=max_pages, conditional=True)
            stats.requests += read.pages
            stats.not_modified += read.not_modified_pages

            if read.pages and read.not_modified_pages == read.pages:
                return stats  # every page confirmed: unchanged
            if read.not_modified_pages:
                read = await _read_contributors(
                    fetcher, repository, max_pages=max_pages, conditional=False
                )
                stats.requests += read.pages
            if read.truncated:
                # Half a ranking presented as the ranking is worse than the last whole one.
                stats.truncated.append(f"contributors page cap of {max_pages} reached")
                return stats

            await _replace_contributors(session, repository, read.entries)
            stats.changed = True
            stats.count = len(read.entries)
            stats.unavailable = None if read.entries else "empty_repository"
            await _set_status(session, repository.id, CONTRIBUTORS, stats.unavailable)
    except ResourceTooLargeError:
        # It can never be refreshed again, so keeping the old list would be
        # keeping a list that is silently and permanently stale.
        await session.execute(
            delete(RepositoryContributor).where(RepositoryContributor.repository_id == repository.id)
        )
        await _set_status(session, repository.id, CONTRIBUTORS, "too_large")
        stats.changed = True
        stats.count = 0
        stats.unavailable = "too_large"
    return stats
```

Notes for the implementer:
- `return` inside `async with session.begin_nested()` commits the savepoint (no exception) — intended: the 304 path stored nothing, the truncated path stored ETags for pages it did read, which is acceptable because the next run reads conditionally again and replaces only on a complete read. If the truncated test shows otherwise, raise a private exception to roll the savepoint back instead.
- Move the `func` import to the module top (it is inline above only to keep the snippet short).
- Insert batches: 989 rows × 6 columns is well under Postgres's 65,535-parameter limit; if `max_pages` were ever raised past ~100, chunk the insert.

- [ ] **Step 5: Run the tests**

Run: `cd api && set -a && . ../.env && set +a && uv run pytest -q tests/test_snapshot_sync.py`
Expected: PASS (9 tests).

- [ ] **Step 6: Commit**

```bash
git add api/app/services/snapshot.py api/tests/test_snapshot_sync.py api/tests/github_mocks.py
git commit -m "feat(api): sync languages and contributors as snapshots"
```

---

### Task 5: Wire the snapshot into sync, replay, and the recorded fixture

**Files:**
- Modify: `api/app/services/sync.py` (docstring + `run_sync` after the metadata step), `api/app/fixture_replay.py`, `api/scripts/record_fixture.py`, `api/tests/fixtures/pydantic-pydantic.json.gz`, `api/tests/test_fixture_replay.py`
- Test: `api/tests/test_sync.py`, `api/tests/test_fixture_replay.py`

**Interfaces:**
- Consumes: Task 4 `sync_languages`, `sync_contributors`, `SnapshotStats`.
- Produces: `run_sync` stats JSON has `resources.languages` and `resources.contributors`; `ReplayStats` gains `languages: int` and `contributors: int`; the bundle gains keys `languages` (dict), `contributors` (list) and `recorded_at` (dict resource → ISO date).

- [ ] **Step 1: Write the failing tests**

Append to `api/tests/test_sync.py` (it already has `respx`, `mock_quiet_resources`, `sign_in_and_add`, `client` fixtures):

```python
@respx.mock
async def test_a_sync_records_languages_and_contributors(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    mock_sign_in()
    respx.get("https://api.github.com/repos/encode/httpx").mock(
        return_value=httpx.Response(200, json=repo_payload(), headers=limits())
    )
    repo_id = await sign_in_and_add(client)
    run = (await client.post(f"/api/repositories/{repo_id}/sync")).json()

    assert run["status"] == "succeeded"
    assert run["stats"]["resources"]["languages"]["unavailable"] == "none_detected"
    assert run["stats"]["resources"]["contributors"]["unavailable"] == "empty_repository"


@respx.mock
async def test_too_large_contributors_do_not_fail_the_run(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    mock_sign_in()
    routes = mock_quiet_resources()
    routes["contributors"].mock(
        return_value=httpx.Response(
            403,
            json={"message": "The history or contributor list is too large to list contributors for this repository via the API."},
            headers=limits(),
        )
    )
    respx.get("https://api.github.com/repos/encode/httpx").mock(
        return_value=httpx.Response(200, json=repo_payload(), headers=limits())
    )
    repo_id = await sign_in_and_add(client)
    run = (await client.post(f"/api/repositories/{repo_id}/sync")).json()

    assert run["status"] == "succeeded"
    assert run["stats"]["resources"]["contributors"]["unavailable"] == "too_large"
```

Read `mock_sign_in` in this file first: it already calls `mock_quiet_resources()`. In the second test, calling it again would register a *second* contributors route (see the `github_mocks` docstring). Instead, refactor `mock_sign_in` to return the routes dict from its `mock_quiet_resources()` call and use that: `routes = mock_sign_in()`.

Append to `api/tests/test_fixture_replay.py`:

```python
async def test_the_recording_includes_languages_and_contributors(db_session: AsyncSession) -> None:
    _, stats = await ingest_bundle(db_session, load_bundle(), added_by=None)
    assert stats.languages >= 3          # pydantic is Python + Rust + more
    assert stats.contributors >= 800     # 817 when measured on 2026-10-09
```

(Use whatever imports and names the existing tests in that file use.)

- [ ] **Step 2: Run them to verify they fail**

Run: `cd api && set -a && . ../.env && set +a && uv run pytest -q tests/test_sync.py tests/test_fixture_replay.py`
Expected: FAIL — `KeyError: 'languages'` / `AttributeError: 'ReplayStats' object has no attribute 'languages'`.

- [ ] **Step 3: Call the snapshot step in `run_sync`**

In `api/app/services/sync.py`, import `from app.services.snapshot import sync_contributors, sync_languages`, update the module docstring's first paragraph to mention the snapshot resources, and after `await touch_cursor(session, repository.id, "repository", datetime.now(UTC))` add:

```python
            languages = await sync_languages(session, fetcher, repository)
            stats.resources["languages"] = languages.as_json()
            stats.requests += languages.requests
            stats.not_modified += languages.not_modified

            contributors = await sync_contributors(
                session, fetcher, repository, max_pages=max_pages
            )
            stats.resources["contributors"] = contributors.as_json()
            stats.requests += contributors.requests
            stats.not_modified += contributors.not_modified
            stats.truncated.extend(contributors.truncated)
```

- [ ] **Step 4: Replay support**

In `api/app/fixture_replay.py`:

```python
    async def get(
        self,
        path: str,
        *,
        params: Any = None,
        interactive: bool = False,
        conditional: bool = True,
    ) -> FetchResult:
        payload: Any = []
        if path.endswith("/issues"):
            payload = self._bundle["issues"]
        elif path.endswith("/commits"):
            payload = self._bundle["commits"]
        elif path.endswith("/languages"):
            payload = self._bundle.get("languages", {})
        elif path.endswith("/contributors"):
            payload = self._bundle.get("contributors", [])
        return FetchResult(200, False, payload, httpx.Headers({}), 1)
```

Add `languages: int` and `contributors: int` to `ReplayStats`, and in `ingest_bundle` after the commits sync:

```python
    languages = await sync_languages(session, rest, repository)
    contributors = await sync_contributors(session, rest, repository, max_pages=1)
```

and pass `languages=languages.count or 0, contributors=contributors.count or 0` into `ReplayStats(...)`.

- [ ] **Step 5: Recorder `--extend`**

In `api/scripts/record_fixture.py`, update the docstring's run line to also show `... record_fixture.py --extend`, and insert before `with httpx.Client(timeout=60.0) as client:`:

```python
# Fields ingestion reads from a /contributors entry. The full entries carry a
# dozen API URLs each, and 800 of them would push the fixture past the
# repository's 512KB file limit for data nothing reads.
CONTRIBUTOR_FIELDS = ("login", "id", "node_id", "avatar_url", "type", "contributions", "name", "email")


def extend() -> None:
    """Add /languages and /contributors to the existing recording.

    The pull requests, issues and commits are left exactly as recorded, so the
    Phase 3 golden numbers do not move. `recorded_at` says which parts are newer.
    """
    import datetime

    bundle = json.loads(gzip.decompress(OUT.read_bytes()))
    with httpx.Client(timeout=60.0) as client:
        languages = client.get(
            f"https://api.github.com/repos/{OWNER}/{NAME}/languages", headers=rest_headers
        ).json()
        contributors: list[Any] = []
        url: str | None = (
            f"https://api.github.com/repos/{OWNER}/{NAME}/contributors?anon=1&per_page=100"
        )
        while url:
            response = client.get(url, headers=rest_headers)
            contributors.extend(
                {k: e[k] for k in CONTRIBUTOR_FIELDS if k in e} for e in response.json()
            )
            url = response.links.get("next", {}).get("url")
    today = datetime.date.today().isoformat()
    bundle["languages"] = languages
    bundle["contributors"] = contributors
    recorded = bundle.setdefault("recorded_at", {})
    recorded.setdefault("pull_requests", "2026-08-31")
    recorded.setdefault("issues", "2026-08-31")
    recorded.setdefault("commits", "2026-08-31")
    recorded["languages"] = today
    recorded["contributors"] = today
    OUT.write_bytes(gzip.compress(json.dumps(bundle).encode(), 9))
    anonymous = sum(1 for c in contributors if c.get("type") == "Anonymous")
    print(
        f"extended {OUT.name} ({OUT.stat().st_size / 1024:.0f} KB): "
        f"{len(languages)} languages, {len(contributors)} contributors ({anonymous} anonymous)"
    )


if "--extend" in sys.argv:
    extend()
    sys.exit(0)
```

- [ ] **Step 6: Record**

Run: `cd api && GH_TOKEN=$(gh auth token) uv run python scripts/record_fixture.py --extend`
Expected: prints roughly `9 languages, 817 contributors (359 anonymous)` and a size **under 512 KB**. If it is over, stop and report — do not drop entries.

- [ ] **Step 7: Run the tests**

Run: `cd api && set -a && . ../.env && set +a && uv run pytest -q tests/test_sync.py tests/test_fixture_replay.py tests/test_fixture_sync.py tests/test_metrics_golden.py`
Expected: PASS — the golden metrics test must pass **unchanged** (the PR/issue/commit slice did not move).

- [ ] **Step 8: Commit**

```bash
git add api/app/services/sync.py api/app/fixture_replay.py api/scripts/record_fixture.py api/tests/fixtures/pydantic-pydantic.json.gz api/tests/test_sync.py api/tests/test_fixture_replay.py
git commit -m "feat(api): sync languages and contributors in every run; add them to the recorded fixture"
```

---

### Task 6: Contributor queries — all time and in the window

**Files:**
- Create: `api/app/metrics/contributors.py`
- Modify: `api/tests/metrics_factory.py` (`commit(..., name=...)`, `contributor(...)`, `snapshot_status(...)`)
- Test: `api/tests/test_contributors.py` (create)

**Interfaces:**
- Consumes: Task 1 models; `app.metrics.bots.is_human`, `BOT_EMAIL_LIKE`; `Window`.
- Produces (all frozen dataclasses):
  - `AllTimeEntry(position: int, login: str | None, name: str | None, avatar_url: str | None, anonymous: bool, is_bot: bool, contributions: int)`
  - `AllTime(items: list[AllTimeEntry], total: int, anonymous_count: int, unavailable: str | None)`
  - `Activity(commits: int = 0, prs_opened: int = 0, prs_merged: int = 0, reviews: int = 0)` with `.total`
  - `WindowPerson(login: str, avatar_url: str | None, email_only: bool, activity: Activity)`
  - `ContributorsReport(all_time: AllTime, people: list[WindowPerson], bot_activity: Activity)`
  - `async def contributors_report(session, repo_id: int, window: Window, logins: frozenset[str]) -> ContributorsReport`

- [ ] **Step 1: Extend the factory**

In `api/tests/metrics_factory.py`, add `name: str | None = None` to `commit(...)` and pass `author_name=name`. Import `RepositoryContributor, RepositorySnapshotStatus` and add:

```python
    async def contributor(
        self,
        repo: Repository,
        position: int,
        contributions: int,
        *,
        actor: GithubActor | None = None,
        name: str | None = None,
        email: str | None = None,
    ) -> RepositoryContributor:
        return await self._add(
            RepositoryContributor(
                repository_id=repo.id,
                position=position,
                actor_id=actor.id if actor else None,
                anonymous_name=name,
                anonymous_email=email,
                contributions=contributions,
            )
        )

    async def snapshot_status(
        self, repo: Repository, resource: str, reason: str | None = None
    ) -> RepositorySnapshotStatus:
        return await self._add(
            RepositorySnapshotStatus(
                repository_id=repo.id, resource=resource, unavailable_reason=reason
            )
        )
```

- [ ] **Step 2: Write the failing tests**

Create `api/tests/test_contributors.py`:

```python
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

    assert (await contributors_report(db_session, fresh.id, WINDOW, LOGINS)).all_time.unavailable == "not_synced"
    assert (await contributors_report(db_session, huge.id, WINDOW, LOGINS)).all_time.unavailable == "too_large"


async def test_window_counts_each_kind_on_its_own_timestamp(db_session: AsyncSession) -> None:
    b = Builder(db_session)
    repo = await b.repo()
    alice = await b.actor("alice")
    bob = await b.actor("bob")
    await b.commit(repo, T0 + H, author=alice)
    await b.commit(repo, T0 + H, author=alice, merge=True)            # merges excluded
    await b.commit(repo, T0 - H, author=alice)                        # before the window
    opened_here = await b.pr(repo, 1, author=alice, created=T0 + H)   # opened, still open
    merged_here = await b.pr(repo, 2, author=alice, created=T0 - 48 * H, merged=T0 + 2 * H)
    await b.review(merged_here, bob, T0 + H)                          # bob reviews alice
    await b.review(merged_here, alice, T0 + H)                        # self-review: not counted
    await b.review(opened_here, bob, T0 + timedelta(days=7))          # == until: excluded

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
```

- [ ] **Step 3: Run them to verify they fail**

Run: `cd api && set -a && . ../.env && set +a && uv run pytest -q tests/test_contributors.py`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.metrics.contributors'`.

- [ ] **Step 4: Implement `api/app/metrics/contributors.py`**

```python
"""Who contributed to a repository.

Two views, answered together so they cannot disagree about who is a bot:

- **All time** is GitHub's own ranking from /contributors (commits only, all
  history), stored by the snapshot sync. Bots stay in it, flagged, because
  hiding part of GitHub's ranking would misreport it.
- **In the window** counts four kinds of activity from data the sync already
  holds, each on the timestamp the count is about, `[since, until)`. Bots are
  excluded and summed separately, as Phase 3 counts bot-authored PRs.

Identity: a linked commit belongs to its account whatever email it used; an
unlinked one is grouped by lower-cased email and shown by the commit's author
name. The email itself is never returned.
"""

from collections import defaultdict
from dataclasses import dataclass, field, replace
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.metrics.bots import BOT_EMAIL_LIKE, is_human
from app.metrics.window import Window
from app.models import (
    Commit,
    GithubActor,
    PullRequest,
    RepositoryContributor,
    RepositorySnapshotStatus,
    Review,
)


@dataclass(frozen=True)
class AllTimeEntry:
    position: int
    login: str | None
    name: str | None
    avatar_url: str | None
    anonymous: bool
    is_bot: bool
    contributions: int


@dataclass(frozen=True)
class AllTime:
    items: list[AllTimeEntry]
    total: int
    anonymous_count: int
    unavailable: str | None


@dataclass(frozen=True)
class Activity:
    commits: int = 0
    prs_opened: int = 0
    prs_merged: int = 0
    reviews: int = 0

    @property
    def total(self) -> int:
        return self.commits + self.prs_opened + self.prs_merged + self.reviews


@dataclass(frozen=True)
class WindowPerson:
    login: str
    avatar_url: str | None
    email_only: bool
    activity: Activity


@dataclass(frozen=True)
class ContributorsReport:
    all_time: AllTime
    people: list[WindowPerson]
    bot_activity: Activity = field(default_factory=Activity)


async def _all_time(session: AsyncSession, repo_id: int, logins: frozenset[str]) -> AllTime:
    status = await session.get(RepositorySnapshotStatus, (repo_id, "contributors"))
    actor = aliased(GithubActor)
    email = func.lower(RepositoryContributor.anonymous_email)
    bot = or_(
        and_(RepositoryContributor.actor_id.is_not(None), ~is_human(actor, logins)),
        and_(email.is_not(None), email.like(BOT_EMAIL_LIKE)),
    )
    rows = await session.execute(
        select(
            RepositoryContributor.position,
            RepositoryContributor.actor_id,
            actor.login,
            actor.avatar_url,
            RepositoryContributor.anonymous_name,
            RepositoryContributor.contributions,
            bot.label("bot"),
        )
        .outerjoin(actor, actor.id == RepositoryContributor.actor_id)
        .where(RepositoryContributor.repository_id == repo_id)
        .order_by(RepositoryContributor.position)
    )
    items = [
        AllTimeEntry(
            position=position,
            login=login,
            name=None if actor_id else name,
            avatar_url=avatar,
            anonymous=actor_id is None,
            is_bot=bool(is_bot),
            contributions=contributions,
        )
        for position, actor_id, login, avatar, name, contributions, is_bot in rows.all()
    ]
    return AllTime(
        items=items,
        total=len(items),
        anonymous_count=sum(1 for i in items if i.anonymous),
        unavailable="not_synced" if status is None else status.unavailable_reason,
    )


Key = tuple[str, Any]  # ("actor", actor_id) or ("email", lower-cased email)


async def _window(
    session: AsyncSession, repo_id: int, window: Window, logins: frozenset[str]
) -> tuple[list[WindowPerson], Activity]:
    counts: dict[Key, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    bots: dict[str, int] = defaultdict(int)
    names: dict[Key, str] = {}

    # Commits, on authored_at; merges excluded (as commit frequency).
    author = aliased(GithubActor)
    email = func.nullif(func.lower(Commit.author_email), "")
    bot_email = and_(email.is_not(None), email.like(BOT_EMAIL_LIKE))
    human = and_(or_(Commit.author_id.is_(None), is_human(author, logins)), ~bot_email)
    commit_rows = await session.execute(
        select(Commit.author_id, email, human.label("human"), func.max(Commit.author_name), func.count())
        .select_from(Commit)
        .outerjoin(author, author.id == Commit.author_id)
        .where(
            Commit.repository_id == repo_id,
            Commit.is_merge.is_(False),
            Commit.authored_at >= window.since,
            Commit.authored_at < window.until,
        )
        .group_by(Commit.author_id, email, human)
    )
    for author_id, address, is_person, name, n in commit_rows.all():
        if author_id is None and address is None:
            continue  # unattributed: nobody to show
        if not is_person:
            bots["commits"] += n
            continue
        key: Key = ("actor", author_id) if author_id is not None else ("email", address)
        counts[key]["commits"] += n
        if key[0] == "email" and name:
            names[key] = name

    # Pull requests opened (created_at) and merged (merged_at), by author.
    pr_author = aliased(GithubActor)
    pr_human = is_human(pr_author, logins)
    for column, kind in ((PullRequest.created_at, "prs_opened"), (PullRequest.merged_at, "prs_merged")):
        rows = await session.execute(
            select(PullRequest.author_id, pr_human.label("human"), func.count())
            .join(pr_author, pr_author.id == PullRequest.author_id)  # deleted authors: no one to show
            .where(
                PullRequest.repository_id == repo_id,
                column >= window.since,
                column < window.until,
            )
            .group_by(PullRequest.author_id, pr_human)
        )
        for author_id, is_person, n in rows.all():
            if is_person:
                counts[("actor", author_id)][kind] += n
            else:
                bots[kind] += n

    # Reviews given (submitted_at), any state, never on one's own pull request.
    reviewer = aliased(GithubActor)
    review_human = is_human(reviewer, logins)
    rows = await session.execute(
        select(Review.reviewer_id, review_human.label("human"), func.count())
        .join(PullRequest, PullRequest.id == Review.pull_request_id)
        .join(reviewer, reviewer.id == Review.reviewer_id)
        .where(
            PullRequest.repository_id == repo_id,
            Review.submitted_at >= window.since,
            Review.submitted_at < window.until,
            or_(PullRequest.author_id.is_(None), Review.reviewer_id != PullRequest.author_id),
        )
        .group_by(Review.reviewer_id, review_human)
    )
    for reviewer_id, is_person, n in rows.all():
        if is_person:
            counts[("actor", reviewer_id)]["reviews"] += n
        else:
            bots["reviews"] += n

    actor_ids = [k[1] for k in counts if k[0] == "actor"]
    actors = {
        a.id: a
        for a in (
            await session.scalars(select(GithubActor).where(GithubActor.id.in_(actor_ids)))
        ).all()
    } if actor_ids else {}

    people = []
    for key, kinds in counts.items():
        activity = Activity(**kinds)
        if key[0] == "actor":
            a = actors[key[1]]
            people.append(WindowPerson(login=a.login, avatar_url=a.avatar_url, email_only=False, activity=activity))
        else:
            people.append(
                WindowPerson(
                    login=names.get(key, "Unknown author"), avatar_url=None, email_only=True, activity=activity
                )
            )
    people.sort(key=lambda p: (-p.activity.total, p.login.lower()))
    return people, Activity(**bots)


async def contributors_report(
    session: AsyncSession, repo_id: int, window: Window, logins: frozenset[str]
) -> ContributorsReport:
    all_time = await _all_time(session, repo_id, logins)
    people, bot_activity = await _window(session, repo_id, window, logins)
    return ContributorsReport(all_time=all_time, people=people, bot_activity=bot_activity)
```

Remove the unused `replace` import if ruff flags it. If ruff/format reflow lines, accept its output.

- [ ] **Step 5: Run the tests**

Run: `cd api && set -a && . ../.env && set +a && uv run pytest -q tests/test_contributors.py && cd .. && make lint-api`
Expected: PASS, lint clean.

- [ ] **Step 6: Break-it check** (per `docs/test-plan.md`)

Temporarily delete the `or_(PullRequest.author_id.is_(None), Review.reviewer_id != PullRequest.author_id)` condition, run `test_window_counts_each_kind_on_its_own_timestamp`, see it FAIL, restore it, see it PASS. Do the same with `Commit.is_merge.is_(False)`.

- [ ] **Step 7: Commit**

```bash
git add api/app/metrics/contributors.py api/tests/test_contributors.py api/tests/metrics_factory.py
git commit -m "feat(api): contributor ranking and in-window activity"
```

---

### Task 7: Endpoints — `/overview` and `/contributors`

**Files:**
- Create: `api/app/routers/overview.py`
- Modify: `api/app/main.py` (register router after `metrics.router`)
- Test: `api/tests/test_overview_endpoint.py` (create)

**Interfaces:**
- Consumes: Task 6 `contributors_report`; `authorized_repository`; `Window`, `WindowError`; `bot_logins()`.
- Produces: `GET /api/repositories/{id}/overview` and `GET /api/repositories/{id}/contributors?since&until`, JSON exactly as in the spec's API section (field names below are the contract the web uses).

- [ ] **Step 1: Write the failing tests**

Create `api/tests/test_overview_endpoint.py`:

```python
"""GET /overview and /contributors: access, validation, shape, and no emails."""

from datetime import UTC, datetime

import httpx
import respx
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Repository, RepositoryLanguage
from tests.metrics_factory import T0, Builder
from tests.test_metrics_endpoint import _signed_in_with_repo


async def test_both_require_a_session(client: httpx.AsyncClient) -> None:
    assert (await client.get("/api/repositories/1/overview")).status_code == 401
    assert (await client.get("/api/repositories/1/contributors")).status_code == 401


@respx.mock
async def test_unknown_repositories_are_404(client: httpx.AsyncClient) -> None:
    await _signed_in_with_repo(client)
    assert (await client.get("/api/repositories/999999/overview")).status_code == 404
    assert (await client.get("/api/repositories/999999/contributors")).status_code == 404


@respx.mock
async def test_a_bad_window_is_a_422(client: httpx.AsyncClient) -> None:
    repo_id = await _signed_in_with_repo(client)
    same = "2026-08-01T00:00:00Z"
    response = await client.get(
        f"/api/repositories/{repo_id}/contributors", params={"since": same, "until": same}
    )
    assert response.status_code == 422


@respx.mock
async def test_a_never_synced_repository_says_so(client: httpx.AsyncClient) -> None:
    repo_id = await _signed_in_with_repo(client)
    overview = (await client.get(f"/api/repositories/{repo_id}/overview")).json()
    assert overview["summary"]["owner"] == "encode"
    assert overview["languages"] == {"items": [], "total_bytes": 0, "unavailable": "not_synced"}
    contributors = (await client.get(f"/api/repositories/{repo_id}/contributors")).json()
    assert contributors["all_time"]["unavailable"] == "not_synced"
    assert contributors["window"]["people"] == []


@respx.mock
async def test_languages_come_with_shares_largest_first(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    repo_id = await _signed_in_with_repo(client)
    db_session.add_all([
        RepositoryLanguage(repository_id=repo_id, language="Rust", bytes=250),
        RepositoryLanguage(repository_id=repo_id, language="Python", bytes=750),
    ])
    b = Builder(db_session)
    repo = await db_session.get(Repository, repo_id)
    assert repo is not None
    await b.snapshot_status(repo, "languages")

    body = (await client.get(f"/api/repositories/{repo_id}/overview")).json()
    assert body["languages"] == {
        "items": [
            {"language": "Python", "bytes": 750, "share": 0.75},
            {"language": "Rust", "bytes": 250, "share": 0.25},
        ],
        "total_bytes": 1000,
        "unavailable": None,
    }


@respx.mock
async def test_no_email_ever_leaves_the_api(client: httpx.AsyncClient, db_session: AsyncSession) -> None:
    repo_id = await _signed_in_with_repo(client)
    repo = await db_session.get(Repository, repo_id)
    assert repo is not None
    b = Builder(db_session)
    await b.contributor(repo, 1, 4, name="Ann", email="ann@example.com")
    await b.snapshot_status(repo, "contributors")
    await b.commit(repo, T0, email="dev@example.com", name="Dev")

    response = await client.get(
        f"/api/repositories/{repo_id}/contributors",
        params={"since": "2026-08-01T00:00:00Z", "until": "2026-08-31T00:00:00Z"},
    )
    assert response.status_code == 200
    assert "@example.com" not in response.text
    body = response.json()
    assert body["all_time"]["items"][0] == {
        "position": 1, "login": None, "name": "Ann", "avatar_url": None,
        "anonymous": True, "is_bot": False, "contributions": 4,
    }
    assert body["window"]["people"][0]["login"] == "Dev"
    assert body["window"]["people"][0]["email_only"] is True
```

- [ ] **Step 2: Run them to verify they fail**

Run: `cd api && set -a && . ../.env && set +a && uv run pytest -q tests/test_overview_endpoint.py`
Expected: FAIL — 404 on the new paths.

- [ ] **Step 3: Implement `api/app/routers/overview.py`**

```python
"""What a repository is, and who works on it.

Two endpoints rather than one: the summary and languages do not depend on the
window, and the page re-asks for contributors each time the window changes.
Both go through `authorized_repository`, like every endpoint that reads
repository data. Neither ever returns an email address.
"""

from datetime import datetime
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import RequiredSession
from app.db import get_session
from app.github.deps import get_http
from app.metrics.bots import bot_logins
from app.metrics.contributors import Activity, contributors_report
from app.metrics.window import Window, WindowError
from app.models import RepositoryLanguage, RepositorySnapshotStatus
from app.routers.repositories import authorized_repository

router = APIRouter(prefix="/api/repositories", tags=["overview"])


class SummaryOut(BaseModel):
    owner: str
    name: str
    description: str | None
    homepage: str | None
    stars: int | None
    forks: int | None
    watchers: int | None
    open_issues_and_prs: int | None
    license_spdx: str | None
    topics: list[str]
    archived: bool | None
    primary_language: str | None
    github_created_at: datetime | None
    pushed_at: datetime | None
    last_synced_at: datetime | None


class LanguageOut(BaseModel):
    language: str
    bytes: int
    share: float


class LanguagesOut(BaseModel):
    items: list[LanguageOut]
    total_bytes: int
    unavailable: str | None


class OverviewOut(BaseModel):
    summary: SummaryOut
    languages: LanguagesOut


class AllTimeItemOut(BaseModel):
    position: int
    login: str | None
    name: str | None
    avatar_url: str | None
    anonymous: bool
    is_bot: bool
    contributions: int


class AllTimeOut(BaseModel):
    items: list[AllTimeItemOut]
    total: int
    anonymous_count: int
    unavailable: str | None


class ActivityOut(BaseModel):
    commits: int
    prs_opened: int
    prs_merged: int
    reviews: int

    @classmethod
    def of(cls, a: Activity) -> ActivityOut:
        return cls(commits=a.commits, prs_opened=a.prs_opened, prs_merged=a.prs_merged, reviews=a.reviews)


class PersonOut(ActivityOut):
    login: str
    avatar_url: str | None
    email_only: bool


class WindowOut(BaseModel):
    people: list[PersonOut]
    bot_activity: ActivityOut


class ContributorsOut(BaseModel):
    since: datetime
    until: datetime
    all_time: AllTimeOut
    window: WindowOut


@router.get("/{repository_id}/overview", response_model=OverviewOut)
async def get_overview(
    repository_id: int,
    user_session: RequiredSession,
    db: Annotated[AsyncSession, Depends(get_session)],
    http: Annotated[httpx.AsyncClient, Depends(get_http)],
) -> OverviewOut:
    repository, _ = await authorized_repository(repository_id, user_session, db, http)
    rows = (
        await db.scalars(
            select(RepositoryLanguage)
            .where(RepositoryLanguage.repository_id == repository.id)
            .order_by(RepositoryLanguage.bytes.desc(), RepositoryLanguage.language)
        )
    ).all()
    total = sum(r.bytes for r in rows)
    status_row = await db.get(RepositorySnapshotStatus, (repository.id, "languages"))
    return OverviewOut(
        summary=SummaryOut(
            owner=repository.owner,
            name=repository.name,
            description=repository.description,
            homepage=repository.homepage,
            stars=repository.stars,
            forks=repository.forks,
            watchers=repository.watchers,
            open_issues_and_prs=repository.open_issues_and_prs,
            license_spdx=repository.license_spdx,
            topics=list(repository.topics or []),
            archived=repository.archived,
            primary_language=repository.primary_language,
            github_created_at=repository.github_created_at,
            pushed_at=repository.pushed_at,
            last_synced_at=repository.last_synced_at,
        ),
        languages=LanguagesOut(
            items=[
                # Computed here so the bar and the legend cannot disagree.
                LanguageOut(language=r.language, bytes=r.bytes, share=round(r.bytes / total, 4))
                for r in rows
            ],
            total_bytes=total,
            unavailable="not_synced" if status_row is None else status_row.unavailable_reason,
        ),
    )


@router.get("/{repository_id}/contributors", response_model=ContributorsOut)
async def get_contributors(
    repository_id: int,
    user_session: RequiredSession,
    db: Annotated[AsyncSession, Depends(get_session)],
    http: Annotated[httpx.AsyncClient, Depends(get_http)],
    since: datetime | None = None,
    until: datetime | None = None,
) -> ContributorsOut:
    try:
        window = Window.build(since, until)
    except WindowError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc

    repository, _ = await authorized_repository(repository_id, user_session, db, http)
    report = await contributors_report(db, repository.id, window, bot_logins())
    return ContributorsOut(
        since=window.since,
        until=window.until,
        all_time=AllTimeOut(
            items=[AllTimeItemOut(**vars(i)) for i in report.all_time.items],
            total=report.all_time.total,
            anonymous_count=report.all_time.anonymous_count,
            unavailable=report.all_time.unavailable,
        ),
        window=WindowOut(
            people=[
                PersonOut(
                    login=p.login,
                    avatar_url=p.avatar_url,
                    email_only=p.email_only,
                    **ActivityOut.of(p.activity).model_dump(),
                )
                for p in report.people
            ],
            bot_activity=ActivityOut.of(report.bot_activity),
        ),
    )
```

Register in `api/app/main.py`: import `overview` alongside the other routers and add `app.include_router(overview.router)` after `metrics.router`.

- [ ] **Step 4: Run the tests**

Run: `cd api && set -a && . ../.env && set +a && uv run pytest -q tests/test_overview_endpoint.py tests/test_metrics_endpoint.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add api/app/routers/overview.py api/app/main.py api/tests/test_overview_endpoint.py
git commit -m "feat(api): /overview and /contributors endpoints"
```

---

### Task 8: Golden file over the recording

**Files:**
- Modify: `api/tests/golden_support.py`, `api/tests/test_metrics_golden.py`, `api/tests/golden/pydantic-metrics.json`, `docs/test-plan.md`

**Interfaces:**
- Consumes: Task 5 fixture, Task 6 `contributors_report`.
- Produces: `build_golden` output gains keys `"overview"` (`{"languages": [[language, bytes], …]}`) and `"contributors"` (`{"all_time_top": [[position, login_or_name, is_bot, contributions] × first 30], "all_time_total", "anonymous_count", "window_people": [[login, commits, prs_opened, prs_merged, reviews], …], "bot_activity": {…}}`).

- [ ] **Step 1: Extend `build_golden`**

In `api/tests/golden_support.py`, import `select` from sqlalchemy, `RepositoryLanguage` from `app.models`, and `contributors_report` from `app.metrics.contributors`; at the end of `build_golden`, build the dict, then add:

```python
    languages = (
        await session.scalars(
            select(RepositoryLanguage)
            .where(RepositoryLanguage.repository_id == repository.id)
            .order_by(RepositoryLanguage.bytes.desc(), RepositoryLanguage.language)
        )
    ).all()
    report = await contributors_report(session, repository.id, GOLDEN_WINDOW, GOLDEN_LOGINS)
    golden["overview"] = {"languages": [[r.language, r.bytes] for r in languages]}
    golden["contributors"] = {
        "all_time_top": [
            [i.position, i.login or i.name, i.is_bot, i.contributions]
            for i in report.all_time.items[:30]
        ],
        "all_time_total": report.all_time.total,
        "anonymous_count": report.all_time.anonymous_count,
        "window_people": [
            [p.login, p.activity.commits, p.activity.prs_opened, p.activity.prs_merged, p.activity.reviews]
            for p in report.people
        ],
        "bot_activity": vars(report.bot_activity),
    }
    return golden
```

(Rename the existing `return {...}` to `golden = {...}`.)

- [ ] **Step 2: Make the golden test compare the new sections first**

In `api/tests/test_metrics_golden.py`, before `assert actual == expected`:

```python
    assert actual["overview"] == expected["overview"]
    assert actual["contributors"]["all_time_top"] == expected["contributors"]["all_time_top"]
    assert actual["contributors"]["window_people"] == expected["contributors"]["window_people"]
```

- [ ] **Step 3: Run it to verify it fails**

Run: `cd api && set -a && . ../.env && set +a && uv run pytest -q tests/test_metrics_golden.py`
Expected: FAIL — `KeyError: 'overview'`.

- [ ] **Step 4: Regenerate and review the diff**

Run: `cd api && set -a && . ../.env && set +a && uv run python scripts/update_golden.py && git diff --stat tests/golden`
Expected: only additions (`"overview"`, `"contributors"`); `git diff tests/golden | grep '^-' | grep -v '^---'` prints nothing. If any existing metric line changed, stop — the fixture extension moved data it must not.

- [ ] **Step 5: Spot-check against github.com**

Check five values by hand and record them in `docs/test-plan.md` under a new "## Phase 4" section, in the same table format as the Phase 3 spot checks:
1. The top three all-time contributors and their counts vs https://github.com/pydantic/pydantic/graphs/contributors (allow drift between the recording date and today; record both).
2. The language list and its order vs the repository sidebar.
3. Two window rows: pick one person from `window_people` and verify their merged-PR count in the golden window via `https://github.com/pydantic/pydantic/pulls?q=is:pr+is:merged+author:<login>+merged:2026-06-02..2026-08-30`.

- [ ] **Step 6: Run and commit**

Run: `cd api && set -a && . ../.env && set +a && uv run pytest -q tests/test_metrics_golden.py`
Expected: PASS.

```bash
git add api/tests/golden_support.py api/tests/test_metrics_golden.py api/tests/golden/pydantic-metrics.json docs/test-plan.md
git commit -m "test: golden languages and contributors over the recorded repository"
```

---

### Task 9: Web data layer — types, fetchers, hooks, test routes

**Files:**
- Modify: `web/src/lib/api.ts`, `web/src/test/render.tsx`
- Create: `web/src/hooks/useOverview.ts`, `web/src/hooks/useContributors.ts`, `web/src/lib/overview.ts`, `web/src/lib/overview.test.ts`

**Interfaces:**
- Produces (TypeScript):
  - Types `Unavailable = 'not_synced' | 'empty_repository' | 'too_large' | 'none_detected'`, `RepoSummary`, `LanguageShare`, `Overview`, `AllTimeItem`, `ActivityCounts`, `WindowPerson`, `ContributorsReport` (fields exactly as the API in Task 7).
  - `fetchOverview(id: number): Promise<Overview>`; `fetchContributors(id: number, days: number, now?: Date): Promise<ContributorsReport>`.
  - `useOverview(id: number)`, `useContributors(id: number, days: number)`.
  - `groupLanguages(items: LanguageShare[], threshold = 0.01): { language: string; share: number }[]` — items under the threshold folded into one trailing `"Other"`; `formatCount(n: number | null): string` (`null` → `'—'`, `12345` → `'12.3k'`, `999` → `'999'`); `UNAVAILABLE_TEXT: Record<Unavailable, string>`.
  - `render.tsx`: `RouteResponses` gains `overview?` and `contributors?`; exported fixtures `OVERVIEW` and `CONTRIBUTORS`.

- [ ] **Step 1: Write the failing test** — `web/src/lib/overview.test.ts`

```ts
import { describe, expect, it } from 'vitest'

import { formatCount, groupLanguages } from './overview'

describe('groupLanguages', () => {
  it('folds languages under 1% into Other, at the end', () => {
    const grouped = groupLanguages([
      { language: 'Python', bytes: 9700, share: 0.97 },
      { language: 'Rust', bytes: 250, share: 0.025 },
      { language: 'Makefile', bytes: 30, share: 0.003 },
      { language: 'Shell', bytes: 20, share: 0.002 },
    ])
    expect(grouped).toEqual([
      { language: 'Python', share: 0.97 },
      { language: 'Rust', share: 0.025 },
      { language: 'Other', share: 0.005 },
    ])
  })

  it('adds no Other when nothing is small', () => {
    expect(groupLanguages([{ language: 'Go', bytes: 1, share: 1 }])).toEqual([
      { language: 'Go', share: 1 },
    ])
  })
})

describe('formatCount', () => {
  it.each([
    [null, '—'],
    [0, '0'],
    [999, '999'],
    [12345, '12.3k'],
    [2_500_000, '2.5M'],
  ])('%s → %s', (n, text) => {
    expect(formatCount(n)).toBe(text)
  })
})
```

- [ ] **Step 2: Run it to verify it fails**

Run: `cd web && pnpm test -- --run src/lib/overview.test.ts`
Expected: FAIL — cannot resolve `./overview`.

- [ ] **Step 3: Implement**

Append to `web/src/lib/api.ts`:

```ts
export type Unavailable = 'not_synced' | 'empty_repository' | 'too_large' | 'none_detected'

export interface RepoSummary {
  owner: string
  name: string
  description: string | null
  homepage: string | null
  stars: number | null
  forks: number | null
  watchers: number | null
  open_issues_and_prs: number | null
  license_spdx: string | null
  topics: string[]
  archived: boolean | null
  primary_language: string | null
  github_created_at: string | null
  pushed_at: string | null
  last_synced_at: string | null
}

export interface LanguageShare {
  language: string
  bytes: number
  share: number
}

export interface Overview {
  summary: RepoSummary
  languages: { items: LanguageShare[]; total_bytes: number; unavailable: Unavailable | null }
}

export interface AllTimeItem {
  position: number
  login: string | null
  name: string | null
  avatar_url: string | null
  anonymous: boolean
  is_bot: boolean
  contributions: number
}

export interface ActivityCounts {
  commits: number
  prs_opened: number
  prs_merged: number
  reviews: number
}

export interface WindowPerson extends ActivityCounts {
  login: string
  avatar_url: string | null
  email_only: boolean
}

export interface ContributorsReport {
  since: string
  until: string
  all_time: {
    items: AllTimeItem[]
    total: number
    anonymous_count: number
    unavailable: Unavailable | null
  }
  window: { people: WindowPerson[]; bot_activity: ActivityCounts }
}

export async function fetchOverview(id: number): Promise<Overview> {
  const response = await fetch(`${API_BASE_URL}/api/repositories/${id}/overview`, {
    credentials: 'include',
  })
  return json<Overview>(response, 'Could not load the repository summary')
}

/** Same window as fetchMetrics, so the two sections always describe the same days. */
export async function fetchContributors(
  id: number,
  days: number,
  now: Date = new Date()
): Promise<ContributorsReport> {
  const since = new Date(now.getTime() - days * 86400_000).toISOString()
  const url = new URL(`/api/repositories/${id}/contributors`, API_BASE_URL)
  url.searchParams.set('since', since)
  const response = await fetch(url.toString(), { credentials: 'include' })
  return json<ContributorsReport>(response, 'Could not load contributors')
}
```

`web/src/hooks/useOverview.ts`:

```ts
import { useQuery } from '@tanstack/react-query'

import { fetchOverview } from '../lib/api'

export function useOverview(id: number) {
  return useQuery({
    queryKey: ['overview', id],
    queryFn: () => fetchOverview(id),
    retry: false,
  })
}
```

`web/src/hooks/useContributors.ts`:

```ts
import { keepPreviousData, useQuery } from '@tanstack/react-query'

import { fetchContributors } from '../lib/api'

export function useContributors(id: number, days: number) {
  return useQuery({
    queryKey: ['contributors', id, days],
    queryFn: () => fetchContributors(id, days),
    placeholderData: keepPreviousData,
    retry: false,
  })
}
```

`web/src/lib/overview.ts`:

```ts
import type { LanguageShare, Unavailable } from './api'

/** GitHub's own sidebar folds the long tail the same way. */
export function groupLanguages(
  items: LanguageShare[],
  threshold = 0.01
): { language: string; share: number }[] {
  const kept = items.filter((i) => i.share >= threshold)
  const rest = items.filter((i) => i.share < threshold)
  const grouped = kept.map(({ language, share }) => ({ language, share }))
  if (rest.length > 0) {
    const share = Math.round(rest.reduce((sum, i) => sum + i.share, 0) * 10000) / 10000
    grouped.push({ language: 'Other', share })
  }
  return grouped
}

export function formatCount(n: number | null): string {
  if (n === null) return '—'
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1).replace(/\.0$/, '')}M`
  if (n >= 10_000) return `${(n / 1000).toFixed(1).replace(/\.0$/, '')}k`
  return String(n)
}

export const UNAVAILABLE_TEXT: Record<Unavailable, string> = {
  not_synced: 'Not synced yet — sync this repository to see it.',
  empty_repository: 'This repository is empty.',
  too_large: 'Too many contributors for GitHub to list.',
  none_detected: 'GitHub detected no programming language in this repository.',
}
```

In `web/src/test/render.tsx`: add `overview?` and `contributors?` to `RouteResponses`; in `mockApi`, **before** the `/metrics` branch add:

```ts
    if (url.includes('/overview')) {
      return pick(routes.overview, new Response(JSON.stringify(OVERVIEW)))
    }
    if (url.includes('/contributors')) {
      return pick(routes.contributors, new Response(JSON.stringify(CONTRIBUTORS)))
    }
```

and export fixtures at the bottom:

```ts
export const OVERVIEW = {
  summary: {
    owner: 'pydantic',
    name: 'pydantic',
    description: 'Data validation using Python type hints',
    homepage: 'https://docs.pydantic.dev',
    stars: 25000,
    forks: 2200,
    watchers: 140,
    open_issues_and_prs: 480,
    license_spdx: 'MIT',
    topics: ['python', 'validation'],
    archived: false,
    primary_language: 'Python',
    github_created_at: '2017-05-03T21:23:58Z',
    pushed_at: '2026-08-30T10:00:00Z',
    last_synced_at: '2026-08-31T12:00:00Z' as string | null,
  },
  languages: {
    items: [
      { language: 'Python', bytes: 9700, share: 0.97 },
      { language: 'Rust', bytes: 250, share: 0.025 },
      { language: 'Makefile', bytes: 50, share: 0.005 },
    ],
    total_bytes: 10000,
    unavailable: null as string | null,
  },
}

const person = (login: string, commits: number, opened: number, merged: number, reviews: number) => ({
  login,
  avatar_url: null,
  email_only: false,
  commits,
  prs_opened: opened,
  prs_merged: merged,
  reviews,
})

export const CONTRIBUTORS = {
  since: '2026-06-02T00:00:00Z',
  until: '2026-08-31T00:00:00Z',
  all_time: {
    items: [
      { position: 1, login: 'samuelcolvin', name: null, avatar_url: null, anonymous: false, is_bot: false, contributions: 1800 },
      { position: 2, login: null, name: 'Ann Example', avatar_url: null, anonymous: true, is_bot: false, contributions: 6 },
      { position: 3, login: 'dependabot[bot]', name: null, avatar_url: null, anonymous: false, is_bot: true, contributions: 5 },
    ],
    total: 3,
    anonymous_count: 1,
    unavailable: null as string | null,
  },
  window: {
    people: [
      person('alice', 10, 3, 2, 8),
      person('bob', 1, 0, 0, 2),
      ...Array.from({ length: 28 }, (_, i) => person(`dev${i + 1}`, 1, 0, 0, 0)),
    ],
    bot_activity: { commits: 9, prs_opened: 3, prs_merged: 3, reviews: 0 },
  },
}
```

- [ ] **Step 4: Run tests and typecheck**

Run: `cd web && pnpm test -- --run && pnpm typecheck`
Expected: PASS (existing suites unaffected: nothing renders the new routes yet).

- [ ] **Step 5: Commit**

```bash
git add web/src/lib web/src/hooks web/src/test/render.tsx
git commit -m "feat(web): overview and contributors types, fetchers, hooks, and test routes"
```

---

### Task 10: Web — RepositoryView, RepoSummary, LanguageBar

**Files:**
- Create: `web/src/components/RepositoryView.tsx`, `RepoSummary.tsx`, `LanguageBar.tsx`, `RepositoryView.test.tsx`
- Modify: `web/src/components/MetricsView.tsx`, `web/src/components/MetricsView.test.tsx`, `web/src/App.tsx`

**Interfaces:**
- Consumes: Task 9 hooks, `groupLanguages`, `formatCount`, `UNAVAILABLE_TEXT`; existing `WINDOW_CHOICES`, `isStale`, `timeAgo`.
- Produces: `RepositoryView({ repositoryId })` owns `days` and renders `RepoSummary`, `LanguageBar`, the window picker, `MetricsView({ repositoryId, days })`, and (Task 11) `ContributorsPanel`. `MetricsView` no longer renders the heading, back link, freshness line, or picker.

- [ ] **Step 1: Write the failing tests** — `web/src/components/RepositoryView.test.tsx`

```tsx
import { screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import App from '../App'
import { OVERVIEW, SIGNED_IN, mockApi, renderWithClient } from '../test/render'

const signedIn = () => new Response(JSON.stringify(SIGNED_IN))

afterEach(() => {
  vi.unstubAllGlobals()
  window.history.replaceState({}, '', '/')
})

function open() {
  window.history.replaceState({}, '', '/?repo=1')
}

describe('repository summary', () => {
  it('shows the facts, linked name, topics, and freshness', async () => {
    open()
    mockApi({ me: signedIn })
    renderWithClient(<App />)

    const heading = await screen.findByRole('heading', { name: 'pydantic/pydantic' })
    expect(within(heading).getByRole('link')).toHaveAttribute(
      'href',
      'https://github.com/pydantic/pydantic'
    )
    expect(screen.getByText('Data validation using Python type hints')).toBeInTheDocument()
    const facts = screen.getByRole('list', { name: 'Repository facts' })
    expect(within(facts).getByText('25k')).toBeInTheDocument()
    expect(within(facts).getByText(/open issues \+ PRs/)).toBeInTheDocument()
    expect(within(facts).getByText('MIT')).toBeInTheDocument()
    expect(screen.getByText('validation')).toBeInTheDocument()
  })

  it('shows a dash with a reason for a missing fact', async () => {
    open()
    mockApi({
      me: signedIn,
      overview: new Response(
        JSON.stringify({ ...OVERVIEW, summary: { ...OVERVIEW.summary, license_spdx: null } })
      ),
    })
    renderWithClient(<App />)
    const license = await screen.findByTitle('No license detected')
    expect(license).toHaveTextContent('—')
  })

  it('marks an archived repository', async () => {
    open()
    mockApi({
      me: signedIn,
      overview: new Response(
        JSON.stringify({ ...OVERVIEW, summary: { ...OVERVIEW.summary, archived: true } })
      ),
    })
    renderWithClient(<App />)
    expect(await screen.findByText('Archived')).toBeInTheDocument()
  })
})

describe('language bar', () => {
  it('lists languages with percentages and folds the tail into Other', async () => {
    open()
    mockApi({ me: signedIn })
    renderWithClient(<App />)
    const languages = await screen.findByRole('region', { name: 'Languages' })
    expect(within(languages).getByText('Python')).toBeInTheDocument()
    expect(within(languages).getByText('97.0%')).toBeInTheDocument()
    expect(within(languages).getByText('Other')).toBeInTheDocument()
    expect(within(languages).queryByText('Makefile')).not.toBeInTheDocument()
  })

  it('says why there are no languages', async () => {
    open()
    mockApi({
      me: signedIn,
      overview: new Response(
        JSON.stringify({
          ...OVERVIEW,
          languages: { items: [], total_bytes: 0, unavailable: 'not_synced' },
        })
      ),
    })
    renderWithClient(<App />)
    const languages = await screen.findByRole('region', { name: 'Languages' })
    expect(within(languages).getByText(/not synced yet/i)).toBeInTheDocument()
  })
})

describe('independent sections', () => {
  it('keeps the metrics when the summary fails', async () => {
    open()
    mockApi({
      me: signedIn,
      overview: () => new Response(JSON.stringify({ detail: 'boom' }), { status: 500 }),
    })
    renderWithClient(<App />)
    expect(await screen.findByRole('alert')).toHaveTextContent(/summary/i)
    expect(await screen.findAllByRole('article')).toHaveLength(7)
  })
})
```

- [ ] **Step 2: Run them to verify they fail**

Run: `cd web && pnpm test -- --run src/components/RepositoryView.test.tsx`
Expected: FAIL — the heading has no link, no facts list.

- [ ] **Step 3: Implement**

`web/src/components/RepoSummary.tsx`:

```tsx
import type { RepoSummary as Summary } from '../lib/api'
import { formatCount } from '../lib/overview'
import { isStale, timeAgo } from '../lib/time'

function Fact({ label, value, missing }: { label: string; value: string | null; missing: string }) {
  return (
    <li className="flex gap-1">
      {value === null ? (
        <span title={missing}>—</span>
      ) : (
        <span className="font-medium text-slate-900">{value}</span>
      )}
      <span className="text-slate-500">{label}</span>
    </li>
  )
}

const date = (iso: string | null) =>
  iso === null
    ? null
    : new Date(iso).toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' })

export default function RepoSummary({ summary }: { summary: Summary }) {
  const count = (n: number | null) => (n === null ? null : formatCount(n))
  return (
    <section aria-label="Summary" className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-xl font-semibold">
          <a
            href={`https://github.com/${summary.owner}/${summary.name}`}
            className="hover:underline"
            rel="noreferrer"
            target="_blank"
          >
            {summary.owner}/{summary.name}
          </a>
        </h2>
        {summary.archived && (
          <span className="rounded-full bg-amber-100 px-2 py-0.5 text-xs font-medium text-amber-800">
            Archived
          </span>
        )}
      </div>
      {summary.description && <p className="text-slate-700">{summary.description}</p>}
      <ul aria-label="Repository facts" className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
        <Fact label="stars" value={count(summary.stars)} missing="Star count not reported" />
        <Fact label="forks" value={count(summary.forks)} missing="Fork count not reported" />
        <Fact label="watchers" value={count(summary.watchers)} missing="Watcher count not reported" />
        <Fact
          label="open issues + PRs"
          value={count(summary.open_issues_and_prs)}
          missing="Open issue count not reported"
        />
        <Fact label="license" value={summary.license_spdx} missing="No license detected" />
        <Fact label="created" value={date(summary.github_created_at)} missing="Creation date not reported" />
        <Fact label="last push" value={date(summary.pushed_at)} missing="No pushes recorded" />
      </ul>
      {summary.topics.length > 0 && (
        <ul aria-label="Topics" className="flex flex-wrap gap-1">
          {summary.topics.map((topic) => (
            <li key={topic} className="rounded-full bg-sky-50 px-2 py-0.5 text-xs text-sky-800">
              {topic}
            </li>
          ))}
        </ul>
      )}
      <p className={`text-sm ${isStale(summary.last_synced_at) ? 'text-amber-700' : 'text-slate-500'}`}>
        {summary.last_synced_at === null
          ? 'Never synced — sync this repository to see its data'
          : `Data from ${timeAgo(summary.last_synced_at)}`}
      </p>
    </section>
  )
}
```

`web/src/components/LanguageBar.tsx`:

```tsx
import type { Overview } from '../lib/api'
import { UNAVAILABLE_TEXT, groupLanguages } from '../lib/overview'

// Fixed order, not GitHub's per-language colours: those are a 600-entry table
// we would have to ship and keep current, for a bar that only needs contrast.
const COLOURS = ['bg-sky-600', 'bg-emerald-500', 'bg-amber-500', 'bg-rose-500', 'bg-violet-500', 'bg-teal-400', 'bg-slate-400']

export default function LanguageBar({ languages }: { languages: Overview['languages'] }) {
  const grouped = groupLanguages(languages.items)
  return (
    <section aria-label="Languages" className="space-y-2">
      <h3 className="text-sm font-semibold text-slate-700">Languages</h3>
      {grouped.length === 0 ? (
        <p className="text-sm text-slate-500">
          {UNAVAILABLE_TEXT[languages.unavailable ?? 'none_detected']}
        </p>
      ) : (
        <>
          <div className="flex h-2 overflow-hidden rounded-full bg-slate-200" aria-hidden="true">
            {grouped.map((l, i) => (
              <span
                key={l.language}
                className={COLOURS[Math.min(i, COLOURS.length - 1)]}
                style={{ width: `${l.share * 100}%` }}
              />
            ))}
          </div>
          <ul className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
            {grouped.map((l, i) => (
              <li key={l.language} className="flex items-center gap-1.5">
                <span
                  aria-hidden="true"
                  className={`h-2 w-2 rounded-full ${COLOURS[Math.min(i, COLOURS.length - 1)]}`}
                />
                <span className="text-slate-900">{l.language}</span>
                <span className="text-slate-500">{(l.share * 100).toFixed(1)}%</span>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  )
}
```

`web/src/components/RepositoryView.tsx`:

```tsx
import { useState } from 'react'

import { useOverview } from '../hooks/useOverview'
import { ApiError } from '../lib/api'
import { WINDOW_CHOICES } from '../lib/metrics'
import LanguageBar from './LanguageBar'
import MetricsView from './MetricsView'
import RepoSummary from './RepoSummary'

/**
 * One repository: what it is (window-independent), then what happened in the
 * window. Each section has its own query, loading state and error, so one
 * failing never blanks the others (SRS 3.2.7).
 */
export default function RepositoryView({ repositoryId }: { repositoryId: number }) {
  const [days, setDays] = useState<number>(90)
  const overview = useOverview(repositoryId)

  return (
    <div className="space-y-8">
      <a href="/" className="text-sm text-slate-600 hover:underline">
        &larr; All repositories
      </a>

      {overview.isPending && (
        <p role="status" className="text-slate-600">
          Loading repository…
        </p>
      )}
      {overview.isError && (
        <p role="alert" className="rounded-md bg-red-50 px-4 py-3 text-sm text-red-800">
          {overview.error instanceof ApiError && overview.error.status === 404
            ? 'Repository not found, or not visible to you.'
            : `Could not load the summary: ${overview.error.message}`}
        </p>
      )}
      {overview.data && (
        <>
          <RepoSummary summary={overview.data.summary} />
          <LanguageBar languages={overview.data.languages} />
        </>
      )}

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

      <MetricsView repositoryId={repositoryId} days={days} />
    </div>
  )
}
```

Rewrite `web/src/components/MetricsView.tsx` to take `days` as a prop and render only: the "Updating…" status, "Computing metrics…", its error alert, the card grid and the footnote. Remove its back link, picker, heading and freshness line (now in `RepositoryView`/`RepoSummary`):

```tsx
import { useMetrics } from '../hooks/useMetrics'
import { ApiError } from '../lib/api'
import MetricCard from './MetricCard'

export default function MetricsView({ repositoryId, days }: { repositoryId: number; days: number }) {
  const { data, isPending, isError, isFetching, error } = useMetrics(repositoryId, days)

  return (
    <section aria-label="Metrics" className="space-y-4">
      {data && isFetching && (
        <p role="status" className="text-sm text-slate-500">
          Updating…
        </p>
      )}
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
          <div className="grid gap-4 sm:grid-cols-2">
            {data.metrics.map((metric) => (
              <MetricCard key={metric.key} metric={metric} />
            ))}
          </div>
          <p className="text-xs text-slate-500">
            Medians and 75th percentiles; figures from fewer than five items are not shown. Bots are
            excluded. See docs/metrics.md for every rule.
          </p>
        </>
      )}
    </section>
  )
}
```

In `web/src/App.tsx`: replace the `MetricsView` import and usage with `RepositoryView` (`{me && metricsFor !== null && <RepositoryView repositoryId={metricsFor} />}`), and update the doc comment's first line from "Phase 3 shell." to "Phase 4 shell." with "A repository's page (summary, languages, metrics, contributors) opens from `?repo=<id>`."

Update `web/src/components/MetricsView.test.tsx`: the heading assertions still hold (the heading now comes from the overview fixture, which uses the same name). Two tests need adjusting:
- "says plainly when the repository is not visible": both `/overview` and `/metrics` now 404, so `findByRole('alert')` finds two. Use `findAllByRole('alert')` and assert the first has the text.
- "keeps the picker when a window fails": unchanged behaviour; confirm it passes.

- [ ] **Step 4: Run tests, typecheck, lint**

Run: `cd web && pnpm test -- --run && pnpm typecheck && pnpm lint && pnpm format:check`
Expected: PASS. Fix formatting with `pnpm exec prettier --write src` if needed.

- [ ] **Step 5: Commit**

```bash
git add web/src
git commit -m "feat(web): repository page with summary and language bar; metrics take the window from it"
```

---

### Task 11: Web — ContributorsPanel

**Files:**
- Create: `web/src/components/ContributorsPanel.tsx`, `web/src/components/ContributorsPanel.test.tsx`
- Modify: `web/src/components/RepositoryView.tsx` (render it after `MetricsView`)

**Interfaces:**
- Consumes: `useContributors(id, days)`, `Avatar`, `UNAVAILABLE_TEXT`, `CONTRIBUTORS` fixture.
- Produces: `ContributorsPanel({ repositoryId, days })`.

- [ ] **Step 1: Write the failing tests** — `web/src/components/ContributorsPanel.test.tsx`

```tsx
import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'

import App from '../App'
import { CONTRIBUTORS, SIGNED_IN, mockApi, renderWithClient } from '../test/render'

const signedIn = () => new Response(JSON.stringify(SIGNED_IN))

afterEach(() => {
  vi.unstubAllGlobals()
  window.history.replaceState({}, '', '/')
})

async function openPanel() {
  window.history.replaceState({}, '', '/?repo=1')
  renderWithClient(<App />)
  return screen.findByRole('region', { name: 'Contributors' })
}

describe('contributors', () => {
  it('opens on the window tab with the top 25 and a bot line', async () => {
    mockApi({ me: signedIn })
    const panel = await openPanel()
    expect(within(panel).getByRole('tab', { name: 'In this window' })).toHaveAttribute('aria-selected', 'true')
    const rows = within(panel).getAllByRole('row')
    expect(rows).toHaveLength(26) // header + 25
    expect(within(rows[1]).getByText('alice')).toBeInTheDocument()
    expect(within(panel).getByText(/Bots: 9 commits, 3 PRs opened, 3 merged — excluded/)).toBeInTheDocument()
  })

  it('shows everyone on request', async () => {
    const user = userEvent.setup()
    mockApi({ me: signedIn })
    const panel = await openPanel()
    await user.click(within(panel).getByRole('button', { name: 'Show all 30' }))
    expect(within(panel).getAllByRole('row')).toHaveLength(31)
  })

  it('sorts by a column when its header is clicked', async () => {
    const user = userEvent.setup()
    mockApi({ me: signedIn })
    const panel = await openPanel()
    await user.click(within(panel).getByRole('button', { name: 'Reviews' }))
    const rows = within(panel).getAllByRole('row')
    expect(within(rows[1]).getByText('alice')).toBeInTheDocument() // 8 reviews
    expect(within(rows[2]).getByText('bob')).toBeInTheDocument() // 2 reviews
  })

  it('shows GitHub ranking on the all-time tab, anonymous rows without emails', async () => {
    const user = userEvent.setup()
    mockApi({ me: signedIn })
    const panel = await openPanel()
    await user.click(within(panel).getByRole('tab', { name: 'All time' }))
    expect(within(panel).getByText('samuelcolvin')).toBeInTheDocument()
    expect(within(panel).getByText('Ann Example')).toBeInTheDocument()
    expect(within(panel).getByText('unmatched email')).toBeInTheDocument()
    expect(within(panel).getByText(/1 contributor whose commit email GitHub couldn't match/)).toBeInTheDocument()
    expect(within(panel).getByText(/ranks by commits only/i)).toBeInTheDocument()
  })

  it('says when GitHub refuses to list contributors', async () => {
    const user = userEvent.setup()
    mockApi({
      me: signedIn,
      contributors: new Response(
        JSON.stringify({
          ...CONTRIBUTORS,
          all_time: { items: [], total: 0, anonymous_count: 0, unavailable: 'too_large' },
        })
      ),
    })
    const panel = await openPanel()
    await user.click(within(panel).getByRole('tab', { name: 'All time' }))
    expect(within(panel).getByText('Too many contributors for GitHub to list.')).toBeInTheDocument()
  })

  it('says when nobody was active in the window', async () => {
    mockApi({
      me: signedIn,
      contributors: new Response(
        JSON.stringify({
          ...CONTRIBUTORS,
          window: { people: [], bot_activity: { commits: 0, prs_opened: 0, prs_merged: 0, reviews: 0 } },
        })
      ),
    })
    const panel = await openPanel()
    expect(within(panel).getByText('No human activity in this window.')).toBeInTheDocument()
  })

  it('asks again when the window changes', async () => {
    const user = userEvent.setup()
    const { calls } = mockApi({ me: signedIn })
    await openPanel()
    await user.click(screen.getByRole('button', { name: '30 days' }))
    expect(calls.filter((c) => c.includes('/contributors')).length).toBeGreaterThanOrEqual(2)
  })
})
```

- [ ] **Step 2: Run them to verify they fail**

Run: `cd web && pnpm test -- --run src/components/ContributorsPanel.test.tsx`
Expected: FAIL — no region named "Contributors".

- [ ] **Step 3: Implement `web/src/components/ContributorsPanel.tsx`**

```tsx
import { useState } from 'react'

import { useContributors } from '../hooks/useContributors'
import type { ActivityCounts, WindowPerson } from '../lib/api'
import { UNAVAILABLE_TEXT } from '../lib/overview'
import Avatar from './Avatar'

const TOP = 25
type Column = keyof ActivityCounts | 'total'
const COLUMNS: { key: Column; label: string }[] = [
  { key: 'commits', label: 'Commits' },
  { key: 'prs_opened', label: 'PRs opened' },
  { key: 'prs_merged', label: 'Merged' },
  { key: 'reviews', label: 'Reviews' },
]
const total = (p: ActivityCounts) => p.commits + p.prs_opened + p.prs_merged + p.reviews
const value = (p: WindowPerson, c: Column) => (c === 'total' ? total(p) : p[c])
const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`

export default function ContributorsPanel({ repositoryId, days }: { repositoryId: number; days: number }) {
  const { data, isPending, isError, error } = useContributors(repositoryId, days)
  const [tab, setTab] = useState<'window' | 'all'>('window')
  const [sortBy, setSortBy] = useState<Column>('total')
  const [showAll, setShowAll] = useState(false)

  const tabButton = (key: 'window' | 'all', label: string) => (
    <button
      type="button"
      role="tab"
      aria-selected={tab === key}
      onClick={() => {
        setTab(key)
        setShowAll(false)
      }}
      className={`border-b-2 px-3 py-1 text-sm ${
        tab === key ? 'border-slate-900 font-medium' : 'border-transparent text-slate-500'
      }`}
    >
      {label}
    </button>
  )

  return (
    <section aria-label="Contributors" className="space-y-3">
      <h3 className="text-sm font-semibold text-slate-700">Contributors</h3>
      <div role="tablist" className="flex gap-2 border-b border-slate-200">
        {tabButton('window', 'In this window')}
        {tabButton('all', 'All time')}
      </div>

      {isPending && <p role="status" className="text-sm text-slate-600">Loading contributors…</p>}
      {isError && (
        <p role="alert" className="rounded-md bg-red-50 px-4 py-3 text-sm text-red-800">
          {error.message}
        </p>
      )}

      {data && tab === 'window' && (() => {
        const people = [...data.window.people].sort(
          (a, b) => value(b, sortBy) - value(a, sortBy) || a.login.localeCompare(b.login)
        )
        const shown = showAll ? people : people.slice(0, TOP)
        const bots = data.window.bot_activity
        return people.length === 0 ? (
          <p className="text-sm text-slate-500">No human activity in this window.</p>
        ) : (
          <>
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-slate-500">
                  <th className="py-1 font-normal">Person</th>
                  {COLUMNS.map((c) => (
                    <th key={c.key} className="py-1 text-right font-normal">
                      <button
                        type="button"
                        onClick={() => setSortBy(c.key)}
                        aria-pressed={sortBy === c.key}
                        className={sortBy === c.key ? 'font-medium text-slate-900' : 'hover:underline'}
                      >
                        {c.label}
                      </button>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {shown.map((p) => (
                  <tr key={`${p.email_only ? 'email' : 'login'}:${p.login}`} className="border-t border-slate-100">
                    <td className="flex items-center gap-2 py-1.5">
                      <Avatar login={p.login} url={p.avatar_url} />
                      <span>{p.login}</span>
                      {p.email_only && <span className="text-xs text-slate-500">no GitHub account</span>}
                    </td>
                    {COLUMNS.map((c) => (
                      <td key={c.key} className="py-1.5 text-right tabular-nums">
                        {p[c.key as keyof ActivityCounts]}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
            {!showAll && people.length > TOP && (
              <button type="button" onClick={() => setShowAll(true)} className="text-sm text-sky-700 hover:underline">
                Show all {people.length}
              </button>
            )}
            {total(bots) > 0 && (
              <p className="text-xs text-slate-500">
                Bots: {plural(bots.commits, 'commit', 'commits')},{' '}
                {plural(bots.prs_opened, 'PR opened', 'PRs opened')}, {bots.prs_merged} merged — excluded
              </p>
            )}
          </>
        )
      })()}

      {data && tab === 'all' && (() => {
        const all = data.all_time
        if (all.unavailable && all.items.length === 0) {
          return <p className="text-sm text-slate-500">{UNAVAILABLE_TEXT[all.unavailable]}</p>
        }
        const top = all.items[0]?.contributions ?? 1
        const shown = showAll ? all.items : all.items.slice(0, TOP)
        return (
          <>
            <p className="text-xs text-slate-500">
              GitHub's ranking, all history. GitHub ranks by commits only.
            </p>
            <ol className="space-y-1.5 text-sm">
              {shown.map((c) => (
                <li key={c.position} className={`flex items-center gap-2 ${c.is_bot ? 'opacity-60' : ''}`}>
                  <span className="w-8 text-right text-slate-400 tabular-nums">{c.position}</span>
                  <Avatar login={c.login ?? c.name ?? '?'} url={c.avatar_url} />
                  <span className="w-40 truncate">{c.login ?? c.name ?? 'Unknown'}</span>
                  {c.anonymous && <span className="text-xs text-slate-500">unmatched email</span>}
                  <span className="h-1.5 flex-1 rounded-full bg-slate-100">
                    <span
                      className="block h-1.5 rounded-full bg-sky-600"
                      style={{ width: `${(c.contributions / top) * 100}%` }}
                    />
                  </span>
                  <span className="w-14 text-right tabular-nums">{c.contributions}</span>
                </li>
              ))}
            </ol>
            {!showAll && all.items.length > TOP && (
              <button type="button" onClick={() => setShowAll(true)} className="text-sm text-sky-700 hover:underline">
                Show all {all.items.length}
              </button>
            )}
            {all.anonymous_count > 0 && (
              <p className="text-xs text-slate-500">
                {plural(all.anonymous_count, 'contributor', 'contributors')} whose commit email GitHub
                couldn't match to an account.
              </p>
            )}
          </>
        )
      })()}
    </section>
  )
}
```

If ESLint rejects the inline IIFEs, extract them into `WindowTable` and `AllTimeList` components in the same file taking `data`, `showAll`, `setShowAll`, `sortBy`, `setSortBy` as props — same markup.

In `RepositoryView.tsx`, import and render `<ContributorsPanel repositoryId={repositoryId} days={days} />` after `<MetricsView … />`.

- [ ] **Step 4: Run tests, typecheck, lint**

Run: `cd web && pnpm test -- --run && pnpm typecheck && pnpm lint && pnpm format:check`
Expected: PASS. The "Show all 30" count matches the fixture's 2 + 28 people.

- [ ] **Step 5: Commit**

```bash
git add web/src
git commit -m "feat(web): contributors panel — window activity and GitHub's all-time ranking"
```

---

### Task 12: Docs, full check, and the demo in a browser

**Files:**
- Modify: `docs/metrics.md`, `docs/test-plan.md`, `README.md`, `docs/superpowers/specs/2026-10-09-phase-4-repository-overview-design.md` (status line)

- [ ] **Step 1: `docs/metrics.md`** — add a section "## Repository overview" stating: summary field sources (the table from the spec, including `subscribers_count` and "open issues + PRs"); language shares (bytes from GitHub's linguist, share = bytes / total, <1% folded into Other in the UI); contributor all-time (GitHub's `/contributors?anon=1`, commits only, anonymous = unmatched email, bots flagged not hidden, too-large and empty cases); window activity (the four-row table from the spec, the self-review rule, identity rule, bots summed separately, deleted accounts not listed, emails never returned).

- [ ] **Step 2: `docs/test-plan.md`** — under "## Phase 4" (started in Task 8), add one row per new exclusion/absence test: self-review not counted, merge commit not counted, `until` exclusive, email grouping case-insensitive, linked-two-emails one row, bot summed not listed, 204 empty, 403 too-large not failing the run, page-one-304-last-page-200, all-304 untouched, capped read keeps old list, failed read leaves no ETags, migration clears ETags, access check persists facts, no email in API responses. Note the break-it checks done in Task 6.

- [ ] **Step 3: `README.md`** — in the section describing what the app shows, add one paragraph: the repository page now shows a summary, languages, and contributors (in-window and all-time), and that the demo seed includes them. Update the test counts if the README states them.

- [ ] **Step 4: Spec status** — change the spec's status line to `Status: approved 2026-10-09; implemented (plan: docs/superpowers/plans/2026-10-09-phase-4-repository-overview.md).`

- [ ] **Step 5: Full check**

Run: `make check`
Expected: every lint and test target passes. Record the new API and web test counts.

- [ ] **Step 6: See it in a browser**

```bash
make migrate
cd api && set -a && . ../.env && set +a && uv run python scripts/seed_demo.py
make dev
```

Open http://localhost:5173, set the printed session cookie per the README, open the pydantic repository, and confirm with your own eyes: the summary facts and topics, the language bar with Python and Rust, the seven metric cards unchanged, the contributors panel on both tabs, "Show all", and that switching 30/90/180 days refetches metrics and contributors while the summary stays put. Then sync a real repository is **not** possible until the OAuth client secret is fixed — note that in the hand-off rather than skipping silently.

- [ ] **Step 7: Commit**

```bash
git add docs README.md
git commit -m "docs: repository overview rules, phase 4 test plan, README"
```

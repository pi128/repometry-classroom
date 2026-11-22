# SP-29 GitHub Analyzer

A read-only dashboard that consolidates pull-request metrics, issue lifecycle data,
commit frequency, and code review velocity for a GitHub repository, so a team lead
can sign in and see where work is getting stuck.

CS 4850 Senior Capstone, Fall 2026.

**This application never writes to GitHub.** No issues, no comments, no merges.

---

## What you need

| | |
|---|---|
| Python | 3.14 — installed for you by `uv`, no system Python required |
| [uv](https://docs.astral.sh/uv/) | `curl -LsSf https://astral.sh/uv/install.sh \| sh` |
| Node | 22 or newer |
| pnpm | 11 — `corepack enable pnpm`, or `npm i -g pnpm` |
| PostgreSQL | 16, running locally — see below |
| make | preinstalled on macOS and Linux; on Windows use WSL or run the commands directly |

There is no Docker in the local development path. The application needs a
`DATABASE_URL` and nothing else, and asking four people to install Docker Desktop
to run one Postgres instance is a bad trade. Anyone who prefers a container is
free to run one — nothing in the project knows the difference. CI does not use
Docker either; GitHub Actions supplies Postgres as a service container.

### PostgreSQL — macOS

Install [**Postgres.app**](https://postgresapp.com). It ships its own launcher and
its own CLI tools, so there are no service definitions to hand-load and nothing to
go wrong with `brew services`. Open the app, click **Initialize**, then add its
tools to your `PATH`:

```bash
echo 'export PATH="/Applications/Postgres.app/Contents/Versions/latest/bin:$PATH"' >> ~/.zshrc
exec zsh
```

Your database user is your macOS username with no password, so your `DATABASE_URL`
looks like `postgresql+psycopg://yourname@localhost:5432/sp29_dev`.

Already running Postgres 16 through Homebrew? That works too — skip this step and
use the same URL form.

### PostgreSQL — Windows

Install PostgreSQL 16 with the [EDB installer](https://www.postgresql.org/download/windows/).
Accept the defaults, and set a password for the `postgres` user when prompted. Your
`DATABASE_URL` is `postgresql+psycopg://postgres:<your password>@localhost:5432/sp29_dev`.

Run the project itself from WSL if you want `make` to work; otherwise read the
`Makefile` and run the underlying commands directly.

---

## Running it

```bash
git clone https://github.com/RepoMetry/github-analyzer.git && cd github-analyzer

make setup       # creates .env, installs API and web dependencies
                 # now edit .env — see "Before the first run" below
make db-create   # creates sp29_dev and sp29_test
make migrate     # applies migrations
make dev         # API on :8000, web on :5173
```

### Before the first run

Three values in `.env` have no working default, and the API refuses to start
without them rather than failing on your first click. It names all three at once.

1. **`DATABASE_URL`** — point it at your Postgres (see above).
2. **`TOKEN_ENCRYPTION_KEY`** — generate one:
   ```bash
   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
   ```
3. **`GITHUB_CLIENT_ID` / `GITHUB_CLIENT_SECRET`** — register **your own** OAuth App
   at <https://github.com/settings/developers>:
   - Homepage URL: `http://localhost:5173`
   - Authorization callback URL: `http://localhost:8000/api/auth/callback`

   A GitHub OAuth App allows exactly one callback URL, so localhost and a deployed
   instance need separate apps regardless. Registering one each means no client
   secret is ever shared between teammates.

Open <http://localhost:5173>. The panel should report the API and the database as
`ok`. If it reports an error, `curl http://localhost:8000/healthz` will tell you
whether the problem is the API or the database behind it.

`make help` lists every target.

## Environment variables

Copy `.env.example` to `.env` (that is what `make setup` does) and fill it in.
`.env` is gitignored, a pre-commit hook refuses to commit it, and the log
formatter redacts secrets even if one reaches a log line.

| Variable | Required | Notes |
|---|---|---|
| `DATABASE_URL` | yes | Postgres only. A SQLite URL is rejected at startup. |
| `TEST_DATABASE_URL` | for tests | **Dropped and recreated by the test suite.** Never point it at anything you want to keep. |
| `APP_ENV` | no | `dev` (default), `test`, or `prod`. Controls log format. |
| `CORS_ORIGINS` | no | Comma-separated. Defaults to `http://localhost:5173`. |
| `GITHUB_CLIENT_ID` | Phase 1 | From your OAuth App. |
| `GITHUB_CLIENT_SECRET` | Phase 1 | |
| `SESSION_SECRET` | Phase 1 | `python -c "import secrets; print(secrets.token_urlsafe(32))"` |
| `TOKEN_ENCRYPTION_KEY` | Phase 1 | `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` |
| `SYNC_ENABLED` | no | `true` by default. Set `false` to stop the periodic sync. |
| `SYNC_INTERVAL_MINUTES` | no | Default 60. |
| `SYNC_MAX_PAGES` | no | Default 50. Pages per resource per run; truncation is reported, never silent. |
| `RATE_LIMIT_FLOOR` | no | Default 500. Below this, sync stops and interactive requests continue. |

## Signing in

Once the OAuth App is registered and `make dev` is running, open
<http://localhost:5173> and click **Sign in with GitHub**. You should come back
to the same page with your avatar and login in the header.

What happens to your token: it is encrypted with `TOKEN_ENCRYPTION_KEY` before it
is stored, it never reaches the browser, and it is redacted from logs by the
formatter rather than by anyone remembering not to log it. Your browser holds
only an opaque session cookie. Revoking this application under
<https://github.com/settings/applications> ends every session you have with it the
next time the API talks to GitHub on your behalf.

The only scope requested is `read:user`. This application never writes to GitHub.

## Syncing a repository

Signed in, add a repository as `owner/name` — any public one — and press **Sync
now**. The sync reads pull requests, reviews, review requests, issues, and
commits into this application's own database, and the row then shows when it was
last read.

Everything the dashboard will show comes from that database, never live from
GitHub, so each repository displays its own freshness. "Never synced" and
"2 days ago" are called out rather than shown in passing: stale data being
mistaken for current data is the failure this project can most easily commit.

A sync that could not read everything says so. Reaching a page cap, or finding a
pull request with more reviews than one page holds, is reported as a partial read
rather than quietly returning a smaller number.

Periodic sync runs in the API process every `SYNC_INTERVAL_MINUTES` (default 60)
and can be turned off with `SYNC_ENABLED=false`. **The API must run as a single
worker** while it does — two workers would each start a scheduler. See
`docs/architecture.md`.

## Looking at it without GitHub

You do not need an OAuth App, a token, or a network connection to see the whole
application with real data:

```bash
cd api && uv run python scripts/seed_demo.py
```

That loads `tests/fixtures/pydantic-pydantic.json.gz` — 200 pull requests, 200
issue-feed items and 100 commits, recorded from the real API — and pushes them
through the **real ingestion code**: the same parsers, upserts and cursor
handling a live sync uses. If ingestion is wrong, the demo is wrong in the same
way, which is the point of seeding it this way rather than inserting rows.

It prints a session token. Paste this into the browser console on
<http://localhost:5173> to use it:

```js
document.cookie = "sp29_session=PASTE_TOKEN_HERE; path=/"; location.reload()
```

**It empties every table first**, so it refuses to run unless the database name
looks disposable (`sp29_dev`, `sp29_demo`, `sp29_test`) and refuses outright when
`APP_ENV=prod`. "Seed the demo data" and "delete everything the team has synced"
are the same command with the wrong `DATABASE_URL`.

There is no dev-login endpoint. The token comes from a script you run yourself,
and nothing about this ships.

## Tests

```bash
make test    # API (pytest, needs Postgres) and web (Vitest)
make lint    # ruff, mypy, eslint, tsc, prettier
make check   # both — this is what CI runs
```

The API suite needs a real Postgres because the migration tests drop and recreate
the `public` schema. There is no SQLite fallback: idempotent syncs depend on
Postgres upsert semantics, and a development database that differs from the
production one is exactly the kind of thing that works all semester and fails
during the demo.

## Common problems

**`make dev` says the API cannot reach the database.** Postgres is not running, or
`DATABASE_URL` names a database that does not exist. Run `make db-create`.

**Tests fail with `connection refused`.** `TEST_DATABASE_URL` is unset or wrong.
It is read from `.env`; running `pytest` by hand outside `make` will not pick it up.

**`pnpm install` complains about ignored build scripts.** Approvals live in
`web/pnpm-workspace.yaml`; if a new dependency needs one, add it there and commit
the change rather than approving it only on your own machine.

**The port is already in use.** Something else is on 8000 or 5173.
`lsof -ti:8000 | xargs kill`.

**The API exits at startup with "Missing required configuration".** That is the
intended behavior, not a bug — see "Before the first run" above. The message
lists every variable that is missing, so one restart is enough.

## Layout

```
api/     FastAPI application, SQLAlchemy models, Alembic migrations, pytest suite
web/     React + TypeScript dashboard, Vitest suite
docs/    architecture, metric definitions, test plan, decision records
```

## Documentation

- [`docs/architecture.md`](docs/architecture.md) — components, request lifecycle, sync lifecycle
- [`docs/metrics.md`](docs/metrics.md) — every metric, its formula, its edge cases
- [`docs/test-plan.md`](docs/test-plan.md) — what is tested, at what level, and what is not
- [`docs/github-api-findings.md`](docs/github-api-findings.md) — measured GitHub API behavior, and the three brief assumptions it contradicts
- [`docs/adr/`](docs/adr/) — numbered decision records

## Team

| Name | Role |
|---|---|
| Ramon Mandujano | Team Leader / Developer |
| Mikkel Welch | Developer / Testing |
| Jesus Orellanes | Developer / Documentation |
| James Widner | Developer / Analysis |

Kennesaw State University, CS 4850-02 Senior Project, Fall 2026.

## Development Workflow

Development work will be tracked using GitHub Issues and the GitHub Project board.

Changes should generally follow this workflow:

1. Select or create an Issue.
2. Create a branch for the Issue.
3. Make and commit changes on that branch.
4. Open a Pull Request into `main`.
5. Review and test the changes.
6. Merge the Pull Request when ready.

Example branch names:

- `docs/requirements`
- `feature/github-api`
- `feature/backend-foundation`
- `feature/frontend-foundation`
- `feature/repository-analysis`
- `feature/dashboard`
- `test/test-suite`
- `fix/short-description`

## Course

**Kennesaw State University**\
**CS 4850-02 - Senior Project**\
**Fall 2026**\
**Project: SP-29 GitHub Analyzer**

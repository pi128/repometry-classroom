# Architecture

> Each section is filled in by the phase that builds it. Sections marked with a
> phase number are not yet written, on purpose — describing a design we have not
> built yet is how documentation starts lying.

## Components

```
browser ──HTTP──▶ api (FastAPI) ──SQL──▶ postgres
                    │
                    └──HTTPS──▶ api.github.com   (REST + GraphQL, read-only)
```

- **web** — React 18 + TypeScript on Vite, Tailwind 4, TanStack Query, Recharts.
  Renders exclusively from our API. It never talks to GitHub and never holds a
  GitHub token.
- **api** — Python 3.14, FastAPI, Pydantic v2, SQLAlchemy 2.0 async over psycopg 3.
  Owns the GitHub access token, which is encrypted at rest and never leaves the
  server. The browser holds an opaque `HttpOnly` session cookie only.
- **db** — PostgreSQL 16. The dashboard reads from here, never live from GitHub on
  page load, so a slow or rate-limited GitHub cannot make the dashboard slow.
- **sync** — APScheduler jobs inside the API process, writing to the database.

## Process model

The scheduler runs in-process, which means **the API must run as a single worker**
until that changes. Two uvicorn workers would each start their own scheduler and
run the same sync concurrently, which defeats the idempotency the upserts provide
by having two writers race on the same rows.

Two ways out when we need more than one worker, in the order we would try them:
a Postgres advisory lock taken for the duration of a sync run, or moving sync work
to Celery. The upgrade path to Celery is documented rather than built — see
Phase 2's ADR when it exists.

## Request lifecycle

_Phase 1._

## Sync lifecycle

_Phase 2._

## Rate limit and cache strategy

_Phase 2 designs this. The constraints it has to satisfy are no longer assumptions
— they were measured against the live API before any of it was designed, and the
numbers are in [`github-api-findings.md`](github-api-findings.md). In short:_

- _REST and GraphQL budgets are independent and must be tracked separately._
- _A conditional REST request returns 304 at zero cost. This is what makes
  re-syncing affordable on the REST side._
- _GraphQL has no ETags at all. It is affordable for the opposite reason: a page
  of 50 pull requests with their reviews and timeline events costs 1 point._
- _The limiter reads `X-RateLimit-Remaining` from response headers. It must not
  poll `/rate_limit`, which was measured reporting a full budget while the real
  one drained._
- _`/pulls` silently ignores `since`. Incremental PR sync orders by `UPDATED_AT`
  descending and stops early._

## Health and observability

- `GET /livez` — liveness. Performs no I/O, so a database blip cannot turn into a
  restart loop.
- `GET /healthz` — readiness. Executes a real query and returns 503 with a
  readable body when the database is unreachable.
- Logs are structured (JSON outside development) and pass through a redaction
  processor that removes token-shaped strings and sensitive keys from every
  record, including records emitted by third-party libraries through the standard
  library. See `api/app/logging.py`.

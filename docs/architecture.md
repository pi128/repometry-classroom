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

## Endpoints

| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/livez` | — | Liveness. No I/O. |
| GET | `/healthz` | — | Readiness, including a database round trip. |
| GET | `/api/auth/login` | — | Start the OAuth flow; 302 to GitHub. |
| GET | `/api/auth/callback` | — | Finish it; creates the session. |
| POST | `/api/auth/logout` | — | End this session. Idempotent. |
| GET | `/api/me` | session | Who is signed in. Served from our database. |
| POST | `/api/me/refresh` | session | Re-read the profile from GitHub; discovers revocation. |

## Request lifecycle

**Signing in.**

```
browser  GET /api/auth/login
   api   ├─ rate limit by client address
         ├─ mint state + txn, store SHA-256 of both, TTL 10 min
         ├─ Set-Cookie: sp29_oauth_txn (HttpOnly, Path=/api/auth)
         └─ 302 → github.com/login/oauth/authorize?scope=read:user&state=…

  user   [consent screen on github.com]

browser  GET /api/auth/callback?code&state   (+ txn cookie)
   api   ├─ look up the state row; require the txn cookie to hash to it
         │     └─ mismatch / missing / expired / replayed → 400, one message for all
         ├─ delete the row (single use)
         ├─ POST github.com/login/oauth/access_token  → access token
         ├─ GET api.github.com/user                   → node_id, login, avatar
         ├─ upsert github_actors ON CONFLICT (github_node_id)
         ├─ upsert users; store Fernet(token)
         ├─ create session; store SHA-256 of the token
         ├─ Set-Cookie: sp29_session   /  clear sp29_oauth_txn
         └─ 302 → frontend
```

The `txn` cookie is what makes the `state` check meaningful. A `state` alone is a
value an attacker can mint by starting their own sign-in and handing to a victim,
which would land the victim in the attacker's account. See ADR 0006 for the
session design and `docs/adr/0003` for the scope.

**Every authenticated request.**

```
browser  (Cookie: sp29_session=…)
   api   ├─ SHA-256 the cookie, look up sessions.session_token_hash
         ├─ expired → treated as absent
         └─ no session → 401  (the frontend reads this as "show sign-in")
```

The authentication dependency is read-only. Only `/api/me` writes, and only to
refresh `last_seen_at` when it is more than five minutes stale.

**Losing access.**

```
any call to GitHub with a stored token
   └─ 401 → TokenRevokedError
        └─ clear users.access_token_encrypted
           delete every row in sessions for that user
           401 + expired cookie
```

A non-401 failure from GitHub — a 503, a timeout — is *not* treated as
revocation. Clearing a good token because GitHub had a bad minute would sign
every user out during an outage.

## Sync lifecycle

```
trigger (manual or scheduled)
  │
  ├─ pg_try_advisory_lock(2926, repository_id)   session-level, own connection
  │     └─ already held → step aside, no run recorded
  │
  ├─ INSERT sync_runs (status=running)
  │
  ├─ repository metadata   REST, conditional
  ├─ pull requests         GraphQL, UPDATED_AT desc, stop past the watermark
  ├─ issues                REST, ?since, conditional, pull requests filtered out
  └─ commits               REST, ?since, conditional, default branch
  │
  ├─ success → sync_cursors advance, repositories.last_synced_at set,
  │            status=succeeded, stats_json records requests / 304s /
  │            cache hit rate / anything truncated
  └─ failure → cursors untouched, last_synced_at untouched,
               status=failed with the error
```

The lock is **session-level**, on its own connection, because a sync commits as
it goes — a transaction-level lock would release at the first of those commits.
Its key is two integers because this database is shared with other projects and
advisory locks have a single per-database namespace with no ownership.

**Nothing that a failed run touched is treated as current.** The cursor does not
advance, so the next run re-reads the window; `last_synced_at` does not advance,
so the dashboard does not present a partial read as fresh.

**Running out of budget is not a failure.** The scheduled job checks the floor
before starting and skips, because a history full of red rows for a condition
that clears by itself teaches everyone to ignore the colour.

## Rate limit and cache strategy

## Rate limit and cache strategy

Built in Phase 2 against measurements taken first; the numbers are in
[`github-api-findings.md`](github-api-findings.md).

- REST and GraphQL budgets are tracked separately, both read from response
  headers and from a query's own `rateLimit` block. Never from `/rate_limit`,
  which was measured reporting a full budget while the real one drained.
- A conditional REST request returns 304 at zero cost, page 2 included. That is
  what makes re-syncing affordable on the REST side.
- GraphQL has no ETags. It is affordable for the opposite reason: cost tracks
  page size, not node count.
- Below a configurable floor (default 500), sync work stops and interactive
  requests continue. The budget a person needs is not the budget a background
  job may finish.
- A 403 is two different things. `Retry-After`, an exhausted primary budget, or
  GitHub's own rate-limit wording mean wait; anything else is a permissions
  refusal that retrying only spends budget on.
- Page caps bound every walk, and a truncated run says so in its stats. A sync
  that stops early without saying so reads as complete.

## Health and observability

- `GET /livez` — liveness. Performs no I/O, so a database blip cannot turn into a
  restart loop.
- `GET /healthz` — readiness. Executes a real query and returns 503 with a
  readable body when the database is unreachable.
- Logs are structured (JSON outside development) and pass through a redaction
  processor that removes token-shaped strings and sensitive keys from every
  record, including records emitted by third-party libraries through the standard
  library. See `api/app/logging.py`.

REST transport errors use the same bounded retry policy as retryable HTTP
responses, then raise `RetriesExhaustedError` with no HTTP status. The scheduler
isolates unexpected per-repository sync failures and continues the batch; task
cancellation still propagates.
Hub and repository lists reuse the fifteen-minute visibility cache. Fresh positive
and negative decisions spend no GitHub requests. Expired decisions are checked
sequentially, once per repository per TTL, before aggregate history is served;
GitHub404 hides the repository and a later successful check restores it. This
bounded fanout preserves healthy repositories without trusting expired access.
A GitHub401 clears all user sessions and ciphertext and expires the browser
cookie. Other upstream failures return a recoverable502 asking the user to retry,
without ending the session or returning historical data under stale authorization.
Repository identity is the immutable GitHub node ID. On refreshed access checks,
an owner/name response for a different node denies access to the stored
repository and is not upserted. Sync rejects that response before ingesting any
other resources. A same-node rename or transfer updates the stored location and
retains the existing history. Positive cached access remains subject to its TTL.

Metadata fetches validate node identity inside a database savepoint. A mismatched
or missing node ID rolls back the response’s ETag before access denial or sync
failure is committed, so a later 304 cannot authorize the replacement identity.

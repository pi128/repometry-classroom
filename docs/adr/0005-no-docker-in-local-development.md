# 0005. No Docker in the local development path

Date: 2026-08-29
Status: Accepted

## Context

The brief called for Docker Compose to run Postgres, the API, and the web app
locally, with a Phase 0 done-criterion of "`docker compose up` gives a working
stack from a clean clone."

Docker was not installed on the machine the project was started on, and the
compose file would have been written and committed without ever being run. That is
the specific failure this decision is about: the criterion was written for a
machine that did not exist.

The wider version is that four students on four laptops would each have to install
Docker Desktop — a multi-gigabyte download, a licence question for anyone at a
large employer, and a VM competing for memory with the editor and browser — in
order to run a single Postgres instance. The team's stated experience level is
upper-division undergraduate with limited production exposure; Docker is one more
thing to debug that has nothing to do with the project's actual subject.

## Decision

The application depends on a `DATABASE_URL` and nothing else. How Postgres gets
there is each developer's problem, documented per platform in the README:
**Postgres.app** on macOS, the **EDB installer** on Windows. An existing local
Postgres 16 works as-is.

`make setup`, `make db-create`, `make migrate`, and `make dev` are the interface.
No compose file is committed. Anyone who prefers a container is free to run one —
nothing in the project can tell the difference.

**CI is unaffected.** GitHub Actions provides Postgres as a service container
natively, so the pipeline tests against a real Postgres 16 without Docker being
installed on any laptop.

**No SQLite fallback, in development or anywhere else.** Idempotent syncs depend
on Postgres upsert semantics (`INSERT ... ON CONFLICT`), and the migration tests
drop and recreate the `public` schema. A development database that differs from
the production one is exactly the kind of thing that works all semester and fails
during the demo.

## Alternatives Considered

**Docker Compose as specified.** One command for the whole stack, and a good line
in the report. Rejected: it makes a heavyweight install a prerequisite for
contributing, and we could not have verified the file we committed.

**Compose as an optional path, committed but unsupported.** Rejected for the same
reason in a smaller form. An unrun compose file in the repository is a file that
does not work, discovered by whoever trusts it first.

**SQLite for local development, Postgres in CI and production.** Removes the
database install entirely and is the most tempting option on the list. Rejected
outright: it would silently disable the upsert semantics the sync layer is built
on, and the failure would appear in Phase 2 as duplicate rows on a real repository
rather than as a test failure in Phase 0.

## Consequences

New developers install Postgres by hand, which is a documented ten-minute step
rather than a one-command bootstrap. The README carries per-platform instructions
and has to stay accurate.

In exchange there is no container runtime to debug, no compose file to drift, and
the development database is the same engine as the production one.

If the project is ever deployed somewhere that wants an image, a `Dockerfile` for
the API is a separate and much smaller decision — it does not bring compose or
local containers back with it.

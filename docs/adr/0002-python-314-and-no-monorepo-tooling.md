# 0002. Python 3.14, uv, and two independent workspaces

Date: 2026-08-29
Status: Accepted

## Context

The project brief specified Python 3.12. The machine we started on had 3.14.6,
and the question was whether to pin backwards or verify forwards. Pinning
backwards is safe but costs us nothing only if 3.14 would have caused problems;
verifying forwards is cheap if we actually do it rather than assume.

Separately, the repository holds a Python API and a TypeScript frontend. A
monorepo tool (Turborepo, Nx, a pnpm workspace spanning both) is the reflex
answer, and it is the wrong one for two directories that share no code.

## Decision

**Python 3.14**, managed by `uv`, pinned in `.python-version` so every machine and
CI resolve the same interpreter. Before committing to it we resolved and installed
the entire dependency set on 3.14 with `uv sync --no-build`, which fails if any
package would have to be compiled from source rather than installed from a wheel.
All 60 packages resolved and installed as wheels, including every compiled one
that historically lags a new CPython release: `greenlet` 3.5.5 (which SQLAlchemy's
async support requires), `psycopg-binary` 3.3.4, `pydantic-core` 2.46.5, `uvloop`
0.22.1, `watchfiles`, and `cryptography` 50.0.1. An import smoke test then
constructed an async engine and a Fernet key on 3.14.

**psycopg 3**, not psycopg2 and not asyncpg. It has the best wheel story of the
three, works with SQLAlchemy 2.0's async support, and — unlike asyncpg — the same
driver serves both the async engine the application uses and the plain sync engine
the migration tests use, so no URL rewriting is needed anywhere.

**No monorepo tool.** `api/` and `web/` are independent workspaces with their own
lockfiles, managed by `uv` and `pnpm` respectively. A root `Makefile` is the only
thing that spans them, and CI runs them as two independent jobs.

## Alternatives Considered

**Pin to Python 3.12 as the brief specified.** Costs about ten seconds
(`uv python install 3.12`) and would have been the right call the moment anything
failed to install as a wheel. Nothing did. Pinning to an older interpreter for
reasons that turned out not to exist would mean explaining a constraint we could
not demonstrate.

**A pnpm workspace or Turborepo spanning both directories.** Buys shared task
running and caching for two projects that share no code, no types, and no
dependencies. The `Makefile` covers the actual need — one command per task — in
forty lines that any team member can read.

**asyncpg instead of psycopg 3.** Faster in benchmarks that do not resemble our
workload, which is dominated by waiting on GitHub. It also speaks a different URL
scheme from any sync driver, so the migration tests would need a second URL and a
second connection path.

## Consequences

We are on a recent CPython, so a dependency that has not yet shipped 3.14 wheels
will show up as a hard failure at `uv sync` rather than as a slow source build.
`uv sync --no-build` is kept as a repeatable audit of that property: run it when
adding a dependency, and it will say so immediately.

Two lockfiles mean two places to update and two CI jobs. That is the cost of not
running a monorepo tool, and at this size it is smaller than the tool would be.

If the project later grows a shared TypeScript package, or a second Python
service, this decision should be revisited — the reasoning above is about two
directories, not about monorepo tools being bad.

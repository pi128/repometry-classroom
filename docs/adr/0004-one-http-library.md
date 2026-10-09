# 0004. One HTTP library, and ASGITransport instead of TestClient

Date: 2026-08-29
Status: Accepted

## Context

The brief specifies `httpx` for the GitHub client and `respx` for mocking it in
tests. Both are the right tools. The complication is that the version of Starlette
we depend on has deprecated `httpx` in its `TestClient` and now wants the separate
`httpx2` package instead — importing `starlette.testclient` with only `httpx`
installed emits a deprecation warning, which our `filterwarnings = ["error"]`
setting turns into a collection failure.

The obvious fix is to install `httpx2` as a test dependency. Both packages install
cleanly as wheels on Python 3.14 and coexist. But `respx` 0.23.1 patches `httpx`,
not `httpx2` — we checked its source. So installing both would leave us mocking
one HTTP stack while the test client exercises another, and the day someone writes
the GitHub client against `httpx2` because that is what the tests imported, respx
would silently stop intercepting anything.

## Decision

**One HTTP library: `httpx`.** The GitHub client uses it, and `respx` mocks it.

API tests drive the application through `httpx.ASGITransport` rather than
Starlette's `TestClient`. This is a handful of extra lines per test fixture, calls
the app in-process with no socket, and keeps the deprecated path out of the
project entirely.

## Alternatives Considered

**Install `httpx2` for `TestClient`, keep `httpx` for the client.** The smallest
diff. Rejected because it makes "which HTTP library does this file use?" a real
question in a codebase where the answer determines whether the mocking layer works
at all.

**Move everything to `httpx2` and drop respx for its `MockTransport`.** Coherent,
and probably where this ends up eventually. Rejected for now because respx gives
us route-level assertions — that a conditional request was sent with the right
`If-None-Match`, that a paginated endpoint was called exactly N times — and those
assertions are most of how Phase 2 proves the rate-limit and ETag behavior works.
Hand-rolling them on `MockTransport` is real work with no benefit today.

**Silence the deprecation warning.** Turns a signal into noise, and the first
thing `filterwarnings = ["error"]` exists to prevent.

## Consequences

Test fixtures are async and slightly more verbose than `TestClient` would be. In
exchange there is exactly one HTTP library in the project, and respx is guaranteed
to be patching the one the application actually uses.

Revisit when respx supports `httpx2`: at that point moving the whole project
across is a version bump and an import change, and this ADR gets superseded.

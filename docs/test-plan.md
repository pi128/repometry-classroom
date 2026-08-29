# Test plan

> Status: skeleton. Each phase appends the tests it added.

## Levels

- **Unit** (pytest, Vitest) — pure logic: metric formulas, rate-limit accounting,
  redaction, cursor arithmetic. No network, no database.
- **Integration** (pytest + real Postgres) — migrations, upsert idempotency,
  session handling. CI provides Postgres as a service container.
- **HTTP contract** (respx) — the GitHub client against recorded fixtures:
  304 handling, pagination, 202 from the statistics endpoints, 403/429 backoff.
- **Component** (Vitest + Testing Library) — panel states: empty, loading, stale,
  error, and insufficient-sample.

## Deliberately not tested

- GitHub's own behavior. We test our client against recorded responses; we do not
  assert that GitHub returns them. Assumptions about live behavior are verified
  once, by hand, in the Phase 2 spike, and written down here.
- Visual regression. Out of budget for twelve weeks; panel states are covered
  structurally instead.
- Load and concurrency beyond a single sync run. The upgrade path to Celery is
  documented, not exercised.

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
  assert that GitHub returns them. Assumptions about live behavior were verified
  once, by hand, before Phase 2 was designed — the measurements are in
  [`github-api-findings.md`](github-api-findings.md), and three of the brief's
  assumptions did not survive them.
- Secondary rate limits and the `Retry-After` backoff path. Provoking these means
  deliberately abusing the API against repositories we do not own. The backoff
  logic is tested against recorded 403 and 429 responses with `respx` instead.
  This is a real gap: we will have tested our reaction to a secondary limit
  without ever having seen one.
- Visual regression. Out of budget for twelve weeks; panel states are covered
  structurally instead.
- Load and concurrency beyond a single sync run. The upgrade path to Celery is
  documented, not exercised.

## Phase 0

| Level | Tests | Notes |
|---|---|---|
| Unit | `test_config.py` | Required settings, no defaulted secrets, SQLite rejected, both `CORS_ORIGINS` forms |
| Unit | `test_logging_redaction.py` | Nine cases. Verified by sabotage: breaking the scrubber fails six of them |
| Integration | `test_migrations.py` | Clean database reaches head, exactly one head, every migration reverses |
| HTTP | `test_health.py` | `/livez` and `/healthz`, including 503 against a real unreachable port |
| Component | `web/src/App.test.tsx` | Loading, loaded, and error states of the health panel |

A note on the redaction suite, because it is the one that nearly shipped broken.
Its first version asserted against captured stderr, and the capture came back
empty because of pytest fixture ordering — so every assertion of the form "the
token is absent from the output" passed against an empty string. The tests now
write to a stream the test owns, and the suite was checked by deliberately
disabling the scrubber to confirm it goes red.

Any test whose assertion is that something is *absent* deserves that check.

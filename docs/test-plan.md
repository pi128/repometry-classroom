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

## A rule: tests that assert absence get sabotage-checked

Three times now, a test asserting that something is **not** there has passed
without testing anything:

1. **Phase 0, log redaction.** The suite asserted a token was absent from captured
   stderr. Fixture ordering meant the capture returned an empty string, so every
   `assert TOKEN not in output` passed against `""`.
2. **Phase 1, the CSRF tests.** The test client used `http://test`. Our cookies
   carry `Secure` outside development, and Python's cookiejar rewrites a dotless
   host to `test.local` — so *no cookies were sent at all*, and every "rejected
   without the cookie" assertion passed for the wrong reason.
3. **Phase 1, `/api/me` not calling GitHub.** Asserting on a mock that was never
   installed would have looked identical to asserting on one that was never
   called.

The rule that follows: **when a test's assertion is that something is absent,
break the code it is testing and confirm the test goes red.** It costs one command
and it is the only way to tell a passing test from an empty one.

**One trap in the check itself.** Sabotage is applied by editing a file and undone
by copying the original back. If the two versions are the same size and both
writes land in the same filesystem second, Python treats the cached `.pyc` as
still valid and keeps executing the sabotaged bytecode — so the restore appears
to fail and the real code looks broken. This happened once, during the rate
limiter work, with two edits that cancelled out to the same byte count. `make test`
now sets `PYTHONDONTWRITEBYTECODE=1` so it cannot recur.

Note the direction of the hazard: stale bytecode makes a restored file look
**broken**, never fixed. A sabotage check that ends green is therefore always
trustworthy; only an unexplained red needs a second look.

Applied so far — each of these was verified to fail when the relevant code was
disabled:

| Guard | Tests that go red when it is removed |
|---|---|
| Log redaction | 6 of 9 |
| Token encryption | 5 of 8 |
| Models match migrations | 1 (the drift check) |
| OAuth state ↔ cookie binding | 2 |
| `redirect_to` validation | 3 |
| Single-use state | 1 |
| Session expiry | 1 |
| Sign-out deleting the row | 2 |
| Revocation ending *all* sessions | 1 |
| Outage not treated as revocation | 1 |
| Avatar URL scheme check + 401-is-not-an-error | 5 |

## Phase 1

| Level | Tests | Notes |
|---|---|---|
| Unit | `test_crypto.py` | Round trip, IV randomness, tampering, key rotation, actionable errors |
| Unit | `test_config.py` | Startup names every missing secret at once; `SESSION_SECRET` stays deleted |
| Integration | `test_auth_login.py` | Authorize URL, scope, hashed storage, cookie binding, open-redirect, rate limiting |
| Integration | `test_auth_callback.py` | The four rejections, encrypted storage, GitHub's 200-with-error body, renames |
| Integration | `test_auth_session.py` | `/api/me`, expiry, sign-out scope, and the full sign-in → refresh → sign-out loop |
| Integration | `test_auth_revocation.py` | 401 vs undecryptable vs outage; all-sessions vs one |
| Component | `web/src/App.test.tsx` | Signed out, loading, signed in, sign-out, `?auth=` outcomes, unreachable API |
| Component | `web/src/components/Avatar.test.tsx` | Four rejected URL schemes |
| Manual | Browser, against the running stack | Signed-out screen, credentialed CORS, link target, notice banner and its removal from the URL |

### Still not tested, deliberately

- **The live OAuth round trip.** Every GitHub interaction is mocked with `respx`.
  A real sign-in needs an OAuth App registered by a human, and it is the one step
  no test can stand in for. It is the first thing to do by hand.
- **Secondary rate limits and `Retry-After`.** Unchanged from Phase 0: provoking
  them means abusing the API against repositories we do not own.
- **Concurrent callbacks for the same state.** The single-use delete happens
  before the comparison so a race loses rather than double-signs-in, but two
  genuinely simultaneous requests are not exercised.

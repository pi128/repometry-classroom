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

**Sabotage one guard at a time.** Removing three at once during the pagination
work produced a run that never terminated rather than one that went red — the
page cap and the query-string handling protect each other, and without both the
paginator re-read page one forever. A hung check tells you nothing and costs two
minutes to notice.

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


## Phase 2

| Level | Tests | Notes |
|---|---|---|
| Unit | `test_github_budget.py` | Two independent budgets from headers only; the floor; window rollover; per-user isolation |
| Unit | `test_github_backoff.py` | The 403 split — secondary limit versus permissions; full jitter; bounded attempts |
| Unit | `test_github_pagination.py` | Link parsing; the page cap reporting truncation; 304 as "unchanged" not "empty" |
| Unit | `web/src/lib/time.test.ts` | Never-synced, staleness, clock skew |
| Integration | `test_models_ingestion.py` | What the schema guarantees: unique node IDs, nullable authors, forks sharing a SHA |
| Integration | `test_github_rest.py` | Conditional requests, ETag storage, the pre-flight budget refusal |
| Integration | `test_github_graphql.py` | Failure inside a 200; partial data as failure; points recorded even when a query fails |
| Integration | `test_repositories.py` | The picker, and the access check's negative cases |
| Integration | `test_sync.py`, `test_scheduler.py` | The lock, run records, freshness, one broken repository not stopping the rest |
| Integration | `test_pull_request_sync.py` | The watermark walk, the overlap, withdrawn review requests |
| Integration | `test_issue_commit_sync.py` | Pull requests filtered out of the issues feed; merge flagging |
| **Recorded** | `test_fixture_sync.py` | The whole pipeline over 200 real pull requests, 200 issue-feed items, 100 commits |
| Component | `web/src/components/RepositoryList.test.tsx` | Empty, listed, syncing, failed, partially-read |

### The recorded fixture is the one that finds things

See ADR 0010. Hand-written fixtures agree with whatever the code assumes; the
recording does not. It found two bugs within minutes — a truncation check reading
the wrong field, and a fixture repository with issues disabled — and neither was
reachable any other way.

It is a snapshot and will drift. Re-record at the start of any phase that touches
ingestion: `GH_TOKEN=$(gh auth token) uv run python scripts/record_fixture.py`.

### Still not tested, deliberately

- **Secondary rate limits and `Retry-After` against the live API.** Unchanged
  since Phase 0: provoking them means abusing the API against repositories we do
  not own. The backoff path is tested against recorded 403 and 429 responses, so
  we have tested our *reaction* to a secondary limit without ever having seen one.
- **A repository large enough to exhaust the hourly budget mid-sync.** The pause
  path is unit-tested; nothing has run against a repository big enough to reach
  it for real.
- **Two syncs racing across processes.** The advisory lock is tested by taking it
  and confirming the second attempt steps aside, which is the mechanism — but
  everything runs in one process, so the lock has never arbitrated between two.
- **The live OAuth round trip.** Still the one step no test substitutes for, and
  still waiting on an OAuth App.

## Phase 3

API suite: 266 tests at the end of Phase 2, 332 after the final-review fixes in Phase 3.

| Level | Tests | Notes |
|---|---|---|
| Unit | `test_metrics_stats.py` | Percentile vs Postgres `percentile_cont`; n=4 suppressed, n=5 not; window validation; UTC weeks |
| Unit | `test_metrics_turnaround.py` | Request/review pairing: re-request, superseded, removed before/after answer, outstanding |
| Integration | `test_metrics_bots.py`, `test_metrics_pr.py`, `test_metrics_first_review.py`, `test_metrics_other.py` | One hand-built dataset per edge rule, expected values worked out in the test |
| Integration | `test_metrics_service.py` | Weekly buckets, shares, per-reviewer, a never-synced repository |
| HTTP | `test_metrics_endpoint.py` | 401, 404 (unknown and someone else's), 422 windows, response shape |
| Golden | `test_metrics_golden.py` | Every sample and summary over the recorded pydantic slice |
| Component | `web/src/components/MetricsView.test.tsx`, `web/src/lib/metrics.test.ts` | Tile formatting, suppressed state, chart gaps |

### Guards verified by sabotage

| Guard | Test that goes red when it is removed |
|---|---|
| n < 5 suppression | `test_four_items_are_suppressed_and_five_are_not` |
| Naive datetime read as UTC | `test_naive_datetimes_are_read_as_utc_and_offsets_normalised` |
| BOT_LOGINS applied | `test_typed_bots_and_listed_logins_are_not_human` |
| Clock starts at ready_for_review | `test_cycle_time_starts_at_ready_for_review_when_there_is_one` |
| Bot-authored PRs excluded and counted | `test_bot_authored_prs_are_excluded_and_counted` |
| `closed_unmerged` ignores bot-authored PRs (fix round) | `test_closed_unmerged_count_ignores_bot_authored_prs` (red before the fix: count 2, expected 1) |
| Self-review excluded from participation | `test_participation_counts_distinct_people_and_keeps_zero` |
| Window end exclusive | `test_window_is_inclusive_at_since_and_exclusive_at_until` |
| Review-while-draft clamps to 0 | `test_a_review_while_draft_clamps_to_zero` |
| Drafts not "awaiting review" | `test_open_prs_waiting_on_a_first_review_are_counted` |
| Supersede guard (request superseded by the next one) | `test_an_unanswered_request_is_superseded_by_the_next_one` (alone; see below) |
| Removed request excluded | `test_a_request_removed_before_any_review_is_excluded` |
| Bot reviewers excluded from turnaround | `test_turnaround_from_the_database` |
| Self-review does not answer a request (fix round) | `test_a_self_review_does_not_answer_a_request` |
| Bot-authored PRs excluded from turnaround and counted (fix round) | `test_bot_authored_pull_requests_are_counted_not_measured` |
| Merge commits excluded | `test_commits_per_author_per_week_skipping_merges` (the recording has none, so the golden file cannot pin this) |
| Unlinked bot commits excluded (bot email clause) | `test_bot_commits_are_excluded_linked_or_not` |
| Commit frequency counts whole ISO weeks only (final-review fix) | `test_a_window_starting_mid_week_drops_that_partial_week`, `test_a_window_ending_mid_week_drops_the_trailing_partial_week`, `test_a_window_with_no_whole_week_has_no_samples` (raw window: all three red; the exactly-whole-weeks test stays green by design) |
| Empty email is not an identity | `test_an_empty_email_with_no_account_is_unattributed` |
| Only completed issues | `test_lead_time_counts_completed_issues_only` |
| Share of nothing suppressed | `test_a_share_of_nothing_is_suppressed_not_a_division_by_zero` (the never-synced repository test in `test_metrics_service.py` also goes red) |
| Access check on metrics | `test_someone_elses_repository_is_a_404_not_a_403` |

Guards that are **not separable**, and why. Each is still pinned; no test goes
red for the guard on its own:

- **Deleted reviewer excluded from first review** (replacing the inner join in
  `qualifying_reviews` with an outer join): stays green. A null reviewer makes
  `is_human(reviewer)` evaluate to NULL, so the WHERE clause drops the row
  anyway. The exclusion is enforced twice, by the join and by the filter, and
  `test_deleted_accounts_neither_crash_nor_count_as_self_review` pins the
  behaviour either way.
- **Supersede guard in turnaround**: only
  `test_an_unanswered_request_is_superseded_by_the_next_one` goes red.
  `test_a_re_request_starts_a_new_clock` stays green, because the bisect already
  gives each request its nearest later review; the guard matters only when a
  review falls after the next request.
- **UTC conversion in commit frequency** (`timezone("UTC", ...)`): stays green
  under `PGTZ=America/New_York`. It is not separable at this layer; the
  conversion is pinned only by the explicit `timezone()` call, which a reader
  can see.
- **Golden file, bot commits**: removing the `is_human` clause alone, or the
  bot-email clause alone, leaves the golden test green, because all 9 bot
  commits in the recording are `dependabot[bot]` with a `[bot]@users.noreply`
  email, which both clauses catch. Removing both turns it red
  (`dependabot[bot]` appears in commit frequency). The golden file pins them
  only as a pair; each guard alone is pinned by
  `test_bot_commits_are_excluded_linked_or_not`.

### Golden file spot-checks against github.com

All 21 checked on 2026-10-07 (pull request and issue facts via `gh api`). The
golden file stores timestamps in UTC; values below are seconds.

| Metric | Item | Golden | GitHub | Match |
|---|---|---|---|---|
| cycle_time | #13220 | 7885140 s | ready_for_review 2026-05-28T07:35:06Z -> merged 2026-08-27T13:54:06Z = 91d 6:19:00 = 7885140 s | yes |
| cycle_time | #13443 | 285348 s | created 07-13T20:58:07Z -> merged 07-17T04:13:55Z = 3d 7:15:48 = 285348 s | yes |
| cycle_time | #13485 | 812895 s | created 07-20T09:51:09Z -> merged 07-29T19:39:24Z = 9d 9:48:15 = 812895 s | yes |
| time_to_first_review | #13443 | 170226 s | created 07-13T20:58:07Z -> dmontagu 07-15T20:15:13Z = 1d 23:17:06 = 170226 s | yes |
| time_to_first_review | #13503 | 79819 s | created 07-26T08:46:25Z -> Viicos 07-27T06:56:44Z = 22:10:19 = 79819 s | yes |
| time_to_first_review | #13490 | 16212 s | created 07-22T10:00:16Z -> Sanjays2402 14:30:28Z = 4:30:12 = 16212 s | yes |
| review_turnaround | #13572 @Viicos | 3588 s | review_requested 08-05T20:13:31Z -> APPROVED 21:13:19Z = 59:48 | yes |
| review_turnaround | #13220 @Viicos | 54244 s | review_requested 08-25T16:53:20Z -> COMMENTED 08-26T07:57:24Z = 15:04:04 | yes |
| review_turnaround | #13702 @davidhewitt | 5415 s | review_requested 08-24T14:20:19Z -> APPROVED 15:50:34Z = 1:30:15 | yes |
| pr_size | #13485 | 7 | additions 4 + deletions 3 | yes |
| pr_size | #13503 | 3 | additions 3 + deletions 0 | yes |
| pr_size | #13505 | 1755 | additions 1461 + deletions 294 | yes |
| commit_frequency | Viicos, week of 2026-07-27 | 10 | 10 non-merge commits authored 07-27..07-31 (gh commits?author=) | yes |
| commit_frequency | davidhewitt, week of 2026-08-03 | 3 | 3 commits (08-03 x2, 08-06) | yes |
| commit_frequency | Kropiunig, week of 2026-08-24 | 2 | 2 commits (08-24, 08-27) | yes |
| issue_lead_time | #13609 | 1592 s | created 08-08T20:53:06Z -> closed 21:19:38Z, completed | yes |
| issue_lead_time | #13707 | 980 s | created 08-25T15:45:28Z -> closed 16:01:48Z, completed | yes |
| issue_lead_time | #13325 | 5054409 s | created 06-20T08:32:27Z -> closed 08-17T20:32:36Z = 58d 12:00:09, completed | yes |
| review_participation | #13443 | 2 | human reviewers dmontagu, samuelcolvin | yes |
| review_participation | #13485 | 0 | no reviews | yes |
| review_participation | #13220 | 1 | Viicos only (davidhewitt is author; coderabbitai[bot], macroscopeapp[bot] excluded) | yes |

### Still not tested, deliberately

- Per-file PR size (ignored globs): not ingested; the metric says "all files".
- Co-author trailers and email aliasing: commit messages are not stored.
- Metric performance on a large repository: measured in Phase 5 against astral-sh/ruff.

## Phase 4

### Golden file spot-checks: repository overview and contributors

Checked on 2026-10-09 via `gh api` (authenticated, same data github.com renders).
Contributors and languages were recorded on 2026-10-09, so they match today exactly.
The pull request slice was recorded on 2026-08-31 and is bounded (91 merged pull
requests in the golden window against 185 on GitHub), so window counts are expected
to be lower than GitHub's, never higher.

| Check | Golden | GitHub today | Match |
|---|---|---|---|
| All-time #1 | samuelcolvin 1170 | samuelcolvin 1170 | yes |
| All-time #2 | Viicos 720 | Viicos 720 | yes |
| All-time #3 | dependabot[bot] 459 (bot) | dependabot[bot] 459 | yes |
| All-time #4, #5 | sydney-runkle 453, dmontagu 356 | same | yes |
| Contributors incl. anonymous | 817 (359 anonymous) | `contributors?anon=1` last page = 817 | yes |
| Languages, in order | Python 6283477, Rust 1329455, Makefile 9310, JavaScript 3242, HTML 2474, Shell 2167 | identical bytes and order | yes |
| Window row: Viicos merged PRs | 55 | 80 (`merged:2026-06-02..2026-08-30`) | expected gap: bounded recording slice, not a formula error |
| Window row: davidhewitt merged PRs | 4 | 8 (same query) | expected gap: same cause |

The golden window rows cannot be matched to github.com one for one while the slice is
bounded; the all-time and language rows (recorded today) are exact.

Stored-token revocation tests inject synthetic GitHub401s into suggestions, add,
detail, shared data authorization, manual ingestion and the scheduler. They verify
all local sessions and ciphertext are removed and interactive responses expire
the cookie. Transient GitHub failures must preserve authentication.
OAuth access-log regression tests exercise the production formatter with raw,
percent-encoded and uppercase code/state query keys. Proxy logs are outside this
formatter and must independently omit callback query strings.
OAuth state claims are tested with two independent real PostgreSQL transactions
released together; exactly one may accept the state. Browser binding, expiry and
replay checks remain covered by callback tests. No real GitHub login is used.
OAuth adapter failures (transport timeout, invalid JSON, non-object and malformed
identity/token fields) must redirect to failed sign-in, clear the transaction
cookie, consume state and create no session. Synthetic adapter mocks cover both
exchange and viewer lookup; unexpected programming errors remain visible.
Repository add validates owner/name as GitHub segments before any outbound
lookup: ASCII alphanumeric owners with single internal hyphens (39 characters),
and names containing ASCII letters, digits, dots, underscores or hyphens (100
characters), excluding dot segments. Tests reject URL delimiters, percent escapes,
traversal, whitespace and invalid lengths; valid mixed segments still resolve.
The audit showed unintended GitHub endpoint selection, not external-host SSRF.

OAuth viewer string lengths are checked at each storage boundary: node ID and
login allow 255 characters, nullable avatar URL allows 1024. Boundary-sized values
still sign in; one-character overflow fails sign-in cleanly before any SQL write.

# Phase 3 — Metrics: design

Status: approved 2026-10-07. Plan: docs/superpowers/plans/2026-10-07-phase-3-metrics.md

## What this phase delivers

The seven metrics in `docs/metrics.md`, end to end: the SQL that measures them, one
API endpoint that serves them, and a metrics view in the web app with a stat tile
and a weekly trend chart for each. The stub `docs/metrics.md` becomes the
reference: every formula, every edge-case rule, and the test that pins it.

Success means: pick a repository, see seven numbers (median, p75, sample size)
and seven trends, and be able to point at the test that proves each number is
computed the way the doc says.

## Rules that apply to every metric

These are already promised in `docs/metrics.md` and are restated here because the
design has to enforce them in one place, not seven.

- **Median and p75, never a mean.** Percentiles use linear interpolation, the
  same definition as Postgres `percentile_cont`.
- **Every figure carries `n`.** Fewer than 5 items → the figure is `null` with
  `suppressed: true`, not a number with a caveat.
- **Bots are excluded** from every people-based metric: `github_actors.is_bot`,
  plus a configurable `BOT_LOGINS` setting (comma-separated, case-insensitive)
  for bots GitHub types as users (`pre-commit-ci`, `codecov`, …).
- **A window is `[since, until)`** on the metric's *closing* event (merged_at
  for cycle time, closed_at for lead time, submitted_at for reviews, authored_at
  for commits). Default: the last 90 days ending now. Items still open are not
  in the distribution; they are reported as an `open` count where that is
  meaningful, because "12 PRs waiting on a first review" is information.
- **Durations are seconds** in the API. Formatting is the web's job.

## The seven metrics — decisions

| Metric | Formula | Decisions made here |
|---|---|---|
| PR cycle time | `merged_at − coalesce(ready_for_review_at, created_at)` for merged PRs | Closed-unmerged PRs are excluded and counted separately. "Draft period excluded" is implemented as *start the clock at `ready_for_review_at` when present*: `merged_at − coalesce(ready_for_review_at, created_at)`. Only the first ready event is stored, so a PR re-drafted later keeps its second draft period in the figure. |
| Time to first review | first qualifying review's `submitted_at` − `coalesce(ready_for_review_at, created_at)` | Qualifying = submitted, not by the PR author, not a bot, any state (a COMMENTED review is a response). Reviews submitted *before* ready_for_review (reviewed while draft) clamp to 0, not negative. Merged with zero qualifying reviews → counted as `merged_unreviewed`, not in the distribution. |
| Review turnaround | per (request, reviewer): first qualifying review by that reviewer at/after `requested_at` − `requested_at` | Team requests (`reviewer_id` null) excluded — we can't know who on the team answered. A request removed before any review is excluded. A re-request starts a new clock. Requests never answered are counted as `outstanding`. Reported overall **and per reviewer** (per-reviewer rows also suppressed under n=5). |
| PR size | `additions + deletions` for merged PRs | **Ignored globs are deferred**, see "Out of scope". The tile says "lines changed, all files". |
| Commit frequency | commits per author per ISO week on the default branch | Merges excluded (`is_merge`). Author identity = `author_id` when linked, else lower-cased `author_email`. The figure is median/p75 of **commits per active author-week** (weeks with zero commits for an author are not invented). Co-author trailers deferred — commit messages aren't stored. |
| Issue lead time | `closed_at − created_at` | Only `closed_reason = 'completed'` (or null, which older GitHub data returns for completed). `not_planned` excluded and counted. Reopened issues use their final `closed_at` — we don't store the reopen history, stated in the doc. |
| Review participation | (a) distinct non-bot, non-author reviewers per merged PR; (b) share of merged PRs with ≥1 qualifying review | (a) is median/p75; (b) is a single percentage with its `n`. |

## Architecture

```
api/app/metrics/
  window.py        # Window(since, until) + default + validation
  stats.py         # percentile(), summarize(samples) -> Summary(n, median, p75, suppressed)
  bots.py          # the one bot predicate every query uses
  queries.py       # one function per metric: SQL -> list of samples (+ side counts)
  service.py       # compute_all(session, repo_id, window) -> MetricsReport
api/app/routers/metrics.py   # GET /api/repositories/{id}/metrics?since=&until=
```

**SQL returns samples; Python summarises.** Each query returns one row per item
(PR number + duration, reviewer + duration, …) instead of a percentile. Two
reasons: the golden files can then pin *which* items were counted, which is where
edge-case bugs actually hide (a percentile can come out right by accident); and
the weekly trend is the same summary applied to samples grouped by week, so
there's one percentile implementation, not fourteen. Repos in scope are
thousands of items, not millions — fetching samples is cheap.

**Endpoint.** One call returns all seven metrics, each as
`{summary: {n, median, p75, suppressed}, weekly: [{week, n, median, p75, suppressed}], counts: {...}}`,
plus the window and the repository's `last_synced_at` so the page can say how
fresh the numbers are. Access uses the existing `visible_to` rule: a repository
the user can't see is a 404, not a 403. `since >= until` or a window longer than
2 years is a 422.

**Web.** A metrics view opened from the repository list (no router dependency —
the app is one page today; a `?repo=<id>` query param keeps it linkable). Window
picker (30 / 90 / 180 days). Seven cards: stat tile (median, p75, n) above a
Recharts weekly line of the median, with suppressed weeks drawn as gaps rather
than zeros. Durations formatted by a new `formatDuration()` in `lib/time.ts` ("3.2 h", "4.1 d"). Suppressed
metrics show "Not enough data (n = 3)", never a number.

## Testing

Two layers, because a golden file on its own is a snapshot and proves nothing
the first time it's written.

1. **Hand-built cases per edge rule.** Small synthetic datasets inserted
   through the models, with expected values worked out by hand in the test:
   self-review ignored; bot review ignored; review-while-draft clamps to 0;
   removed request excluded; re-request restarts; team request excluded;
   not_planned excluded; merge commit excluded; email-only author counted; n=4
   suppressed and n=5 not; window edges inclusive/exclusive. Each one gets the
   break-it-and-watch-it-fail check from `docs/test-plan.md`.
2. **Golden file over the pydantic fixture.** Seed via the same path as
   `seed_demo.py`, compute with a fixed window ending 2026-08-31, compare
   against `api/tests/golden/pydantic-metrics.json` (samples + summaries).
   Regenerated only by `scripts/update_golden.py`, never by the test. Before the
   first golden is committed, spot-check at least three samples per metric
   against github.com by hand and note them in the test plan.

Plus: `stats.percentile` checked against Postgres `percentile_cont` on the same
inputs; endpoint tests for 401/404/422 and suppression; web tests for tile
formatting, suppressed state, and gaps in the chart.

## Out of scope (stated, not forgotten)

- **PR size ignored globs** (lockfiles, vendored, generated). Needs per-file
  data from GraphQL's `files` connection — a new ingestion field, a re-record,
  and a cost measurement. Candidate for Phase 4. Until then the metric is
  honestly labelled "all files".
- **Co-author trailers and email aliasing** beyond lower-casing — needs commit
  messages and a mapping UI.
- **Full reopen / re-draft history** — ingestion keeps the first ready event and
  the final close, as `docs/metrics.md` already says.
- **Caching computed metrics.** Recomputed per request; revisit if a large
  repository (the Phase 5 ruff target) makes it slow.
- **Cross-repository or team roll-ups.**

## Deliverables

- `api/app/metrics/*`, `api/app/routers/metrics.py`, `BOT_LOGINS` setting.
- `docs/metrics.md` rewritten from stub to reference; a new ADR
  (0011: samples in SQL, summaries in Python; median/p75 with n≥5 suppression).
- Test-plan rows for every new absence/exclusion test.
- Web metrics view with seven cards.
- Tests: hand-built edge cases, golden file, endpoint, web.

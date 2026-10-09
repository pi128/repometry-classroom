# 0011. Samples in SQL, summaries in Python; median/p75 with n ≥ 5

Date: 2026-10-07
Status: Accepted

## Context

Phase 3 computes seven metrics, each as an overall figure, a weekly trend, and
(for review turnaround) a per-reviewer breakdown: dozens of percentiles per page.
Postgres can compute them directly with `percentile_cont`. The repositories in
scope hold thousands of items, not millions. The edge-case rules -- self-reviews,
bots, re-requested reviews, draft periods, issues closed as duplicate -- are
where these metrics go wrong, and a wrong rule can still produce a plausible
median.

## Decision

Each metric's SQL returns **one row per counted item** (a pull request, a
request/review pair, an author-week) with its value and closing timestamp.
Python summarises: one `percentile` (linear interpolation, matching
`percentile_cont`, checked against it by a test) and one `summarize` that
suppresses anything under five items. The weekly trend and the per-reviewer rows
are the same `summarize` over subsets. Review turnaround's request/review
pairing is pure Python, because its rules are the hard part and they are
testable without a database that way.

Medians and p75s only, never means: these distributions are right-skewed, and
one PR left open for a year moves a mean further than a month of normal work.

## Alternatives Considered

- **Percentiles in SQL** (`percentile_cont` per metric, grouped by week). Fewer
  rows over the wire, but fourteen-plus percentile expressions to keep in step,
  and a test could assert only the final number, not which items produced it.
- **Means with a caveat.** Rejected: see above, and a caveat on a dashboard
  tile is not read.
- **No suppression; show n beside every number.** Rejected: a median of two is
  displayed with the same weight as a median of two hundred.

## Consequences

The golden file can pin which items were counted, which is where bugs hide.
Fetching samples costs memory proportional to the item count; acceptable for
the repositories in scope, revisit for the Phase 5 large-repository target
(astral-sh/ruff). Metrics are recomputed per request; caching is deferred until
measured to be needed.

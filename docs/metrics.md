# Metrics

> Status: stub. Phase 3 fills in each formula, its SQL, and its golden-file test.

Every metric below is reported as a **median and p75**, never a mean: cycle time
distributions are heavily right-skewed and one stale pull request makes a mean
meaningless. Every figure carries its sample size, and any figure computed from
fewer than five items is suppressed rather than displayed with a caveat.

| Metric | Definition | Edge cases |
|---|---|---|
| PR cycle time | `merged_at - created_at` | Never merged; closed unmerged; draft period excluded |
| Time to first review | First non-author review - `ready_for_review_at` (fallback `created_at`) | Self-reviews; bot reviews; merged with zero reviews |
| Review turnaround | Per reviewer, median of (submitted - requested) | Re-request; request removed; team-level requests. `requested_at` comes from PR timeline events, which cost nothing extra to fetch — measured, see `github-api-findings.md` §3 |
| PR size | `additions + deletions`, minus ignored globs | Lockfiles; vendored paths; generated diffs |
| Commit frequency | Commits per author per ISO week on the default branch | Merge commits excluded; co-author trailers; email aliasing. **Not sourced from `/stats/commit_activity`** — it covers 52 weeks only and can return 202 indefinitely |
| Issue lead time | `closed_at - created_at` | Reopened; closed as not planned |
| Review participation | Distinct reviewers per PR; share of PRs with >=1 review | Bot accounts excluded via configurable list |


## What ingestion fixes, and what it leaves open (Phase 2)

Ingestion stores raw facts and computes nothing. Three choices it makes are worth
knowing before the formulas are written, because they bound what Phase 3 can say.

**`ready_for_review_at` is the earliest such event.** A pull request can be
flipped back to draft and readied again; only the first is stored. For
time-to-first-review that means the clock starts when it first became reviewable,
which reads a repeatedly-redrafted pull request as slower than a reviewer would.
The events are in GitHub's timeline if a later phase wants the full history.

**Review turnaround has real request events to work with.** `review_requests`
holds one row per request with `removed_at` filled in when a withdrawal cancels
it, so "requested twice, removed once" and "requested but never reviewed" are
both representable. Turnaround is a join, not a stored column.

**`first_review_at` is deliberately not stored.** It is a function of the rows in
`reviews`, and a cached derivative goes wrong silently when its inputs change.

**Pull requests are excluded from the issues feed at ingestion.** In the recorded
fixture, 131 of 200 items from `/issues` were pull requests. Left in, issue lead
time would be dominated by them and would look far better than reality.

**Commits carry no diff size.** The list endpoint omits it; pull request size
comes from GraphQL on the pull request instead. Merge commits are stored and
flagged rather than dropped, so excluding them stays a metric decision.

**Bots are flagged, not filtered.** `github_actors.is_bot` comes from GitHub's own
typing. Excluding them from review participation is a metric decision, and the
configurable list the brief asks for layers on top of the flag.

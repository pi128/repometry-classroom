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

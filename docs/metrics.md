# Metrics

Every metric is reported as a **median and p75**, never a mean: cycle time
distributions are heavily right-skewed and one stale pull request makes a mean
meaningless. Percentiles use linear interpolation, the definition of Postgres
`percentile_cont` (checked by `test_percentile_matches_postgres_percentile_cont`).
Every figure carries its sample size `n`, and any figure from fewer than five
items is `null` with `suppressed: true` -- the summary, each weekly bucket, and
each per-reviewer row alike.

Served by `GET /api/repositories/{id}/metrics?since=&until=`. The window is
`[since, until)` on each metric's **closing event**, defaulting to the last 90
days; it may not be empty or longer than two years (422). Naive datetimes are
read as UTC. Weeks are ISO weeks (Monday) in UTC. Durations are seconds.

## Who counts

- **Bots** are excluded everywhere people are counted: `github_actors.is_bot`,
  plus `BOT_LOGINS` (default `pre-commit-ci,codecov`) for bots GitHub types as
  users. Commits whose address ends `…[bot]@users.noreply.github.com` are bots
  too, whether or not the commit is linked to an account.
- **Pull requests and issues authored by a bot** leave every PR/issue metric and
  are counted as `bot_authored`. A **deleted author** is kept.
- **Counts apply the same human / deleted-author rule as the samples**, except
  `bot_authored` and `bot_commits`, which count what that rule left out. They do
  **not** all cover the same population as the samples: each count is a
  different slice, and the table below says which. Some are current state, not
  windowed at all.

| Count | What it counts | Windowed? |
|---|---|---|
| `closed_unmerged` | human or deleted-author PRs closed without merging | yes, on `closed_at` |
| `merged_unreviewed` | PRs merged with no qualifying review ever | yes, on `merged_at` (the samples are windowed on the first review, so this is a different set) |
| `awaiting_first_review` | open, non-draft PRs with no qualifying review yet | no, current state |
| `outstanding` | requests on open PRs with no answer, not removed, not superseded | no, current state |
| `team_requests` | review requests with no individual reviewer (see below) | yes, on `requested_at` (the samples are windowed on the answering review) |
| `size_unknown` | merged PRs with additions or deletions missing | yes, on `merged_at` |
| `open` (issues) | open issues by human or deleted authors | no, current state |
| `closed_<reason>` (issues) | issues closed for any reason other than completed | yes, on `closed_at` |
| `unattributed` | non-merge commits with no account and no (or an empty) email | yes, whole weeks only |
| `bot_commits` | non-merge commits excluded as bots, linked or by `[bot]@` address | yes, whole weeks only |
| `bot_authored` (PRs) | bot-authored PRs merged in the window | yes, on `merged_at` |
| `bot_authored` (turnaround) | review **requests** to a human reviewer on bot-authored PRs | yes, on `requested_at` |
| `bot_authored` (issues) | bot-authored issues closed in the window, **any** close reason | yes, on `closed_at` |

- **`team_requests` is broader than teams.** Ingestion stores a null reviewer
  for any requested reviewer it cannot parse, so requests to a team, a deleted
  account, or a mannequin are all counted here.
- A **qualifying review** is submitted, by a known human who is not the PR's
  author, in any state (a COMMENTED review is a response). A review whose
  reviewer account was deleted is excluded: we cannot show it was not the
  author or a bot.

## The seven

| Metric | Formula | Closing event | Excluded, and counted as | Tests |
|---|---|---|---|---|
| PR cycle time | `merged_at − coalesce(ready_for_review_at, created_at)`, clamped at 0 (`greatest(…, 0)`) | `merged_at` | closed unmerged (human or deleted-author PRs only) → `closed_unmerged`; bot-authored → `bot_authored` | `test_metrics_pr.py` |
| Time to first review | first qualifying review − `coalesce(ready_for_review_at, created_at)`, clamped at 0 | first qualifying review | merged with none → `merged_unreviewed`; open, not draft, none yet → `awaiting_first_review` | `test_metrics_first_review.py` |
| Review turnaround | per (request, reviewer): answering review − `requested_at` | the answering review | team requests → `team_requests`; unanswered on open PRs → `outstanding`; withdrawn and superseded requests are dropped; bot-authored PRs are excluded and their requests to a human reviewer, requested in the window, are counted as `bot_authored`. Reviews by the PR's own author never answer a request | `test_metrics_turnaround.py` |
| PR size | `additions + deletions`, all files | `merged_at` | unknown size → `size_unknown` | `test_metrics_pr.py` |
| Commit frequency | commits per author per ISO week, default branch, merges excluded; **whole weeks only** (below) | `authored_at` | no account and no email → `unattributed`; bots → `bot_commits` | `test_metrics_other.py` |
| Issue lead time | `closed_at − created_at`, closed as `completed` (or null) | `closed_at` | every other reason → `closed_<reason>` (`closed_not_planned`, `closed_duplicate`, …); still open → `open` | `test_metrics_other.py` |
| Review participation | (a) distinct qualifying reviewers per merged PR, zeros included; (b) share of merged PRs with ≥ 1 | `merged_at` | bot-authored → `bot_authored` | `test_metrics_pr.py`, `test_metrics_service.py` |

**Which review answers which request.** A request's answer is the reviewer's
first review at or after the request, and before that reviewer's next request
on the same PR. A re-request starts a new clock. A request removed at or before
its answer is dropped, and so is one superseded by a later request before
anyone answered it. Turnaround is also reported per reviewer, busiest first.

**Commit frequency counts only whole ISO weeks.** Windows are rarely week-aligned,
and a week the window cuts through would undercount an author yet still enter
the distribution, dragging the median down and making the trend's last point
"this week so far". So only commits with `authored_at` from the first Monday
00:00 UTC at or after `since` (`since` itself if it is one) up to the Monday
00:00 UTC at or before `until` are used, and `unattributed` and `bot_commits`
use the same range. The window is not widened. If no whole week fits, there are
no samples.

**Commit identity** is the linked account, else the lower-cased email (an empty
email is no email).
Co-author trailers and aliasing between someone's emails are not handled.
Commit messages aren't stored.

**What is measured imperfectly, on purpose:**
- Only the first `ready_for_review` event is stored, so a PR re-drafted later
  keeps its second draft period in cycle time.
- Issue lead time uses the final `closed_at`; reopen history is not stored.
- PR size counts every file, lockfiles and generated code included; ignoring
  them needs per-file data (Phase 4 candidate).

## Golden file

`api/tests/golden/pydantic-metrics.json` pins every sample and summary over the
recorded pydantic/pydantic slice, window 2026-06-02 → 2026-08-31. Regenerate it
with `cd api && set -a && . ../.env && set +a && uv run python scripts/update_golden.py` and review the diff:
a changed golden file means a formula changed. Timestamps are written in UTC
(`+00:00`), so the file does not depend on the Postgres session time zone.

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

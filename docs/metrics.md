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

## Repository overview

The summary card, the language bar and the contributors section (Phase 4). They
are read from what the last sync stored, so every number is as of the "Data from
…" line on the summary. Served by `GET /api/repositories/{id}/overview` (summary
and languages, no window) and `GET /api/repositories/{id}/contributors?since=&until=`
(contributors, all time and in the window). **No email address is ever returned
by either** (`test_no_email_ever_leaves_the_api`).

Anything GitHub did not give us is `null` and reads as "unavailable, and why",
never as a zero: GitHub saying "no stars" and GitHub not saying are different
facts.

### Summary fields

All twelve come from one request, `GET /repos/{owner}/{name}`, the same one the
sync already makes for the default branch; no extra request is spent.

| Field | GitHub field | Rule |
|---|---|---|
| `description` | `description` | empty is stored as null |
| `homepage` | `homepage` | GitHub sends `""` for "none"; stored as null |
| `stars` | `stargazers_count` | |
| `forks` | `forks_count` | |
| `watchers` | `subscribers_count` | **not** `watchers_count`, which is a legacy alias for stars |
| `open_issues_and_prs` | `open_issues_count` | named for what it counts: GitHub includes open pull requests |
| `license_spdx` | `license.spdx_id` | `NOASSERTION` (a license file exists, GitHub could not tell which) is stored as null, so is no license at all |
| `topics` | `topics` | a list; empty when none |
| `archived` | `archived` | null unless GitHub sent a true/false |
| `primary_language` | `language` | GitHub's own pick; the language bar is computed separately (below) and the summary card does not display this field |
| `github_created_at` | `created_at` | |
| `pushed_at` | `pushed_at` | as GitHub reports it |

A count that is not a whole number is stored as null. A 304 on the metadata
request leaves the stored values as they are, which is correct: nothing changed.

- **Watchers are subscribers.** The page's "watchers" is `subscribers_count`, the
  people watching the repository for notifications. GitHub's `watchers_count` is
  the same number as stars, and using it would show every repository with equal
  stars and watchers.
- **"Open issues + PRs" is not the issues metric.** GitHub's `open_issues_count`
  counts open issues **and** open pull requests (`encode/httpx` reports 143 with
  issues switched off entirely: `docs/github-api-findings.md` §10). The `open`
  count in the Issue lead time row above is different: open issues only, by
  human or deleted authors. The two will not agree and are not meant to.
- A missing fact is shown as "—" with the reason as its tooltip. Counts of
  10,000 or more are abbreviated (`12.3k`, `1.2M`); below that the exact number
  is shown.

### Languages

Bytes of code per language, from GitHub's `GET /repos/{owner}/{name}/languages`
(as GitHub's linguist counts them). Each sync that gets a changed answer replaces
the repository's rows whole; a 304 touches nothing. A language with 0 bytes is
not stored.

- **share = bytes ÷ total bytes of all stored languages**, computed by the API
  (rounded to 4 decimal places, so 0.01% resolution) so the bar and the legend
  cannot disagree. Languages are listed largest first, ties by name.
- **The page folds every language under 1% into "Other"**: a language is kept
  when its share is 0.01 or more, judged on the rounded share, so a language at
  exactly 1.0% stays. "Other" is the sum of the folded shares and is always
  listed last, however large it is. Percentages are shown to one decimal place,
  so a legend can add up to 99.9% or 100.1%.
- No languages reads as one of three messages, never an empty bar:
  `none_detected` (GitHub answered `{}`: no programming language found),
  `empty_repository` (the same answer for a repository whose contributor list is
  also empty, because "none detected" would claim it has code) or `not_synced`.

### Contributors, all time

GitHub's own ranking from `GET /repos/{owner}/{name}/contributors?anon=1&per_page=100`,
stored as it came, in GitHub's order (`position`, 1-based). Nothing here is
recomputed from our own data, so it can and will differ from the window table.

- **Ranked by commits only.** `contributions` is GitHub's commit count. Pull
  requests, reviews and issues do not count towards it.
- **One list, anonymous entries interleaved.** `total` counts every entry,
  linked accounts, anonymous entries and bots alike; `anonymous_count` counts the
  anonymous ones.
- **"Anonymous" means GitHub could not match the commit email to an account.**
  It does not mean "ranked low" or "outside the top 500": measured on
  pydantic/pydantic, 359 of 817 entries are anonymous and the first is at
  position 40 (`docs/github-api-findings.md` §11). An anonymous entry has no
  login and is shown by the commit's author name; a name containing `@` is shown
  as "Unknown author", and a missing name is blank. The email is kept only so
  `…[bot]@…` addresses can be recognised, and is never returned.
- **Bots are flagged, not hidden.** An entry has `is_bot` set when the linked
  account is typed `Bot` by GitHub or its login is in `BOT_LOGINS`, or when the
  anonymous email contains `[bot]@` (any case). The entry keeps its place and its
  count: removing it would misreport GitHub's ranking. (The window table does the
  opposite, see below.)
- **All pages or nothing.** The list is replaced only when every page was read.
  If the page cap (`SYNC_MAX_PAGES`, default 50 pages of 100 entries) is reached,
  the previous list is kept and the run records the cap; "half a ranking
  presented as the ranking" is worse than the last whole one. A page that
  answers 304 proves nothing about the others (a new one-commit contributor lands
  on the last page), so the list is treated as unchanged only when **every** page
  answers 304; otherwise it is re-read from page one.
- **"Too large"** (`too_large`): GitHub refuses with a 403 whose message says the
  history or contributor list is too large to list (torvalds/linux). That is an
  answer about the repository, not a failure: the sync records it, the other
  resources still sync, and the stored list is **cleared**, since it can no
  longer be refreshed and would otherwise be silently stale. The page says "Too
  many contributors for GitHub to list."
- **"Empty repository"** (`empty_repository`): GitHub answered `204 No Content`
  with no body (it has no commits), or an empty list. Zero contributors are
  stored.
- `not_synced` means no answer has been recorded yet. A repository whose very
  first contributor read hit the page cap also reads `not_synced`, because
  nothing was stored to record an answer against.

### Contributors, in the window

Counted from the pull requests, reviews and commits the sync already holds, for
each person, over `[since, until)`. The window is built by the same `Window` as
`/metrics`: it defaults to the last 90 days ending now, naive datetimes are read
as UTC, and `since` must be earlier than `until` and no more than two years
before it (422 otherwise). **The start is inclusive and the end is exclusive**,
on each count's own timestamp, so an event at exactly `until` belongs to the next
window (`test_window_counts_each_kind_on_its_own_timestamp`,
`test_since_is_inclusive`).

| Count | Timestamp | What it counts |
|---|---|---|
| `commits` | `commits.authored_at` | non-merge commits on the default branch |
| `prs_opened` | `pull_requests.created_at` | pull requests the person authored, whatever became of them (drafts and PRs closed unmerged included) |
| `prs_merged` | `pull_requests.merged_at` | pull requests the person authored that were merged; credited to the **author**, not to whoever pressed merge |
| `reviews` | `reviews.submitted_at` | reviews the person submitted, any state (approved, changes requested, commented, dismissed), never on their own pull request |

- **Each count uses its own timestamp.** A pull request opened before the window
  and merged inside it adds to `prs_merged` only; one opened and merged inside
  it adds to both. `commits` use `authored_at`, not the later commit date.
- **Merge commits are not counted** (a commit with more than one parent), as in
  commit frequency. Unlike commit frequency, the window is **not** trimmed to
  whole ISO weeks, so these commit counts will not match that chart.
- **`reviews` counts reviews, not pull requests**: three reviews by one person
  on one pull request are 3. A review on your own pull request is never counted.
  A review with no submitted time is not counted. A review on a pull request
  whose author is unknown is counted, because it cannot be shown to be a
  self-review.
- **One person, one row.** Activity is keyed on the GitHub account, so someone who
  commits under two emails (`test_a_linked_person_with_two_emails_is_one_row`) or
  who both commits and reviews is a single row with all four counts.
- **Unlinked commits** (GitHub matched no account) are grouped by their
  **lower-cased** email: `Dev@Example.com` and `dev@example.com` are one row
  (`test_unlinked_commits_group_by_email_and_never_show_it`). The row is shown by
  the commit author's name (if one email was used with several names, one of them
  is shown), flagged `email_only`, with no avatar. A name containing `@` is shown
  as "Unknown author". The same person under two different unlinked emails is two
  rows, and an unlinked email is never merged into a linked account: identity
  merging is out of scope.
- **Left out of every row, and not counted anywhere:** commits with no account
  **and** no (or an empty) email, and pull requests and reviews whose author or
  reviewer account was **deleted** (nobody to show). They appear in neither
  `people` nor `bot_activity`.
- **Bots are summed, not listed.** The rule is the one used everywhere (see "Who
  counts"): `is_bot`, `BOT_LOGINS`, and a `…[bot]@…` commit email, which makes a
  commit a bot's even when GitHub linked it to a human account. Their commits,
  pull requests opened and merged, and reviews are added up in `bot_activity`
  (`test_bots_are_summed_not_listed`). A human's review of a bot's pull request
  still counts for the human.
- **Order:** by the sum of the four counts, highest first, ties by login without
  regard to case. The API returns everyone; the page decides how many to show.
- Everything is as of the last sync. The window numbers come from our copy and
  the all-time number from GitHub, so the same person's all-time commits and
  window commits are not expected to reconcile.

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

Windows whose UTC normalization or default 90-day start exceeds Python’s
representable dates return HTTP 422. Valid windows in the final calendar week
remain supported without advancing the bucket iterator beyond year 9999.

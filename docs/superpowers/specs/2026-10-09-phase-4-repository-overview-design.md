# Phase 4 — Repository overview: summary, languages, contributors

Status: approved 2026-10-09. Step zero ran the same day; its findings (`docs/github-api-findings.md` §11) are folded in below.

## Why this phase, and why now

The SRS (`SP-29 GitHub Analyzer - SRS`, section 3) makes six requirements
mandatory for the Phase 1 prototype that nothing built so far satisfies:

| SRS | Requirement | Today |
|---|---|---|
| 3.2.1 / 3.4.1 | Retrieve and display a summary of the repository | Only owner, name, default branch and visibility are stored |
| 3.2.5 / 3.4.4 | Retrieve and display contributor information | Nothing |
| 3.2.6 / 3.4.5 | Retrieve and display language information | Nothing |

They outrank the polish items parked at the end of Phase 3 (chart axes, query
tuning, PR-size globs), because the course grades against the SRS. Those stay
parked; see "Out of scope".

Success means: pick a repository and see a summary card, a language bar, and a
contributors section with both an all-time and an in-window view; anything GitHub
did not give us reads as *unavailable, and why*, never as a blank or a crash
(3.2.7 / 3.4.7); and every count can be traced to a test.

## Step zero: measure before building

Phases 2 and 3 each found GitHub behaving differently from its documentation
(`docs/github-api-findings.md`). Before any code, probe the real API by hand and
append the results to that file:

1. `/repos/{o}/{r}/contributors?anon=1&per_page=100` on pydantic/pydantic and on
   astral-sh/ruff: page count, where the 500 linked-account cutoff shows up,
   what an anonymous entry looks like (`type: "Anonymous"`, `name`, `email`, no
   `login`/`node_id`), whether an ETag comes back and a conditional request
   returns 304.
2. The same endpoint on an **empty** repository: confirm `204 No Content` with an
   empty body.
3. A repository GitHub refuses as too large (torvalds/linux is the documented
   example): status code, body `message`, and whether the response carries the
   secondary-rate-limit headers `classify()` keys on.
4. `/repos/{o}/{r}/languages`: ETag and 304 behaviour, and the empty-repo body
   (`{}` expected).

Any finding that contradicts this spec changes the spec before the plan is
written against it. **Done 2026-10-09** -- see findings §11. Three corrections
came out of it and are already applied below: anonymous contributors interleave
with linked ones (no "top 500" claim), a 304 on page one does not mean the list
is unchanged, and the too-large 403 is not retried but *would* fail the whole run.

## Data

### `repositories` — new columns

All nullable, so "GitHub did not say" is representable and distinct from zero.

| Column | Source field on `GET /repos/{o}/{r}` |
|---|---|
| `description` | `description` |
| `homepage` | `homepage` (empty string stored as null) |
| `stars` | `stargazers_count` |
| `forks` | `forks_count` |
| `watchers` | `subscribers_count` — **not** `watchers_count`, which is a legacy alias for stars |
| `open_issues_and_prs` | `open_issues_count` — named for what it counts; GitHub includes open PRs |
| `license_spdx` | `license.spdx_id` (`NOASSERTION` stored as null) |
| `topics` | `topics` (text array, empty array when none) |
| `archived` | `archived` |
| `primary_language` | `language` |
| `github_created_at` | `created_at` |
| `pushed_at` | `pushed_at` |

No new request: `parse_facts` already reads this payload during the metadata step
and on add. `RepositoryFacts` grows the fields and `upsert_repository` writes
them. A 304 on the metadata step leaves them as they are, which is correct.

### `repository_languages`

`(repository_id FK cascade, language, bytes)`, primary key
`(repository_id, language)`.

### `repository_contributors`

`(repository_id FK cascade, position, actor_id FK nullable, anonymous_name,
anonymous_email, contributions)`, primary key `(repository_id, position)`.

- `position` is GitHub's rank (1-based, in response order). Kept because GitHub's
  ordering is the thing being reported.
- Linked entries upsert a `github_actors` row (node ID, login, avatar, type → `is_bot`)
  through the existing actor upsert, and reference it. Anonymous entries have no
  actor and carry name and email instead.
- Bot status is not stored here; it is read through the actor at query time so
  the one `is_human` rule (plus `BOT_LOGINS`) applies, as in every metric.

### Sync

A new step after the metadata step, `sync_repository_snapshot`, in
`app/services/snapshot.py`:

- `GET /languages` and paginated `GET /contributors?anon=1&per_page=100`, through
  the same `RestFetcher` (ETag cache, budget, retries), with the existing
  `max_pages` cap.
- **Snapshots, not watermarks.** Neither endpoint has an "updated since", so each
  is replaced whole: delete the repository's rows, insert the new ones, inside the
  sync's transaction.
- **Languages** is one request: 304 means no change and touches nothing.
- **Contributors** read every page conditionally. Only **all pages 304** means no
  change. If any page returns 200, the 304 pages' bodies are not available (the
  cache holds ETags, not payloads), so the list is re-read from page one with
  `RestFetcher.get(..., conditional=False)` -- a new flag that sends no
  `If-None-Match` but still records the returned ETag -- and replaced whole. A
  changed list therefore costs up to twice its page count; an unchanged one costs
  nothing against the primary limit.
- Contributors are only replaced if **every** page was read; a page cap or error
  midway leaves the previous snapshot in place and records the resource as
  truncated in `SyncStats`, because half a ranking presented as the ranking is
  worse than yesterday's whole one.
- Results land in `stats.resources["languages"]` / `["contributors"]` with
  `requests`, `not_modified`, `count`, and `unavailable` when it applies.

### Fixture

`scripts/record_fixture.py` gains an `--extend` mode that adds the recorded
`/languages` and `/contributors` responses for pydantic/pydantic to the existing
bundle **without re-recording** pull requests, issues or commits, so the Phase 3
golden numbers do not move. The bundle gets a `recorded_at` entry per resource so
the later date of these two is visible rather than implied. `fixture_replay`
serves them like any other path, so `seed_demo.py` and the golden test pick them
up with no extra wiring.

## Error handling

| Situation | Behaviour |
|---|---|
| Empty repository: `/contributors` returns 204 with no body | `RestFetcher.get` returns `payload=None` for 204 instead of calling `.json()` (today it would raise). Snapshot stores zero contributors; API reports `unavailable: "empty_repository"`. |
| Repository too large for `/contributors` (403 `"…too large to list contributors…"`, no `Retry-After`) | `classify()` already declines to retry it (findings §11) but the generic `GithubError` would fail the whole run. `RestFetcher.get` raises a new `ResourceTooLargeError` for a 403 whose message contains "too large", checked before the generic error. The sync records `unavailable: "too_large"` for contributors and **carries on**: languages, PRs, issues and commits still sync. The previous snapshot is cleared, since it can no longer be refreshed and would otherwise be silently stale. |
| Never synced | Summary fields null, lists empty, API says `unavailable: "not_synced"`. |
| Any other failure in the snapshot step | Fails the step like any other resource (existing behaviour: run row records the error), previous snapshot kept. |
| One dashboard section's request fails | That section shows its own error box; the others render (`useOverview` and `useContributors` are independent queries). |

`unavailable` is persisted per repository and resource so the API can report it
after the sync that discovered it: a nullable `unavailable_reason` column on a new
`repository_snapshot_status (repository_id, resource, unavailable_reason,
fetched_at)` table, primary key `(repository_id, resource)`.

## API

Both endpoints sit behind the existing `authorized_repository` dependency, so
access rules are identical to `/metrics`.

**`GET /api/repositories/{id}/overview`**

```json
{
  "summary": { "owner": "...", "name": "...", "description": "...", "homepage": null,
               "stars": 0, "forks": 0, "watchers": 0, "open_issues_and_prs": 0,
               "license_spdx": "MIT", "topics": [], "archived": false,
               "primary_language": "Python", "github_created_at": "...",
               "pushed_at": "...", "last_synced_at": "..." },
  "languages": { "items": [{ "language": "Python", "bytes": 123, "share": 0.91 }],
                 "total_bytes": 135, "unavailable": null }
}
```

`share` is computed server-side so the bar and the legend cannot disagree;
items sorted by bytes descending.

**`GET /api/repositories/{id}/contributors?since=&until=`**

```json
{
  "since": "...", "until": "...",
  "all_time": { "items": [{ "position": 1, "login": "...", "name": null, "avatar_url": "...",
                            "anonymous": false, "is_bot": false, "contributions": 812 }],
                "total": 817, "anonymous_count": 359, "unavailable": null },
  "window": { "people": [{ "login": "...", "avatar_url": "...", "email_only": false,
                           "commits": 4, "prs_opened": 2, "prs_merged": 2, "reviews": 7 }],
              "bot_activity": { "commits": 9, "prs_opened": 3, "prs_merged": 3, "reviews": 0 } }
}
```

Window rules, each on the event that the count is about, `[since, until)`:

| Count | Table and timestamp | Rule |
|---|---|---|
| commits | `commits.authored_at` | merges excluded; unlinked commits grouped by lower-cased email and shown as name-only (`email_only: true`), as in commit frequency |
| prs_opened | `pull_requests.created_at` | by author |
| prs_merged | `pull_requests.merged_at` | by author |
| reviews | `reviews.submitted_at` | any state; a review on one's own PR excluded (the turnaround rule) |

- The window is built by `Window.build`, so the default (90 days), the two-year
  cap and the 422 message are the ones `/metrics` already has.
- Bots (the shared `is_human` rule + `BOT_LOGINS`, bot-email pattern for unlinked
  commits) are excluded from `people` and summed in `bot_activity`, the way
  Phase 3 counts bot-authored PRs rather than dropping them silently.
- `people` is sorted by `commits + prs_opened + prs_merged + reviews` descending,
  login ascending as tie-break, and returned whole; the web decides how many to
  show.
- `all_time.items` keeps GitHub's order and includes bots flagged `is_bot`; the
  web shows them dimmed rather than hiding GitHub's own ranking.
- Anonymous entries return `login: null` and the commit `name`. **The stored email
  is never returned by the API**: it is kept only so the bot-email pattern can
  flag `…[bot]@users.noreply.github.com` entries as bots.

Queries live in `app/metrics/contributors.py` as a pure function of
(session, repository id, window, bot logins), following ADR 0011; routers stay
thin.

## Web

The repository page becomes four sections, top to bottom.

1. **RepoSummary** — name linking to GitHub, description, facts row (stars ·
   forks · watchers · open issues + PRs · license · created · last push), topic
   chips, Archived badge, and the "Data from …" freshness line (moved here from
   MetricsView). A missing fact renders "—" with a title explaining why.
2. **LanguageBar** — one stacked bar plus a legend with percentages; languages
   under 1% grouped into "Other". Plain CSS widths, no Recharts.
3. **Window selector + MetricsView** — unchanged cards; the selector moves above
   them because it now drives contributors too. MetricsView loses its header and
   window state.
4. **ContributorsPanel** — tabs, *In this window* (default) and *All time*.
   - In this window: sortable table (person, commits, PRs opened, merged,
     reviews), top 25 with "Show all", then a bot line ("Bots: 9 commits, 3 PRs —
     excluded"). Empty window → "No human activity in this window".
   - All time: GitHub's ranking with a contributions bar per row, top 25 with
     "Show all"; the note that GitHub ranks by commits only; anonymous rows show
     the commit name with an "unmatched email" tag (never the email itself), and a
     footer "N contributors whose commit email GitHub couldn't match to an
     account"; "Too many contributors for GitHub to list" for `too_large`.

`RepositoryView` owns `days` and renders the four. New hooks `useOverview` and
`useContributors(id, days)` mirror `useMetrics`.

## Testing

Same two layers as Phase 3, plus the probe.

1. **Hand-built cases** inserted through the models, expected values worked out
   in the test: anonymous contributor stored without an actor; bot contributor
   flagged via actor and via `BOT_LOGINS`; self-review not counted; merge commit
   not counted; email-only author grouped case-insensitively; window edges
   inclusive/exclusive on each of the four timestamps; language shares summing
   to 1 and the `NOASSERTION` / empty-homepage normalisation. Each gets the
   break-it-and-watch-it-fail check from `docs/test-plan.md`.
2. **Sync behaviour** with respx: 204 empty body; 403 too-large raises
   `ResourceTooLargeError` and does not fail the run; a truncated contributor read
   keeps the old snapshot; all pages 304 changes nothing; **page one 304 but last
   page 200 re-reads unconditionally and picks up the new contributor** (the
   finding-§11 case); the 403 that *is* a secondary rate limit is still retried
   (the regression the new error type could cause).
3. **Golden file** extended: the pydantic overview and all-time contributor list
   (from the fixture) and the window contributor table for the existing golden
   window, regenerated only by `scripts/update_golden.py`. Spot-check at least
   five rows against github.com by hand and record them in the test plan.
4. **Endpoints**: 401 / 404 / 422, `not_synced`, `too_large`.
5. **Web**: summary dashes for missing facts, "Other" grouping, tab switch,
   "Show all", bot line, each `unavailable` message, and one section failing
   while the others render.

## Out of scope (stated, not forgotten)

- **Contributor statistics over time** (`/stats/contributors`): returns 202 while
  GitHub computes it, which needs a retry-later flow. The window table answers
  "who did what lately" from data already held.
- **Merging identities** (one person under two emails, or an anonymous email that
  belongs to a linked account).
- **SRS Phase 2 items**: health score, recommendations, README/license analysis,
  CI analysis, history.
- **Parked from Phase 3**: chart axis/date polish, `NOT IN` → `NOT EXISTS`, the
  repeated `_bot_authored` query, `merged_at`/`closed_at` indexes, turnaround
  loading every review, PR-size ignored globs.

## Deliverables

- Migration: repository columns, `repository_languages`,
  `repository_contributors`, `repository_snapshot_status`.
- `app/services/snapshot.py`, `parse_facts` extension, `RestFetcher` 204 handling
  and `ResourceTooLargeError`.
- `app/metrics/contributors.py`, routers for `/overview` and `/contributors`.
- Recorder `--extend`, fixture update, golden extension.
- Web: `RepositoryView`, `RepoSummary`, `LanguageBar`, `ContributorsPanel`, two hooks.
- Docs: probe results in `docs/github-api-findings.md`; a "Repository overview"
  section in `docs/metrics.md` stating every counting rule above; test-plan rows;
  README note on what the overview shows. ADR only if the probe forces a decision
  worth recording.

# Phase 4 — remaining work

Phase 4 adds three things the SRS requires and the app did not have yet:
a **repository summary** (SRS 3.2.1 / 3.4.1), **languages** (3.2.6 / 3.4.5) and
**contributors** (3.2.5 / 3.4.4).

Most of it is built and tested on the `feature/phase-4-repository-overview` branch (pull request into `main`). What is left is below,
split into work items that can be done in parallel. Each one says what to build,
what "done" means, and how to check it yourself before opening a pull request.

Due: **TBD** (set by Ramon). Questions go in the team chat or as a comment on
your pull request.

---

## What is already done (don't redo)

| Area | Where | What it does |
|---|---|---|
| Database | `api/alembic/versions/20261009_0004_repository_overview.py`, `api/app/models/snapshot.py` | Summary columns on `repositories`; tables `repository_languages`, `repository_contributors`, `repository_snapshot_status` |
| Sync | `api/app/services/snapshot.py`, `api/app/services/sync.py` | Every sync now also reads `/languages` and `/contributors` from GitHub |
| Queries | `api/app/metrics/contributors.py` | GitHub's all-time ranking, plus each person's activity inside the selected window |
| API | `api/app/routers/overview.py` | `GET /api/repositories/{id}/overview` and `GET /api/repositories/{id}/contributors?since=` |
| Web data | `web/src/lib/api.ts`, `web/src/hooks/useOverview.ts`, `web/src/hooks/useContributors.ts`, `web/src/lib/overview.ts` | Types, fetchers and hooks for both endpoints |
| Web page | `web/src/components/RepositoryView.tsx`, `RepoSummary.tsx`, `LanguageBar.tsx` | The repository page now shows the summary card and the language bar above the metrics |
| Tests | `api/tests/test_snapshot_sync.py`, `test_contributors.py`, `test_overview_endpoint.py`, `web/src/components/RepositoryView.test.tsx` | All passing; `make check` is green |

The full design is in `docs/superpowers/specs/2026-10-09-phase-4-repository-overview-design.md`.
Read its **API** and **Web** sections before starting a web item.

---

## One-time setup

You need Python via `uv`, Node 22+, pnpm 11 and PostgreSQL 16 — see the README,
"What you need".

```bash
git clone https://github.com/RepoMetry/github-analyzer.git && cd github-analyzer
git checkout feature/phase-4-repository-overview
make setup        # creates .env and installs everything
# edit .env: DATABASE_URL and TOKEN_ENCRYPTION_KEY (README, "Before the first run")
make db-create && make migrate
make check        # should pass before you change anything
```

**You do not need a GitHub OAuth App for this work.** Load the recorded demo
data instead (it now includes languages and contributors):

```bash
cd api && uv run python scripts/seed_demo.py     # prints a session token
cd .. && make dev                                # API :8000, web :5173
```

Open http://localhost:5173, paste the token into the browser console as the
README shows ("Looking at it without GitHub"), and open the pydantic repository.

---

## How we work

1. Branch from `feature/phase-4-repository-overview`, named the way the README's Development Workflow says: `git checkout feature/phase-4-repository-overview && git pull && git checkout -b feature/contributors-panel`
   (or `docs/overview-metrics`, `test/phase-4-verification`, `docs/readme`, `fix/<short-description>`).
2. Write the tests first, watch them fail, then make them pass.
3. Before pushing: `make check` must pass (lint, types, all tests).
4. Open a pull request **into `feature/phase-4-repository-overview`** (not `main` — the code it builds on is not on `main` yet). CI must be green and one
   teammate must approve. Add a reviewer to the PR yourself: on our free plan GitHub
   does not request code owners automatically or block merging, so this is on us.
5. Commit messages: `feat(web): …`, `fix(api): …`, `test: …`, `docs: …`.
6. Never commit `.env` (a pre-commit hook refuses it anyway).

When every item is merged, the Phase 4 pull request into `main` is reviewed and merged.

---

## Work items

### Item A — Contributors panel (web)

**Suggested owner:** _______ · **Size:** largest item, ~1–2 days

**Goal:** show who works on the repository, in two tabs, below the metric cards
on the repository page.

**Already there for you:** `useContributors(repositoryId, days)` returns
`ContributorsReport` (see `web/src/lib/api.ts`); `UNAVAILABLE_TEXT` and
`Avatar` exist; the test helper `mockApi` already serves a `CONTRIBUTORS`
fixture with 30 window people (alice, bob, dev1–dev28) and 3 all-time entries
(`web/src/test/render.tsx`).

**Build:** `web/src/components/ContributorsPanel.tsx`, props
`{ repositoryId: number; days: number }`, rendered in `RepositoryView.tsx` right
after `<MetricsView … />`, passing the same `days`.

Requirements:

1. A section with accessible name **"Contributors"** (`<section aria-label="Contributors">`)
   and a heading "Contributors".
2. Two tabs (`role="tablist"`, each `role="tab"` with `aria-selected`):
   **"In this window"** (selected by default) and **"All time"**.
3. **In this window** tab — a table:
   - Columns: Person, Commits, PRs opened, Merged, Reviews.
   - Person cell: avatar, display name, and the tag "no GitHub account" when `email_only` is true.
   - Default order: total activity (commits + PRs opened + merged + reviews), highest first; ties by name.
   - Each numeric column header is a button that re-sorts by that column.
   - Shows the top **25** rows, then a button **"Show all N"** (N = number of people).
   - Below the table, when any bot activity exists, one line:
     **"Bots: 9 commits, 3 PRs opened, 3 merged — excluded"** (numbers from `bot_activity`).
   - No people at all → the text **"No human activity in this window."**
4. **All time** tab — GitHub's own ranking:
   - Note above the list: **"GitHub's ranking, all history. GitHub ranks by commits only."**
   - Each row: rank, avatar, login (or `name` for anonymous rows), the tag
     **"unmatched email"** for anonymous rows, a bar whose width is proportional to the top
     contributor's count, and the count. Bot rows are shown dimmed, not hidden.
   - Top 25, then "Show all N".
   - Footer when `anonymous_count > 0`: **"1 contributor whose commit email GitHub couldn't match to an account."**
     (plural "contributors" when more than one).
   - When `all_time.unavailable` is set and there are no items, show `UNAVAILABLE_TEXT[unavailable]`
     instead of the list (e.g. "Too many contributors for GitHub to list.").
5. Loading text while pending; an error box (`role="alert"`) on failure — and a failure here
   must not hide the summary or the metrics.
6. Changing the 30/90/180-day buttons re-fetches contributors.
7. React keys: **don't key rows on the name alone** — several people can be shown as
   "Unknown author". Use the opaque `id` for the window table and `position` for all time.

**Acceptance tests** (write them in `web/src/components/ContributorsPanel.test.tsx`;
open the page with `window.history.replaceState({}, '', '/?repo=1')` and `renderWithClient(<App />)`,
like `RepositoryView.test.tsx` does):

- opens on "In this window" with 26 rows (header + 25), alice first, and the bot line text above;
- "Show all 30" shows 31 rows;
- clicking "Reviews" puts alice (8) first and bob (2) second;
- "All time" shows samuelcolvin, "Ann Example" with "unmatched email", the footer, and the "ranks by commits only" note;
- `all_time.unavailable = "too_large"` with no items shows "Too many contributors for GitHub to list.";
- an empty window shows "No human activity in this window.";
- clicking "30 days" makes at least two `/contributors` requests.

**Done when:** those tests pass, `make check` passes, and in the browser (demo data)
both tabs look right on desktop and on a narrow (~375 px) window without sideways scrolling.

---

### Item B — Metric definitions for the overview (docs)

**Suggested owner:** James (matches Development Document 1.6) · **Size:** ~half a day

**Goal:** `docs/metrics.md` describes every rule behind the new numbers, the way it
already does for the seven metrics.

Add a section **"## Repository overview"** covering:

1. **Summary fields** — where each comes from on GitHub's `GET /repos/{owner}/{name}`. Copy the
   table from the design doc's "Data" section. Call out that *watchers* is `subscribers_count`
   (GitHub's `watchers_count` is really stars) and that the issue count is **"open issues + PRs"**.
2. **Languages** — bytes per language from GitHub; share = bytes ÷ total; the page folds
   anything under 1% into "Other".
3. **Contributors, all time** — GitHub's `/contributors?anon=1`; ranked by commits only;
   "anonymous" means a commit email GitHub couldn't match to an account; bots are flagged,
   not hidden; what "too large" and "empty repository" mean.
4. **Contributors, in the window** — the four counts and the timestamp each uses
   (commits: `authored_at`, merges excluded; PRs opened: `created_at`; PRs merged: `merged_at`;
   reviews: `submitted_at`, never on your own PR); one person = one account even with several
   emails; unlinked commits are grouped by email; bots are summed separately; deleted accounts
   are not listed; **email addresses are never shown**.

Check every statement against the code (`api/app/metrics/contributors.py`,
`api/app/routers/overview.py`) — if the code and your sentence disagree, ask before changing either.

**Done when:** a teammate can answer "why does this number say 4?" from the doc alone, and
`make check` still passes.

---

### Item C — Verification and the test plan (testing)

**Suggested owner:** Mikkel (matches Development Document 3.3) · **Size:** ~half a day.
Start after Item A is merged.

**Goal:** prove Phase 4 works end to end and record how it was proven.

1. In `docs/test-plan.md`, under **"## Phase 4"**, add one row per behaviour the new tests pin,
   each naming its test. At minimum:
   self-review not counted · merge commit not counted · window end is exclusive ·
   email grouping ignores case · one person with two emails is one row · bots summed, not listed ·
   empty repository (204) · too-large repository (403) doesn't fail the sync ·
   new contributor on the last page is found · unchanged list costs nothing ·
   capped read keeps the old list and keeps reporting the cap · failed read leaves no ETags ·
   the migration clears old ETags · the access check keeps what it reads · no email in API responses.
   (Find the tests with `grep -n "^async def test\|^def test" api/tests/test_snapshot_sync.py api/tests/test_contributors.py api/tests/test_overview_endpoint.py`.)
2. Pick two of them and do a **break-it check**: remove the line of code the test protects,
   confirm the test fails, put it back. Record which ones in the test plan.
3. Run `make check` and record the API and web test counts.
4. **Browser check** with the demo data: summary facts and topics, the language bar
   (Python and Rust), the seven metric cards unchanged, both contributor tabs, "Show all",
   and that switching 30/90/180 days updates metrics and contributors but not the summary.
   Note anything wrong as an issue rather than fixing it inside this item.

**Done when:** the Phase 4 section is complete and the counts and browser check are written down.

---

### Item D — README and wording (docs)

**Suggested owner:** Jesus (matches Development Document wording/formatting) · **Size:** ~2 hours

1. In `README.md`, where it describes what the app shows, add one paragraph: the repository
   page now has a summary, a language bar and contributors (in the window and all time), and the
   demo data includes them.
2. In the design doc (`docs/superpowers/specs/2026-10-09-phase-4-repository-overview-design.md`),
   change the status line to say it is implemented.
3. Read the README top to bottom as a new teammate would and fix anything unclear or out of date
   (for example, the README's environment-variable table still lists `SESSION_SECRET`, which the
   app no longer uses, and is missing `BOT_LOGINS`, `FRONTEND_URL` and `GITHUB_CALLBACK_URL`).

**Done when:** a teammate who has never run the app can follow the README to a working page.

---

### Item E — Small fixes (anyone, optional)

Each is a small, self-contained pull request with a test. Good for a first contribution.

| # | Fix | Where |
|---|---|---|
| E1 | `formatCount(999_950)` shows "1000k"; it should show "1M" | `web/src/lib/overview.ts` |
| E2 | A malformed date shows "Invalid Date"; show "—" with a reason instead | `web/src/components/RepoSummary.tsx` |
| E3 | An unknown repository shows two identical "not found" alerts; show one | `RepositoryView.tsx`, `MetricsView.tsx` |
| E4 | Language share divides by zero if every language has 0 bytes; guard it | `api/app/routers/overview.py` |
| E5 | The fixture recorder doesn't check HTTP errors; call `raise_for_status()` | `api/scripts/record_fixture.py` |
| E6 | Chart warnings ("width(0) and height(0)") clutter test output; stub the chart container in test setup | `web/src/test/setup.ts` |

Dashboard queries refresh saved database data every 30 seconds while visible, and on focus/reconnect. There is no Sync now or Refresh data button: repositories sync on their own (after adding, at startup, hourly, and when a repository page opens). Sync settlement and repository addition invalidate all dashboard query families. Requests abort when their query is abandoned.
Repository listing includes additive `latest_sync` run data, so partial, failed, and running sync status survives navigation and reload. A successful complete run supersedes earlier warnings. Reads use persisted runs without GitHub calls.
Contributor rows expose an opaque keyed identity `id` for React keys and hub deduplication. Same display names remain distinct; account identities span email changes. Anonymous identities use normalized emails internally and a domain-separated HMAC externally, keyed by the existing encryption secret. Rotating that secret changes opaque IDs but not counts. Never key rows by display name or publish plain email hashes.
Commit heatmaps display UTC weekday/hour buckets, including accessible summaries and tooltips. Aggregated buckets do not contain dates needed for accurate historical local-time conversion across daylight saving transitions.

Repository detail loads persisted sync history independently and shows partial/failed outcomes after reload as well as after manual sync. Sync settlement refreshes that history alongside metric data.

Protected dashboard query hooks suppress cached payloads after authentication/visibility denial (401/403/404), including prior-window placeholders. Transient server failures may retain saved data alongside an error. Sync-history denial also suppresses mutation-state fallback on detail.

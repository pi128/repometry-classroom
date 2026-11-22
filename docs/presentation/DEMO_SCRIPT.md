# Live demo script: RepoMetry prototype

Measured on 2026-11-05 against live GitHub data, on branch
`fix/sync-scope-and-glass-ui` (cut from `feature/phase-4-repository-overview` at `a34b866`).

**Demo repository:** <https://github.com/pydantic/pydantic-settings>
(enter it in the app as `pydantic/pydantic-settings`)

**Repository for the "add" step:** `pallets/werkzeug`. You only add it. Do **not** sync it
live (see Rough edges). `astral-sh/ruff` and `pallets/flask` are already in this database
from rehearsals, so adding them again changes nothing on screen. Pick a repository that
isn't in the list and hasn't been renamed (see Rough edges, item 13).

**Fallback video:** `docs/presentation/demo_fallback.mp4` (and `.webm`), kept out of git
(ask Ramon for the files), 40 s, 1440 × 900,
real OAuth sign-in, adds `pallets/flask`, re-syncs `pydantic/pydantic-settings` (7.4 s on camera),
opens the dashboard, hovers the PR cycle time chart, switches to 180 days.

---

## Read this first: the demo needs this branch

Live sync is **broken on `feature/phase-4-repository-overview`**. Every sync with a real
sign-in fails with *"The 'id' field requires one of the following scopes: ['read:org']"*.
Three more sync bugs showed up once it ran against live GitHub (an empty 200 body, a read
timeout, and a deadlock between two syncs). All four fixes, plus the new glass UI, are on
`fix/sync-scope-and-glass-ui` (PR into `feature/phase-4-repository-overview`).
If the demo laptop runs any other checkout, step 6 below fails on stage. Before Thursday,
either merge the PR or run the demo from that branch.

---

## The day before

1. `cd github-analyzer && git status`: confirm you're on the branch with the fixes.
2. Postgres running: `pg_isready` says `accepting connections`.
3. `make migrate`, then `make dev`. Wait for `Application startup complete` and Vite's `Local: http://localhost:5173`.
4. Open <http://localhost:5173>. The footer pill must read **API ok · database ok** with a green dot.
5. Sign in once (see step 2 below) so GitHub has already approved the app, and stay signed in to GitHub in that browser.
6. **Pre-sync the demo repository.** Add `pydantic/pydantic-settings` and click **Sync now**.
   A first sync of this repository took **2 min 0 s**. Wait for the button to read *Sync now* again
   and the row to say *just now*.
7. Click **Sync now** on it once more. That run should take **about 11 s**. If it does, you're ready.
8. Don't add `astral-sh/ruff` yet. That's the live "add" step.

## Right before you present (5 minutes)

- Close every other tab that has the app open, and don't touch any code. `make dev` runs with `--reload`.
  Saving any file during a sync makes the API wait for that sync and refuse new requests.
  We hit this while preparing: the API was unreachable for about 7 minutes.
- Click **Sync now** on `pydantic/pydantic-settings` once, so "Data from ..." reads minutes, not days.
- Sign out (top right) so you start on the sign-in page.
- Browser zoom 100%, window about 1440 px wide. The dashboard shows three metric cards per row at that width.

---

## Click by click

| # | Do | You should see | Time |
|---|---|---|---|
| 1 | Open <http://localhost:5173> | "Sign in to get started", **Sign in with GitHub**, footer *API ok · database ok* | instant |
| 2 | Click **Sign in with GitHub** | GitHub redirects straight back (the app is already approved). Lands on **Good morning/afternoon/evening, &lt;login&gt;** with your avatar in the top bar | 2-4 s |
| 3 | Click the **Repository, as owner/name** field (right-hand card, "Add a repository"), type `pallets/werkzeug` | The **Add** button turns dark | - |
| 4 | Click **Add** | `pallets/werkzeug` appears in *Your repositories* as **Never synced: no data has been read yet** (amber) | under 1 s |
| 5 | Say: "a first sync reads the whole pull request history, so we synced our demo repository earlier" | - | - |
| 6 | On the `pydantic/pydantic-settings` row, click **Sync now** | Button reads **Syncing…**, then back to *Sync now*. Row reads *just now* | 7-11 s |
| 7 | Click **View metrics** on that row | Summary card (stars, forks, watchers, open issues + PRs, MIT license, created, last push, topics, "Data from ...") with the Languages bar on the right. Below it, **Delivery metrics** and seven cards, on **90 days** | 1-2 s |
| 8 | Scroll down slowly | Seven cards: PR cycle time, Time to first review, Review turnaround, PR size, Commit frequency, Issue lead time, Review participation | - |
| 9 | Hover the line in **PR cycle time** | Tooltip "Week of YYYY-MM-DD" with that week's median | - |
| 10 | Click **180 days** | Cards update in place (a small "Updating…" appears). Sample sizes grow, e.g. PR cycle time n = 77 at 90 days becomes n = 109 at 180 days | about 1 s |
| 11 | Click **← All repositories** | Back to the list | instant |

Numbers measured on 2026-11-05 for `pydantic/pydantic-settings` (they'll drift as the repository changes):

| Metric | 30 days | 90 days | 180 days |
|---|---|---|---|
| PR cycle time | n = 42 | 1.8 d median, n = 77 | n = 109 |
| Time to first review | n = 22 | 2.9 d, n = 51 | n = 67 |
| Review turnaround | not enough data | not enough data (n = 1) | not enough data |
| PR size | n = 42 | 77 lines, n = 77 | n = 109 |
| Commit frequency | n = 21 | 1.0 / week, n = 55 | n = 82 |
| Issue lead time | n = 20 | 2.9 d, n = 30 | n = 51 |
| Review participation | n = 42 | 1.0 reviewers, 65% reviewed, n = 77 | n = 109 |

---

## Measured sync times (first sync, live GitHub)

| Repository | First sync | Notes |
|---|---|---|
| sindresorhus/ky | 72 s | |
| pydantic/pydantic-settings | 120 s | the demo repository |
| fastapi/typer | 220 s | |
| pydantic/pydantic-core | 285 s | archived in Jan 2026, so every metric is empty |
| fastapi/full-stack-fastapi-template | about 6 min 40 s | GitHub returned 502s on several pages; retried automatically |
| pallets/click | 6 min 33 s | 1,821 issues; crashed twice before the fixes on this branch |
| Textualize/rich | 9 min 12 s | GitHub timed out one page; retried automatically after the fix |
| **pydantic/pydantic-settings, incremental re-sync** | **7-11 s** | what you click live |

A first sync walks the repository's entire pull request history, 50 PRs per GraphQL page,
and GitHub takes 7-10 s per page. It all happens inside one HTTP request, and the button
shows *Syncing…* with no progress bar the whole time.

---

## Rough edges to avoid on stage

1. **Never run a first sync live.** It takes 1-7 minutes with no progress indicator. Add a repository live, but only sync the pre-synced one.
2. **Never sync two repositories at once.** A sync holds one long database transaction, so a second sync of a repository with overlapping contributors waits for the first to finish. We measured an 11 s re-sync taking 4 min 39 s this way. (Before the fix on this branch, the two deadlocked and one run stayed "running" forever.)
3. **Don't edit code during the demo** (see "Right before you present").
4. **Review turnaround shows "Not enough data (n = 1)"** on this repository. That's correct: in the last 90 days its maintainers requested reviews from Copilot 24 times and from a person once, and bots are excluded. Say so. No candidate repository we synced (pydantic-settings, typer, ky, full-stack-fastapi-template, pydantic-core) fills this card. To show it populated, you need a repository whose maintainers explicitly request reviews from each other.
5. **There's no "click into a metric" view.** Cards don't open anything. The interactions are the chart tooltip (hover) and the 30/90/180-day switch. Don't promise a drill-down.
6. **There's no contributors view on screen.** The API returns contributors (verified against live data), but the panel (Item A in `docs/phase-4-handoff.md`) was never built.
7. **Gaps in the trend lines are intentional.** Weeks with fewer than five items are hidden, not drawn as zero. If asked, that's the rule in `docs/metrics.md`.
8. **The language bar on `pydantic-settings` is one color** (99.9% Python). The summary screenshot uses `fastapi/full-stack-fastapi-template` (TypeScript 72.5%, Python 20.8%, HTML, CSS, ...) for that reason. Open that repository instead if you want to show languages live. It's already synced in this database.
9. **No background refresh.** `.env` has `SYNC_ENABLED=false`, so data is only as fresh as the last manual sync. The summary card says how old it is.
10. **If the network drops,** play `demo_fallback.mp4`. Don't run `api/scripts/seed_demo.py` as a fallback on the demo laptop: it **empties every table**, including your signed-in account and every synced repository.
11. **Sign-in needs a GitHub session in the browser.** If GitHub asks you to log in, that's the expected GitHub page. Log in and it returns to the app. The first sign-in on a new browser also shows GitHub's *Authorize* page. If the Authorize button stays grey, click once on the page; GitHub disables it until the window has focus.
12. **The database also holds a seeded `demo-user`** and a recorded `pydantic/pydantic` slice from `seed_demo.py`. Your account can't see them; ignore them.
13. **Renamed or transferred repositories can't be added.** GitHub answers them with a redirect, and the app shows *"GitHub could not be reached. Please try again."* That message is wrong, and retrying won't help. Seen with `encode/starlette` and `tiangolo/sqlmodel`. Use the repository's current owner/name.

---

## Screenshots in `screenshots/`

Kept out of git (the repo's pre-commit hook caps files at 512 KB); ask Ramon for them.

All 1440 × 900 viewport at deviceScaleFactor 2 (2880 px wide), page content only, no browser UI.

| File | What |
|---|---|
| `01-sign-in.png` | Signed-out landing page |
| `02-repo-list.png` | Repository list after adding and syncing |
| `03-metrics-dashboard-full-page.png` | The whole repository page for `pydantic/pydantic-settings`, 90 days |
| `03b-metrics-dashboard.png` | Just the seven-metric dashboard, full width |
| `04-repo-summary-languages.png` | Summary + languages, `fastapi/full-stack-fastapi-template` |
| `04b-repo-summary-languages-pydantic-settings.png` | Summary + languages for the demo repository |

No contributors screenshot: that view isn't built on this branch.

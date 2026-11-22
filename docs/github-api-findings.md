# GitHub API behavior — measured, 2026-08-29

Findings from a throwaway spike run against the live API with a personal token,
before any of Phase 2 was designed. The spike code was not kept; these numbers are
the deliverable.

Everything below was measured, not read from documentation. Where a measurement
contradicts the project brief, that is called out — the brief was written from the
documented behavior, and three of its assumptions do not survive contact.

Reference repository: `pallets/flask`, plus a comparison across five repositories
for the fixture decision.

## 1. Conditional requests work, and they are free

| Request | Status | Cost | Body |
|---|---|---|---|
| `GET /repos/{o}/{r}/pulls?per_page=100` | 200 | **1** | 1,490,345 bytes |
| same, with `If-None-Match` | 304 | **0** | 0 bytes |
| same again | 304 | **0** | 0 bytes |
| same, unconditional | 200 | **1** | 1,490,345 bytes |

Measured by the delta in `X-RateLimit-Used` across consecutive requests. A 304
costs nothing and returns nothing; 304 responses still carry the full set of
rate-limit headers. **The brief's central caching assumption holds.** ETags also
work correctly on page 2 of a paginated list, which is what makes an incremental
re-sync affordable rather than just a re-fetch of page 1.

### The one wrinkle: the ETag comes back in a different form

A 200 returns a **weak** ETag; the 304 for the same resource returns the **strong**
form of the same hash:

```
200 →  W/"06d05e27e1684b2c...94cc"
304 →    "06d05e27e1684b2c...94cc"
```

Both forms are accepted on a subsequent `If-None-Match` and both produce a 304.
The consequence for our implementation is narrow but real: **never compare a
stored ETag to a returned one to decide whether something changed.** They differ
by a `W/` prefix even when nothing changed. Use the status code.

## 2. `/rate_limit` disagreed with the response headers — trust the headers

```
/rate_limit said       : used=0    remaining=5000
response headers said  : used=62   remaining=4938
```

Two consecutive calls to `/rate_limit` both reported `used=0` while real requests
were visibly decrementing the header counter. We do not know why. `/rate_limit`
does not itself consume budget, which was the other thing worth confirming.

**Design consequence:** the rate limiter reads `X-RateLimit-Remaining` and
`X-RateLimit-Reset` from every response, as the brief specifies. It must not poll
`/rate_limit` as its source of truth. This is worth stating explicitly because
polling a dedicated endpoint is the more obvious design, and here it would have
produced a limiter that believed it had a full budget while the real one drained.

## 3. GraphQL is far cheaper than the brief assumed

The brief states that a GraphQL query's cost is "computed from the number of nodes
it requests." Measured cost against `pallets/flask`, confirmed against the
`remaining` delta rather than the self-reported `cost` field:

| Query shape | page size | nodeCount | **cost** | points per PR |
|---|---|---|---|---|
| PR scalars only | 10 | 10 | 1 | 0.100 |
| PR scalars only | 25 | 25 | 1 | 0.040 |
| PR scalars only | 50 | 50 | 1 | 0.020 |
| **+ reviews + timeline** | 10 | 310 | 1 | 0.100 |
| **+ reviews + timeline** | 25 | 775 | 1 | 0.040 |
| **+ reviews + timeline** | 50 | 1,550 | 1 | 0.020 |
| + reviews + timeline | 100 | 5,100 | 2 | 0.020 |

Cost tracks the page size, not the node count. At page size 50, adding review and
timeline data multiplied `nodeCount` by 31 and changed the cost by **nothing**.

Two consequences, both of which change the Phase 2 plan:

- **Review turnaround is affordable after all.** The concern raised before this
  spike — that pulling `ReviewRequestedEvent` / `ReviewRequestRemovedEvent`
  timeline data per pull request would roughly double the GraphQL budget — is
  wrong. It costs nothing extra at the same page size. The metric stays in scope
  at full fidelity.
- **A full sync is cheap.** A 1,300-PR repository with reviews and timeline events
  is ~26 requests at page size 50, or **~26 of 5,000 points**. The hourly point
  budget is not a real constraint for us. If we ever hit a wall it will be the
  per-minute secondary limit or the per-query node ceiling, neither of which we
  went near, and neither of which we deliberately provoked.

## 4. GraphQL does not support ETags at all

GraphQL responses carry **no** `ETag` header, and sending `If-None-Match` on a
GraphQL request returns 200 with a full body — conditional requests simply do not
apply to it.

This qualifies the brief's claim that ETags are "what makes repeated syncs
affordable." They make the *REST* half affordable. The GraphQL half is affordable
because it is cheap to begin with (§3). The two halves of the sync are cheap for
different reasons, and the report should say so.

REST and GraphQL budgets are confirmed independent: after every GraphQL query
above, `X-RateLimit-Used` on REST was unchanged.

## 5. The pulls list endpoint has no `since` — incremental sync must page and stop

`GET /repos/{o}/{r}/pulls?since=2030-01-01T00:00:00Z` returns exactly the same
results as the same request without `since`. The parameter is silently ignored —
no error, no warning, just full results. `GET /repos/{o}/{r}/issues?since=...` is
honoured.

**Design consequence:** incremental pull-request sync cannot use a `since` cursor.
It must order by `UPDATED_AT` descending and stop paging once it reaches a record
older than the last successful sync. A design that assumed `since` would have
appeared to work perfectly while silently re-fetching everything every time.

## 6. Why GraphQL for pull requests, quantified

The REST list endpoint omits every size field:

| Field | in `/pulls` list | in `/pulls/{n}` |
|---|---|---|
| `additions` | no | yes |
| `deletions` | no | yes |
| `changed_files` | no | yes |
| `merged` | no | yes |

So PR size for one page of 100 pull requests costs **1 + 100 REST requests** —
2% of the hourly budget for one page — or **1 GraphQL point**. This is the
concrete justification for the REST/GraphQL split, and it is worth the sentence in
the report.

## 7. `/stats` endpoints: 202 is real, and the caps are real

| Endpoint | Status | Body | Note |
|---|---|---|---|
| `/stats/commit_activity` | 200 | 2,757 bytes | **52 weeks only** |
| `/stats/contributors` | 200 | 3,094,492 bytes | **capped at 100 contributors** |
| `/stats/code_frequency` | **202** | 2 bytes | still cost 1 request |

The 202-with-empty-body behavior is real and was observed on the first try. A 202
**does** consume a request, so a naive poll loop burns budget while returning
nothing. The two caps are also real, and are the reason commit frequency should be
computed from commit history rather than from `/stats/commit_activity`: a metric
sourced from an endpoint that only covers 52 weeks and can return 202
indefinitely is a metric that disappears during a demo.

## 8. Fixture repository: `pallets/flask` is a bad choice

The spike's last question was which repository to freeze as the fixture. Review
density across 100 recent merged pull requests:

| Repository | merged PRs | % with ≥1 review | reviews in last 100 | bot-authored |
|---|---|---|---|---|
| `pallets/flask` | 1,633 | **6%** | 13 | 17 |
| `astral-sh/ruff` | 16,195 | **89%** | 409 | 2 |
| `encode/httpx` | 1,295 | **76%** | 297 | 8 |
| `fastapi/fastapi` | 3,571 | 16% | 41 | 24 |
| `pydantic/pydantic` | 4,105 | 50% | 111 | 8 |

Flask satisfies "500+ pull requests" and would have failed us anyway: at 6% review
coverage, four of our seven metrics would have had almost no data, and the
dashboard would have looked broken when it was working correctly.

**This recommendation was wrong, and §10 explains why**: `encode/httpx` has
issues disabled, so four of seven metrics would have had no data. Choosing on
review coverage and never checking the other metrics' raw material is the same
mistake as choosing on pull request count and never checking review coverage.

**Corrected: `pydantic/pydantic` is the fixture** — 4,105 merged pull requests,
5,723 real issues, 50% review coverage. **`astral-sh/ruff` remains the Phase 5
large-repo target** (16,195 merged PRs, 89% reviewed, 8,275 issues).

## 9. `totalCount` on a filtered connection counts everything

Added 2026-08-31, found by running recorded data through the pipeline.

`timelineItems(first: 50, itemTypes: [...])` returns a `totalCount` for **every
event on the pull request**, not for the item types requested. Comparing it
against the nodes returned — the obvious way to detect a truncated connection —
marked **190 of 200** real pull requests as incomplete.

Each connection's own `pageInfo.hasNextPage` is authoritative and is what the
ingestion layer uses. `totalCount` is still requested, because it is genuinely
useful as "how much conversation is on this pull request", but nothing decides
truncation from it.

## 10. `open_issues_count` includes pull requests, and issues can be off entirely

Added 2026-08-31, found while recording a fixture.

`encode/httpx` reports `open_issues_count: 143` and `has_issues: false`. It has
**no issues at all**; the 143 are open pull requests, because that field counts
both. Six hundred items pulled from its `/issues` endpoint contained not a single
issue.

Two consequences. `open_issues_count` cannot be used as an issue count anywhere.
And a repository must be checked for `has_issues` before its issue metrics mean
anything — a dashboard showing "0 issues, median lead time n/a" for a repository
with issues *disabled* is correct and looks broken.

This is also why the fixture repository changed from `encode/httpx` to
`pydantic/pydantic`; see ADR 0010.

## 11. `/contributors`: anonymous entries interleave, 304 on page one proves nothing

Measured 2026-10-09 with `?anon=1&per_page=100`, before Phase 4 was planned.

| Repository | Pages | Entries | Anonymous | Linked |
|---|---|---|---|---|
| pydantic/pydantic | 9 | 817 | 359 | 458 |
| astral-sh/ruff | 10 | 989 | 542 | 447 |

- **The list is one ranking, sorted by contributions descending, with anonymous
  entries interleaved** -- pydantic's first anonymous entry is at index 40 of page
  one, between two linked users with the same count. They are not appended after
  the linked accounts. Entry `type` is `User`, `Bot` or `Anonymous`; anonymous
  entries carry only `contributions`, `email`, `name`, `type`.
- **The documented "first 500 emails are linked" cutoff did not show up**: both
  repositories have fewer than 500 linked entries and hundreds of anonymous ones.
  "Anonymous" means GitHub could not match the commit email to an account, not
  "ranked below 500", so the UI must not claim the latter.
- **ETags work and a conditional request returns 304** -- but only per page. A new
  contributor with one commit lands on the *last* page and page one is unchanged,
  so "page one was 304" does not mean "the list is unchanged". A snapshot must
  read every page conditionally, and only all-304 means no change.
- **Empty repository: `204 No Content`, zero-byte body** (observed on an empty
  private repository of ours). `RestFetcher.get` called `.json()` on every 2xx, so
  this would have raised.
- **Too large** (`torvalds/linux`): `403` with `"The history or contributor list is
  too large to list contributors for this repository via the API."`, no
  `Retry-After`, budget remaining. `classify()` therefore calls it a permanent
  `forbidden` and does **not** retry -- but it raises a generic `GithubError`,
  which would fail the entire sync run over one optional resource.
- **`/languages`**: bytes per language, ETag present; an empty repository returns
  `200 {}`.

## What was not tested

- **Secondary rate limits and `Retry-After`.** Triggering these means deliberately
  abusing the API, which we are not going to do against someone else's
  repositories. The backoff path will be tested against recorded responses with
  `respx` instead, and that is recorded in `docs/test-plan.md` as a deliberate gap.
- **Whether an ETag is bound to the authenticating user.** Not testable with one
  token. The cache is keyed per user regardless, because the cost of being wrong
  is one user seeing another's data.
- **Repositories with 10,000+ pull requests**, where `/stats` endpoints are
  reported to fail more persistently.

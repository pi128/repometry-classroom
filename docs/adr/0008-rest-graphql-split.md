# 0008. Reading pull requests over GraphQL and everything else over REST

Date: 2026-08-31
Status: Accepted

## Context

The brief asks for both APIs, used deliberately. The measurements that decide it
were taken before any of the ingestion layer was designed, and are recorded in
[`github-api-findings.md`](../github-api-findings.md).

Two of them matter here. The REST list endpoint for pull requests omits every
size field — `additions`, `deletions`, `changed_files`, `merged` are all absent
and only appear on the single-pull-request endpoint. And GraphQL cost tracks page
size rather than node count: at page size 50, adding reviews and timeline events
multiplied `nodeCount` by 31 and left the cost at 1 point.

## Decision

**Pull requests, reviews, and review-request events: GraphQL.** One page of 100
pull requests with everything attached costs 1–2 points. The REST equivalent is
1 + 100 requests — 2% of the hourly budget for a single page.

**Issues, commits, and repository metadata: REST.** All three support conditional
requests, and `/issues` and `/commits` both honour `since`. There is nothing
GraphQL would buy.

**Not the `/stats` endpoints, for anything.** `/stats/commit_activity` covers 52
weeks only, `/stats/contributors` caps at 100 people, and `/stats/code_frequency`
returned 202 with an empty body on the first request — which still costs a request.
Commit frequency is computed from commit history instead.

## Alternatives Considered

**All REST.** One client, one mental model, conditional requests everywhere. It
fails on arithmetic: pull request size for a mid-sized repository would cost
thousands of requests per sync.

**All GraphQL.** Also one client, and GitHub's own recommendation for new work.
Rejected because GraphQL has **no ETags** — sending `If-None-Match` returns a
full 200 body — so every re-sync would re-transfer everything. The REST half of
our sync is free on repeat; the GraphQL half would not be.

**GraphQL for pull requests and `/stats` for commit frequency.** Cheapest on
paper. Rejected on the 202 and the caps: a metric sourced from an endpoint that
covers 52 weeks and can stay unavailable is a metric that disappears mid-demo.

## Consequences

Two clients, two budgets, two failure vocabularies. `app/github/rest.py` carries
the conditional-request machinery; `app/github/graphql.py` carries none, because
there is nothing to carry.

**The two halves are cheap for different reasons, and the report should say so.**
The REST half is cheap because a 304 costs nothing. The GraphQL half is cheap
because a page of 50 pull requests with all their reviews costs one point. The
brief's claim that conditional requests are "what makes repeated syncs
affordable" is true of one half only.

A full sync of a 1,300-pull-request repository costs roughly 26 GraphQL points
out of 5,000, plus a handful of REST requests. Rate limiting is not the
constraint we expected it to be; the page caps and the watermark are what keep a
sync bounded.

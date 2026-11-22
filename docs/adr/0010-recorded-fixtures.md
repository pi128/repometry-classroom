# 0010. Testing against recorded responses, not written ones

Date: 2026-08-31
Status: Accepted

## Context

Every test in this project up to Phase 2 fed the pipeline payloads written by
hand. Those tests check the code against our *understanding* of GitHub, and they
pass whenever the code and the understanding agree — including when both are
wrong together.

Five times now, they were.

1. The OAuth token exchange returns **HTTP 200 with an `error` field** when it
   fails. Trusting the status code would have stored the string `"None"` as
   somebody's access token.
2. GraphQL reports failures in an `errors` array **inside a 200**, sometimes
   beside usable `data`.
3. `/pulls` **silently ignores `since`**.
4. `totalCount` on a **filtered** `timelineItems` connection counts every event
   on the pull request, not the requested `itemTypes`. Our truncation check
   compared it against the nodes returned and flagged **190 of 200** real pull
   requests as incomplete.
5. `encode/httpx` — chosen as the fixture repository on review density — has
   **issues disabled**. Its `open_issues_count` of 143 is entirely pull requests,
   because that field counts both. Six hundred items from `/issues` contained not
   one issue.

The first three were found by reading the API deliberately, before writing code.
The last two were found within minutes of putting real recorded data through the
pipeline, and neither was findable any other way: a hand-written fixture agrees
with whatever the code assumes.

## Decision

A slice of a real repository is recorded once, committed, and run through the
entire ingestion pipeline as a test.

`scripts/record_fixture.py` fetches it and writes
`api/tests/fixtures/pydantic-pydantic.json.gz`: 200 pull requests with their
reviews and timeline events, 200 items from the issues feed, and 100 commits, as
the API actually returned them. 271 KB gzipped, under the repository's 512 KB
file limit.

**The repository is `pydantic/pydantic`**: 4,105 merged pull requests, 5,723 real
issues, 50% review coverage. Enough of each metric's raw material to be worth
measuring, small enough to reason about when a number moves.

The same bundle serves three purposes, which is why it is built during ingestion
rather than at the end: input for Phase 3's golden-file metric tests, the seed for
Phase 5's demo mode, and a network-free way for a frontend developer to work.

## Alternatives Considered

**Hand-written fixtures only.** What we had. They remain valuable and are not
being removed — they isolate one branch at a time, which a recording cannot. The
argument is that they are not sufficient, not that they are wrong.

**Recording every request live during tests** (VCR-style cassettes). More faithful
still, and it re-records automatically. Rejected as more machinery than a
four-person, twelve-week project should carry, and because an auto-refreshing
recording can change under you between runs.

**A larger slice, or the whole repository.** Would not fit the file limit, and for
golden-file tests a few hundred pull requests is *better* input than several
thousand: when a metric moves, someone has to be able to work out why.

**Choosing the fixture on review density alone.** This is what produced mistake 5.
The lesson is written into the recorder's own docstring: check every metric's raw
material is present, not just the one you thought to look at.

## Consequences

The recording ages. It is a snapshot, deliberately, so the tests are
deterministic — but it will drift from GitHub's current shape, and nothing will
announce that. Re-recording is one command, and is worth doing at the start of
each phase that touches ingestion.

The slice ends mid-history, so a full sync of it reaches the page cap. The test
asserts the run *reports* that truncation, which exercises the cap against real
pagination rather than a synthetic one.

Recording requires a token, so it is a manual step and is never part of CI. CI
runs against the committed bundle and touches no network at all.

The recorder checks every REST response status before decoding JSON, including
all contributor pages in `--extend` mode. A failed request aborts before writing
the bundle, preserving the previous recording rather than storing an error body.

# 0009. Incremental sync by watermark, with a deliberate overlap

Date: 2026-08-31
Status: Accepted

## Context

A sync that re-read a repository's entire history every hour would be affordable
— see ADR 0008 — and still wrong: it would take minutes instead of seconds, and
the run would say nothing about what actually changed.

The obvious mechanism is a `since` parameter. It does not exist for pull
requests. `GET /repos/{o}/{r}/pulls?since=…` returns identical results to the
same request without it: **no error, no warning, just the full list**. Measured;
`github-api-findings.md` section 5. A design built on it would have looked
perfect and re-fetched everything forever.

## Decision

**Per resource, per repository, a watermark in `sync_cursors`.**

Pull requests page from `UPDATED_AT` descending and stop at the first record
older than the watermark. Issues and commits pass `since`, which those endpoints
honour, and additionally send conditional requests.

**The watermark is rewound by five minutes before every read.** A record updated
while the previous run was in flight can be written after we passed its position
in the ordering but before the run finished. A watermark set exactly where we
stopped would step over it, permanently — nothing revisits old ground.

**The watermark advances only when the whole run succeeds.** A failed run that
moved it would skip everything between the last success and the failure.

**Every write is an upsert keyed on GitHub's node ID.** This is what makes the
overlap safe rather than duplicating: re-reading a record rewrites its row.

## Alternatives Considered

**`since` on `/pulls`.** The thing we would have built if we had not measured.

**No overlap; watermark exactly at the newest record seen.** One fewer row
rewritten per sync. Rejected: it trades a guaranteed, silent, permanent gap for a
saving of one upsert.

**Full re-sync every time.** Simple, always correct, and defensible at this scale.
Rejected on run time and on legibility — a run that reports "200 pull requests"
every hour tells you nothing, where one reporting "3 changed" does.

**Delete and rewrite per sync.** Trivially idempotent. Rejected because it
destroys anything derived from the rows and makes every sync a write of the whole
history.

## Consequences

**Every incremental run re-reads at least one record** — the newest is by
definition inside the overlap. That is the price of the guarantee and it is one
row.

Idempotency is a property of the schema, not of the code: unique indexes on
`github_node_id` for every synced entity, and `(repository_id, sha)` for commits.
Re-running a sync three times over the recorded fixture leaves all six tables
byte-identical, which is the test that stands behind this.

If a resource ever needs a cursor that is not a timestamp, `sync_cursors` already
carries an opaque `cursor` column alongside `watermark_at`.

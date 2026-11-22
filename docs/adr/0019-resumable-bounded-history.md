# 0019. Resume bounded history before advancing its watermark

Date: 2026-11-09
Status: Accepted

## Context

A capped walk previously advanced its watermark to the newest row seen. The next
incremental run excluded older history never imported. Keeping that watermark
unchanged alone would repeatedly import the same capped prefix.

## Decision

Each watermark resource keeps a continuation in the latest completed sync run's
existing statistics JSON: GitHub's next REST Link URL or GraphQL endCursor, the
original lower bound, and the highest timestamp observed across its segments.
The next run spends at most its configured page cap starting at that continuation.
Only exhausting the walk (or reaching the existing incremental boundary) clears
the continuation and advances the watermark to the accumulated maximum.

The GitHub node/sha upserts remain replay-safe. REST history/backfill segments
use unconditional reads so a bodyless 304 cannot discard a continuation Link.
After completion the next incremental walk starts at the head, using the normal
watermark overlap, to recover updates made during backfill.

Continuations are checkpointed alongside committed writes, including known
GitHub failures after another resource finished. Unexpected failures roll back
writes and preserve the prior continuation rather than skip rolled-back rows.
The advisory repository lock serializes progress. No schema change is required.

## Alternatives

Restarting with an unchanged watermark cannot progress under a stable cap.
Increasing the cap each run abandons the hard work bound. Storing an entire URL
in the existing 255-character GraphQL cursor column risks truncation; statistics
JSON can represent each resource's complete continuation and original bounds.

## Consequences

Large imports can take several scheduled runs; truncation remains visible. A
continuation depends on GitHub's pagination semantics, including mutable REST
page ordering. The watermark is never a claim that a capped prefix covered all
history. Existing watermarks already advanced by older releases cannot identify
missing history automatically; this prevents new stranded imports and needs no
unrequested destructive reset of existing cursors.

# 0018. Replay review withdrawals against their existing match

Date: 2026-11-09
Status: Accepted

## Context

Incremental overlap replays the same review-request removal events. Matching only
outstanding requests made a replay cancel a second, older request. This is a
stored-fact idempotency bug; the reproduction does not establish metric impact.

## Decision

A removal can match an outstanding request or one already removed at that same
instant. Process events chronologically with an ID tie-break and claim each
request once per pull-request payload. Select the latest request with a stable
node-ID tie-break. Thus replay finds its existing match, and distinct simultaneous
removals in the same timeline can still cancel separate requests.

## Consequences

No schema or public API changes are needed. Existing incorrectly withdrawn rows
are not automatically repaired: the stored timestamp cannot prove the original
event identity. GitHub timeline truncation remains reported, and this does not
invent missing events. The model stores removal timestamps rather than IDs; if
future ingestion combines disjoint fragments with distinct removals at exactly
the same instant, persistent removal IDs should be modeled explicitly.

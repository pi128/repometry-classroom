# 0001. Record architecture decisions

Date: 2026-08-29
Status: Accepted

## Context

This project is graded on a written report as much as on running software. The
reasoning behind our choices — why GraphQL for pull requests, why an OAuth App
rather than a GitHub App, why we report medians instead of means — is worth more
to that report than the code itself, and it is the first thing that evaporates.
Four people working part-time across twelve weeks will not remember in November
why a decision was made in September.

## Decision

We record every non-obvious technical decision as a numbered Architecture Decision
Record in `docs/adr/`, using the four-section format in `0000-template.md`:
Context, Decision, Alternatives Considered, Consequences. An ADR is written in the
same pull request as the change it describes, not reconstructed afterward.

## Alternatives Considered

**A single running design document.** Cheaper to start, but it records only the
current state. The reasoning we need for the report is precisely the part a living
document overwrites — the alternatives we rejected and why.

**Commit messages and pull request descriptions.** These already exist and cost
nothing extra, but they are ordered by time rather than by topic, and reading
sixty of them to reconstruct one decision is exactly the end-of-semester
archaeology we are trying to avoid.

**Nothing; write the report at the end.** This is the default outcome and the
reason the requirement exists.

## Consequences

Every substantive pull request carries a small documentation cost. In exchange,
the final report has a source: the ADR set is a chronological record of our
reasoning that can be edited into prose rather than recalled from memory.

ADRs are immutable once accepted. A decision that changes gets a new ADR that
supersedes the old one, and the old one stays in the repository — a superseded
decision plus the reason it was superseded is more informative than either alone.

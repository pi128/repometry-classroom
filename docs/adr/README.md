# Architecture decision records

Each record explains one decision: the context, what we chose, and what it costs.
New records copy [`0000-template.md`](0000-template.md). All 15 are accepted.

| Number | Decision |
|---|---|
| [0001](0001-record-architecture-decisions.md) | Record architecture decisions |
| [0002](0002-python-314-and-no-monorepo-tooling.md) | Python 3.14, uv, and two independent workspaces |
| [0003](0003-oauth-app-not-github-app.md) | An OAuth App, not a GitHub App, and the narrowest possible scope |
| [0004](0004-one-http-library.md) | One HTTP library, and ASGITransport instead of TestClient |
| [0005](0005-no-docker-in-local-development.md) | No Docker in the local development path |
| [0006](0006-opaque-sessions-not-jwts.md) | Opaque server-side sessions, not JWTs |
| [0007](0007-token-encryption-and-its-limits.md) | Encrypting GitHub tokens at rest, and what that does not protect against |
| [0008](0008-rest-graphql-split.md) | Reading pull requests over GraphQL and everything else over REST |
| [0009](0009-incremental-sync.md) | Incremental sync by watermark, with a deliberate overlap |
| [0010](0010-recorded-fixtures.md) | Testing against recorded responses, not written ones |
| [0011](0011-samples-in-sql-summaries-in-python.md) | Samples in SQL, summaries in Python; median and p75 with n of at least 5 |
| [0012](0012-oauth-pkce.md) | Bind OAuth authorization-code redemption with PKCE S256 |
| [0013](0013-opaque-contributor-identities.md) | Keyed contributor identities |
| [0018](0018-idempotent-review-withdrawals.md) | Replay review withdrawals against their existing match |
| [0019](0019-resumable-bounded-history.md) | Resume bounded history before advancing its watermark |

Numbers 0014 to 0017 were never used: the records written with the audit fixes
(pull request #45) were numbered from 0018. No record was deleted or renumbered.

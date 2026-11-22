# 12. Bind OAuth authorization-code redemption with PKCE S256

Date: 2026-11-09

Status: Accepted

## Context

GitHub's OAuth App documentation supports PKCE and recommends S256. Its July 2025
announcement confirms support for OAuth Apps as well as GitHub Apps. Client
secrets and local browser-bound state remain in use; PKCE adds provider-side
binding of the authorization code to the initiating browser transaction.

## Decision

Send S256 code_challenge at authorization and code_verifier at token exchange.
Derive the verifier with HMAC-SHA256, keyed by the existing random 256-bit
transaction cookie and a fixed versioned PKCE domain label. Base64url without
padding yields a 43-character verifier. The challenge is the base64url SHA256
of its ASCII representation. Validate state and the matching transaction cookie
before deriving or redeeming. There is no fallback to unbound exchange.

## Consequences

No migration or additional secret storage is needed: only existing state/txn
hashes are persisted. The raw cookie remains short-lived, HttpOnly and Secure
outside development. The verifier differs from the cookie and its database
hash; database readers cannot recover it. Never log the verifier or token form.
Synthetic regressions check the actual authorize URL and exchange form, fresh
challenges, replay rejection and existing browser binding checks. They do not
prove a live GitHub exchange; no credentials or OAuth App were created.

## Sources

Checked 2026-11-09:

- [GitHub OAuth App authorization](https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/authorizing-oauth-apps)
- [GitHub PKCE support announcement](https://github.blog/changelog/2025-07-14-pkce-support-for-oauth-and-github-app-authentication/)

# 0006. Opaque server-side sessions, not JWTs

Date: 2026-08-29
Status: Accepted

## Context

Once a user has signed in with GitHub, the browser needs to prove on each
subsequent request that it is still them. The two shapes this normally takes are
a self-contained signed token (a JWT in a cookie or header), and an opaque random
identifier that means nothing without the server's copy of it.

The choice is usually argued on scalability grounds, which for a four-person
capstone running one process is not the interesting axis. What decides it here is
revocation. ADR 0003 commits us to handling a token the user has withdrawn on
GitHub's side, and the required behaviour is that **every** session belonging to
that user stops working at that moment, not when it happens to expire.

## Decision

A session is 32 bytes from `secrets.token_urlsafe`. The browser holds it in a
cookie that is `HttpOnly`, `SameSite=Lax`, `Path=/`, and `Secure` everywhere
except `APP_ENV=dev`. The database stores **only its SHA-256**, in `sessions`.

Expiry is absolute — seven days from issue — rather than sliding, so a stolen
session stops working at a time we can state rather than one that renews itself
for as long as it is used.

Plain SHA-256 rather than a password hash. The input is 32 random bytes, so there
is no dictionary to attack; a work factor would slow our own request path down
and buy nothing.

## Alternatives Considered

**A signed JWT in a cookie.** No database lookup per request, and it is what most
tutorials reach for. Rejected on revocation: a JWT is valid until it expires,
because that is the entire premise. Revoking one before then requires a
server-side denylist checked on every request — which is a database lookup per
request, exactly what the JWT was chosen to avoid, plus a second mechanism to
maintain. Short expiries with refresh tokens narrow the window rather than
closing it, and add a refresh flow we have no other use for.

**A signed cookie carrying the user ID** (Starlette's `SessionMiddleware`).
Simpler than a JWT and has the same defect: the cookie stays valid until it
expires, so revocation needs server-side state anyway. It also requires a signing
secret. We removed `SESSION_SECRET` in the commit that finished the OAuth
callback precisely because nothing signs anything here — an unused secret is a
liability, because someone eventually generates one, believes it is load-bearing,
and is careful with the wrong value.

**The GitHub token as the session credential.** Named only to reject it: it would
put a credential for a third-party service in a browser cookie, and it is exactly
what "the access token never reaches the browser" rules out.

## Consequences

Every authenticated request costs one indexed lookup on `sessions.session_token_hash`.
At our scale that is not a cost worth optimising, and it buys the property the
revocation path needs: `DELETE FROM sessions WHERE user_id = ?` ends every session
a user holds, immediately, with no denylist to maintain.

A database dump contains no replayable sessions, only digests.

Expired rows accumulate until something removes them. `sessions.expires_at` is
indexed for that sweep; the sweep itself is not yet written, because nothing has
run long enough to need it. It belongs with the other periodic work in Phase 2.

Signing out is a delete, and it ends one session. Revocation ends all of them.
Those are genuinely different events and the code keeps them apart.

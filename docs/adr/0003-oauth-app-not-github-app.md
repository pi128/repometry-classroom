# 0003. An OAuth App, not a GitHub App, and the narrowest possible scope

Date: 2026-08-29
Status: Accepted

## Context

GitHub offers two ways for a third-party application to act on a user's behalf,
and they are not interchangeable.

An **OAuth App** authenticates a user and receives a token that carries that user's
permissions everywhere those permissions reach. Setup is one form and one callback
URL. Rate limits are 5,000 REST requests per hour **per authenticated user**.

A **GitHub App** is installed onto specific accounts or repositories and receives
an installation token scoped to exactly those repositories and exactly the
permissions the installation granted. Its rate limit scales with the size of the
installation rather than being fixed per user, and its permissions are finer
grained — "pull requests: read" is a real permission, where an OAuth App's `repo`
scope is read *and write* across every repository the user can reach.

On the merits, a GitHub App is the better primitive for what we are building. We
are choosing the OAuth App anyway, and this record exists so that choice is
visible as a tradeoff rather than an oversight.

## Decision

**An OAuth App for v1**, using the authorization code flow with a
cryptographically random `state` parameter stored server-side and bound to the
pre-auth session.

**Scopes: `read:user` only.** Not `public_repo`. Reading public repository data —
pull requests, reviews, commits, issues — requires no repository scope at all;
`public_repo` is a *write* scope that grants push access to every public
repository the user owns. Requesting it would put "may write to your
repositories" on the consent screen of an application whose headline promise is
that it never writes to GitHub, in exchange for permissions we would never use.

Private repository support is out of scope for v1. If we add it, it needs the
`repo` scope, which is read and write across every repository the user can reach,
and it needs its own ADR — that is a material expansion of what users are
trusting us with, and it is a strong argument for switching to a GitHub App at
the same time.

## Alternatives Considered

**A GitHub App.** Finer-grained permissions (`pull_requests: read` rather than
all-of-`repo`), installation-scoped access, and a rate limit that grows with the
installation. Rejected for v1 on three counts: it needs a per-repository or
per-organization installation step before any data can be read, which adds a
failure mode to a live demo where we may not own the account being demonstrated;
the token model is more complex — installation tokens expire hourly and must be
minted from a signed JWT, which is a second authentication mechanism for a team
that has not built a first one; and none of that complexity buys us anything for
public repositories, which is all v1 supports.

**An OAuth App with `public_repo`, as the brief originally specified.** Rejected
on the security merits above: it is a write scope, and we are read-only.

**A personal access token pasted into a form.** Simplest possible implementation
and the reason it is worth naming: it asks users to hand a long-lived credential
to a student project, teaches them a habit worth discouraging, and eliminates the
OAuth flow that is one of the things this project is meant to demonstrate.

## Consequences

Our rate limit is 5,000 REST requests per hour per signed-in user, and GraphQL
points are budgeted separately. Sync scheduling has to respect a floor that leaves
headroom for interactive requests; that mechanism is Phase 2's problem and is
specified there.

Users see a consent screen asking only to read their profile. That is a claim we
can defend in the presentation, and it is the concrete payoff of not taking
`public_repo`.

Private repositories are unsupported until someone writes the ADR that changes it.

If this project continues past the semester, migrating to a GitHub App is the
first thing to do. Writing the GitHub client behind an interface that does not
assume where the token came from keeps that door open at no cost.

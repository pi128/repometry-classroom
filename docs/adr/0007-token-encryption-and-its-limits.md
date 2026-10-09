# 0007. Encrypting GitHub tokens at rest, and what that does not protect against

Date: 2026-08-29
Status: Accepted

## Context

Signing in leaves us holding a GitHub access token for each user. It is a
credential for a third-party service belonging to someone else, and we hold it
because periodic sync needs to work when the user is not present.

The brief requires it encrypted at rest with a key from the environment. Doing
that is easy. Describing accurately what it buys is the part worth writing down,
because "we encrypt tokens at rest" is a sentence that invites a reader to assume
more than it means.

## Decision

Fernet — AES-128-CBC with an HMAC-SHA256 authentication tag — keyed by
`TOKEN_ENCRYPTION_KEY` from the environment. Ciphertext goes in
`users.access_token_encrypted` as `bytea`. Plaintext exists only in memory, for
the duration of the request that uses it.

The column is nullable, so revocation clears the token and keeps the person.

Decryption failure raises `TokenDecryptionError`, deliberately distinct from
GitHub reporting a token revoked. One means the key changed and is our fault; the
other means the user withdrew access and is their decision. Both end in "ask them
to sign in again", but conflating them would make the logs useless for telling
which happened.

**Key rotation is not implemented.** Rotating means every user signs in again,
which here is one click and loses nothing — identity and synced data key on
GitHub's node ID, not on a token. `MultiFernet` would let old ciphertext survive
a rotation and is worth twenty lines the moment re-authenticating everyone
becomes expensive. It is not expensive now.

## Alternatives Considered

**`pgcrypto`, encrypting inside Postgres.** The brief offers it as an equal
option and it is not one, for a specific reason: the key has to reach the
database. Passing it as a query parameter puts it in the statement text, which
means it can surface in `pg_stat_statements`, in slow-query logs, and in the
error output of any query that fails while holding it. Storing the key in the
database alongside the data it protects is worse. Application-side encryption
keeps the key in one process's environment and out of every query.

**No encryption; rely on database access control.** Defensible if the only threat
is a remote attacker with no database access, and it is exactly wrong for the
threat we can actually name: a `pg_dump` in a Downloads folder, a backup on a
shared drive, a query result on a projector during a demo. Those are the
realistic exposures for a student project, and they are the ones encryption at
rest addresses.

**A managed KMS with envelope encryption.** The right answer for a system that
outlives a semester. Rejected as scope: it adds a cloud dependency and an
authentication path to a project that has to run on four laptops with no
accounts, in exchange for protecting against an attacker who has already achieved
code execution — which, as below, this is not defending against anyway.

## Consequences

**What this protects against.** A database dump contains no usable tokens. That
covers stolen backups, a misconfigured replica, a file left in the wrong folder,
and a screenshot of a query result.

**What it does not protect against, stated plainly.** The key lives in the same
environment as the application. Anything that can run our code can read the key
and decrypt every token in the table. Encryption at rest is not a defence against
application compromise, and the final report should not imply that it is. If an
attacker reaches our process, the encryption is decoration.

The honest summary is that this narrows one specific and likely exposure, and
that a second layer — the token never being logged — is handled separately by the
redaction in `app/logging.py`, which is what covers the other realistic way a
token escapes.

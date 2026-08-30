"""Creating and consuming the OAuth `state`, bound to the browser that started it.

Two secrets are generated per sign-in attempt:

`state` goes to GitHub and comes back as a query parameter on the callback.
`txn`   goes to the browser as a short-lived cookie and comes back as a cookie.

Only their SHA-256 digests are stored. The callback must present both, and both
must match the same row. This is the part that a bare `state` check misses: a
`state` on its own is a value an attacker can mint by starting their own sign-in
and then handing to a victim, which lands the victim in the *attacker's* account.
Requiring a cookie the attacker cannot set on the victim's browser is what closes
that.
"""

import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.crypto import hash_secret
from app.models import OAuthState


@dataclass(frozen=True)
class PendingAuth:
    """The two values the caller must hand out: one to GitHub, one to the browser."""

    state: str
    txn: str


async def create_pending_auth(
    session: AsyncSession, settings: Settings, redirect_to: str | None
) -> PendingAuth:
    state = secrets.token_urlsafe(32)
    txn = secrets.token_urlsafe(32)

    session.add(
        OAuthState(
            state_hash=hash_secret(state),
            txn_hash=hash_secret(txn),
            redirect_to=redirect_to,
            expires_at=datetime.now(UTC) + timedelta(seconds=settings.oauth_state_ttl_seconds),
        )
    )
    await session.flush()
    return PendingAuth(state=state, txn=txn)


async def consume_pending_auth(
    session: AsyncSession, state: str | None, txn: str | None
) -> OAuthState | None:
    """Verify and delete a pending sign-in. Returns None if anything is wrong.

    Deliberately returns a single None for every failure -- unknown state, missing
    cookie, wrong cookie, expired row -- rather than distinguishing them. The
    caller has no legitimate use for the difference, and an error message that
    reported it would tell an attacker which half of the check they had already
    beaten.
    """
    if not state or not txn:
        return None

    row = await session.scalar(
        select(OAuthState).where(OAuthState.state_hash == hash_secret(state))
    )
    if row is None:
        return None

    # Delete first, so a replay of the same state loses even if two callbacks
    # arrive at once.
    await session.execute(delete(OAuthState).where(OAuthState.id == row.id))

    if not secrets.compare_digest(row.txn_hash, hash_secret(txn)):
        return None
    if row.expires_at <= datetime.now(UTC):
        return None
    return row


async def purge_expired(session: AsyncSession) -> None:
    """Remove abandoned sign-in attempts. Called opportunistically on new ones.

    Opportunistic rather than scheduled: the table only grows when someone starts
    a sign-in, so the moment someone starts one is exactly when it is worth a
    cheap indexed delete. It saves us a background job that would exist to tidy a
    table that is never large.
    """
    await session.execute(delete(OAuthState).where(OAuthState.expires_at <= datetime.now(UTC)))

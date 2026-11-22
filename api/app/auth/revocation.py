"""What to do when a stored GitHub token stops working.

There are two ways that happens and they are not the same event:

**GitHub reports the token revoked** (a 401). The user withdrew access, or an
administrator did. Every browser signed in as that user must lose its session,
not just the one that happened to make the failing call -- the user's intent was
"stop this application", and honouring it in one tab would be a strange reading.

**The ciphertext will not decrypt.** TOKEN_ENCRYPTION_KEY changed. That is our
problem rather than the user's, but the remedy is identical from here: the token
is unusable, so drop it and ask them to sign in again.

In both cases the user row survives. Their identity, and eventually their synced
repository data, are keyed on GitHub's node ID rather than on a token, so signing
in again picks up exactly where they left off.
"""

from datetime import UTC, datetime, timedelta

import structlog
from fastapi import HTTPException, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.cookies import clear_session_cookie
from app.auth.github import GithubToken, refresh_access_token
from app.auth.sessions import end_all_sessions_for_user
from app.config import Settings, get_settings
from app.github.errors import GithubError, TokenRevokedError
from app.models import User

log = structlog.get_logger(__name__)

# Renew a little before GitHub's deadline, so a token is never handed to a sync
# that will outlive it by a few seconds.
REFRESH_MARGIN = timedelta(minutes=5)

_TOKEN_COLUMNS = [
    "access_token_encrypted",
    "refresh_token_encrypted",
    "access_token_expires_at",
    "token_scopes",
]


def store_token(user: User, token: GithubToken, *, now: datetime | None = None) -> None:
    """Save a token GitHub just issued, with its refresh token and expiry if it has them."""
    from app.crypto import encrypt_token

    now = now or datetime.now(UTC)
    user.access_token_encrypted = encrypt_token(token.access_token)
    if token.scope:
        # A refresh may answer with an empty scope; the grant has not narrowed.
        user.token_scopes = token.scope
    user.refresh_token_encrypted = (
        encrypt_token(token.refresh_token) if token.refresh_token else None
    )
    user.access_token_expires_at = (
        now + timedelta(seconds=token.expires_in) if token.expires_in else None
    )


async def revoke_local_access(session: AsyncSession, user: User, *, reason: str) -> None:
    """Drop the stored token and end every session belonging to this user."""
    user.access_token_encrypted = None
    user.refresh_token_encrypted = None
    user.access_token_expires_at = None
    user.token_scopes = None
    await end_all_sessions_for_user(session, user.id)
    await session.commit()
    log.info("access_revoked", user_id=user.id, reason=reason)


def _due_for_refresh(user: User, now: datetime) -> bool:
    return (
        user.refresh_token_encrypted is not None
        and user.access_token_expires_at is not None
        and user.access_token_expires_at - REFRESH_MARGIN <= now
    )


async def resolve_token(
    session: AsyncSession, user: User, *, settings: Settings | None = None
) -> str:
    """The user's GitHub token in plaintext, or raise having cleaned up.

    An access token that is about to expire is renewed first with the stored
    refresh token. Both failure modes end the same way -- no usable token, every
    session gone, sign in again -- but they are reached differently and logged
    differently, so the logs can say which happened.
    """
    from app.crypto import TokenDecryptionError, decrypt_token

    if user.access_token_encrypted is None:
        await revoke_local_access(session, user, reason="missing_token")
        raise NoUsableTokenError("no stored token for this user")

    if _due_for_refresh(user, datetime.now(UTC)):
        await _refresh(session, user, settings or get_settings())

    try:
        return decrypt_token(user.access_token_encrypted)
    except TokenDecryptionError:
        await revoke_local_access(session, user, reason="undecryptable_token")
        raise NoUsableTokenError("stored token could not be decrypted") from None


async def _refresh(session: AsyncSession, user: User, settings: Settings) -> None:
    """Swap the stored token pair for a new one, committing before returning.

    GitHub's refresh tokens are single use, so two refreshes racing (the hourly
    sync and a page load, say) would have the loser rejected as if access had
    been withdrawn. The row lock makes the second wait, then see the new expiry
    and use the token the first one stored.
    """
    from app.crypto import TokenDecryptionError, decrypt_token

    # Lock only the users row (the model eager-joins its actor, and Postgres
    # will not lock the nullable side of an outer join), then re-read it.
    await session.execute(select(User.id).where(User.id == user.id).with_for_update())
    await session.refresh(user, _TOKEN_COLUMNS)
    if not _due_for_refresh(user, datetime.now(UTC)):
        await session.commit()  # someone else renewed it while we waited
        return

    try:
        refresh_token = decrypt_token(user.refresh_token_encrypted)  # type: ignore[arg-type]
    except TokenDecryptionError:
        await revoke_local_access(session, user, reason="undecryptable_token")
        raise NoUsableTokenError("stored token could not be decrypted") from None

    try:
        token = await refresh_access_token(settings, refresh_token)
    except TokenRevokedError:
        await revoke_local_access(session, user, reason="refresh_token_rejected")
        raise NoUsableTokenError("GitHub rejected the stored refresh token") from None
    except GithubError as exc:
        # GitHub is unreachable or unhappy. The refresh token is not known to be
        # bad, so nobody is signed out; the next attempt tries again.
        await session.rollback()
        raise TokenRefreshFailedError(str(exc)) from exc

    store_token(user, token)
    await session.commit()
    log.info("token_refreshed", user_id=user.id)


class NoUsableTokenError(RuntimeError):
    """There is no token we can act with. The caller must sign the user out."""


def signed_out() -> HTTPException:
    """401 with an expired cookie attached to the exception response itself."""
    response = Response()
    clear_session_cookie(response, get_settings())
    return HTTPException(
        status_code=401,
        detail="Your GitHub authorization was withdrawn. Please sign in again.",
        headers={"set-cookie": response.headers["set-cookie"]},
    )


class TokenRefreshFailedError(NoUsableTokenError):
    """The token needs renewing and GitHub could not be reached to do it.

    A subclass so callers that only care whether there is a token keep working,
    but the user is *not* signed out: try again later.
    """

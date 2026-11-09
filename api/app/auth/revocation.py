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

import structlog
from fastapi import HTTPException, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.cookies import clear_session_cookie
from app.auth.sessions import end_all_sessions_for_user
from app.config import get_settings
from app.models import User

log = structlog.get_logger(__name__)


async def revoke_local_access(session: AsyncSession, user: User, *, reason: str) -> None:
    """Drop the stored token and end every session belonging to this user."""
    user.access_token_encrypted = None
    user.token_scopes = None
    await end_all_sessions_for_user(session, user.id)
    await session.commit()
    log.info("access_revoked", user_id=user.id, reason=reason)


async def resolve_token(session: AsyncSession, user: User) -> str:
    """The user's GitHub token in plaintext, or raise having cleaned up.

    Both failure modes end the same way -- no usable token, every session gone,
    sign in again -- but they are reached differently and logged differently, so
    the logs can say which happened.
    """
    from app.crypto import TokenDecryptionError, decrypt_token

    if user.access_token_encrypted is None:
        await revoke_local_access(session, user, reason="missing_token")
        raise NoUsableTokenError("no stored token for this user")

    try:
        return decrypt_token(user.access_token_encrypted)
    except TokenDecryptionError:
        await revoke_local_access(session, user, reason="undecryptable_token")
        raise NoUsableTokenError("stored token could not be decrypted") from None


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

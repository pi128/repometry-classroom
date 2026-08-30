"""Turning a session cookie into a user.

Read-only on purpose. Authentication runs on every request, and a dependency that
wrote to the database would mean a write per page view, plus a commit buried in a
dependency where nobody expects one. The only thing that updates a session row is
`/api/me`, which the frontend calls once on load.
"""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import Cookie, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.cookies import SESSION_COOKIE
from app.crypto import hash_secret
from app.db import get_session
from app.models import UserSession


async def load_session(
    db: Annotated[AsyncSession, Depends(get_session)],
    token: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None,
) -> UserSession | None:
    """Look up a session by the digest of the cookie. Expired counts as absent."""
    if not token:
        return None

    row = await db.scalar(
        select(UserSession).where(UserSession.session_token_hash == hash_secret(token))
    )
    if row is None:
        return None
    if row.expires_at <= datetime.now(UTC):
        return None
    return row


CurrentSession = Annotated[UserSession | None, Depends(load_session)]


async def require_session(session: CurrentSession) -> UserSession:
    """401 when there is no usable session.

    401 rather than 403: the client is not authenticated, and the frontend reads
    this status as "show the sign-in button" rather than "you are signed in but
    not allowed", which is a different screen.
    """
    if session is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not signed in")
    return session


RequiredSession = Annotated[UserSession, Depends(require_session)]

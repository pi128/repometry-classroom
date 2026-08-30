"""Creating and ending browser sessions."""

import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.crypto import hash_secret
from app.models import User, UserSession


async def create_session(session: AsyncSession, settings: Settings, user: User) -> str:
    """Issue a new session and return the token the browser will hold.

    The token is returned once and never stored; only its digest goes to the
    database. There is deliberately no way to read a session token back out of
    the system, including for us.
    """
    token = secrets.token_urlsafe(32)
    session.add(
        UserSession(
            session_token_hash=hash_secret(token),
            user_id=user.id,
            expires_at=datetime.now(UTC) + timedelta(days=settings.session_ttl_days),
        )
    )
    await session.flush()
    return token


async def end_session(session: AsyncSession, token: str) -> None:
    """Delete one session. Signing out must not depend on the cookie expiring."""
    await session.execute(
        delete(UserSession).where(UserSession.session_token_hash == hash_secret(token))
    )


async def end_all_sessions_for_user(session: AsyncSession, user_id: int) -> None:
    """Delete every session belonging to a user.

    Used when GitHub reports the token revoked: the user has withdrawn access,
    so every browser holding a session for them must lose it, not just the one
    that happened to make the failing request.
    """
    await session.execute(delete(UserSession).where(UserSession.user_id == user_id))

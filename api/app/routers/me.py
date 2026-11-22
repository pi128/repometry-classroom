"""Who is signed in.

Answers from our own database, never from GitHub. Calling `/user` on every page
load would spend rate-limit budget re-fetching a login and an avatar we already
stored at sign-in, and would make the dashboard's responsiveness depend on
GitHub's.

The consequence, stated plainly because it is a real one: a token revoked on
GitHub's side is not noticed here. It is noticed the next time we actually call
GitHub -- at sign-in now, and during sync from Phase 2 -- and that path clears the
session (commit 6).
"""

from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.cookies import clear_session_cookie
from app.auth.dependencies import RequiredSession
from app.auth.github import GithubError, TokenRevokedError, fetch_viewer
from app.auth.revocation import (
    NoUsableTokenError,
    TokenRefreshFailedError,
    resolve_token,
    revoke_local_access,
)
from app.config import Settings, get_settings
from app.db import get_session
from app.services.actors import upsert_actor

router = APIRouter(prefix="/api", tags=["me"])

# How stale last_seen_at may get before we bother writing. Without a threshold,
# every page load is a write for a column nothing reads in real time.
TOUCH_AFTER = timedelta(minutes=5)


class MeResponse(BaseModel):
    login: str
    avatar_url: str | None
    scopes: str | None


@router.get("/me", response_model=MeResponse)
async def me(
    session: RequiredSession,
    db: Annotated[AsyncSession, Depends(get_session)],
) -> MeResponse:
    now = datetime.now(UTC)
    if session.last_seen_at is None or now - session.last_seen_at > TOUCH_AFTER:
        session.last_seen_at = now
        await db.commit()

    user = session.user
    return MeResponse(
        login=user.actor.login,
        avatar_url=user.actor.avatar_url,
        # Surfaced so a permissions problem in Phase 2 reads as a permissions
        # problem rather than as an unexplained empty dashboard.
        scopes=user.token_scopes,
    )


@router.post("/me/refresh", response_model=MeResponse)
async def refresh(
    session: RequiredSession,
    response: Response,
    db: Annotated[AsyncSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> MeResponse:
    """Re-read the signed-in user's profile from GitHub.

    This is the one place in Phase 1 that uses a *stored* token, which makes it
    the one place revocation can be discovered. It is a POST and is never called
    automatically on page load: doing that would put a GitHub round trip, and a
    rate-limit request, behind every refresh of the dashboard.

    Phase 2's sync calls `revoke_local_access` the same way when a request during
    ingestion comes back 401.
    """
    user = session.user

    try:
        token = await resolve_token(db, user, settings=settings)
    except TokenRefreshFailedError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="GitHub could not be reached. Your session is unaffected.",
        ) from exc
    except NoUsableTokenError:
        # Already revoked, undecryptable, or the refresh token was refused.
        raise _signed_out(response, settings) from None

    try:
        viewer = await fetch_viewer(token)
    except TokenRevokedError:
        await revoke_local_access(db, user, reason="github_401")
        raise _signed_out(response, settings) from None
    except GithubError as exc:
        # GitHub is unreachable or unhappy for some other reason. The token is
        # not known to be bad, so the session stays.
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="GitHub could not be reached. Your session is unaffected.",
        ) from exc

    actor = await upsert_actor(
        db,
        node_id=viewer.node_id,
        login=viewer.login,
        avatar_url=viewer.avatar_url,
        is_bot=viewer.is_bot,
    )
    await db.commit()

    return MeResponse(login=actor.login, avatar_url=actor.avatar_url, scopes=user.token_scopes)


def _signed_out(response: Response, settings: Settings) -> HTTPException:
    """401 plus an expired cookie, so the browser stops presenting a dead session."""
    clear_session_cookie(response, settings)
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Your GitHub authorization was withdrawn. Please sign in again.",
        headers={"set-cookie": response.headers.get("set-cookie", "")},
    )

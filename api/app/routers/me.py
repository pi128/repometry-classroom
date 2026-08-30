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

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import RequiredSession
from app.db import get_session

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

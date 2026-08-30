"""Browser sessions.

The class is `UserSession`, not `Session`, because `Session` in a SQLAlchemy
codebase already means something else and a file that imports both is a file
someone will misread.

The database stores only the SHA-256 of the session token. The token itself lives
in the user's cookie and nowhere else, so a database dump contains no session
anyone can replay. SHA-256 without a work factor is the right choice here: the
token is 32 random bytes, so there is no dictionary to attack -- the slow hashing
that protects human-chosen passwords would buy nothing.
"""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Identity, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base
from app.models.user import User


class UserSession(Base):
    __tablename__ = "sessions"

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)

    # SHA-256 hex digest of the opaque token held by the browser.
    session_token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    user: Mapped[User] = relationship(lazy="joined")

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # Absolute expiry, not sliding: a stolen session stops working at a time we
    # can state, rather than one that renews itself for as long as it is used.
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)

"""Someone who has signed in.

A user is a `GithubActor` that also carries an access token. The split matters
because most actors never sign in -- they are simply people who appear in a
repository's history -- and a token column on every one of them would be a column
that is null a thousand times for every time it is set.
"""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Identity, LargeBinary, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.actor import GithubActor
from app.models.base import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)

    github_actor_id: Mapped[int] = mapped_column(
        ForeignKey("github_actors.id", ondelete="RESTRICT"), unique=True
    )
    actor: Mapped[GithubActor] = relationship(lazy="joined")

    # Fernet ciphertext, never the token itself. Nullable on purpose: when GitHub
    # reports the token revoked we clear it and keep the user row, so their
    # identity and history survive and they can simply sign in again.
    access_token_encrypted: Mapped[bytes | None] = mapped_column(LargeBinary, default=None)

    # Only set when the OAuth App issues expiring tokens: the access token then
    # lasts eight hours, and this (also Fernet ciphertext) buys the next one.
    refresh_token_encrypted: Mapped[bytes | None] = mapped_column(LargeBinary, default=None)
    access_token_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), default=None
    )

    # The scopes GitHub actually granted, which is not necessarily what we asked
    # for. Worth storing so a permission problem reads as a permission problem.
    token_scopes: Mapped[str | None] = mapped_column(String(512), default=None)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)

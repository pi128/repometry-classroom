"""A GitHub identity.

Everyone who appears anywhere in the data is an actor: pull request authors,
reviewers, committers, bots, and the people who sign in. A signed-in user is an
actor who additionally has a token (see `user.py`).

Keeping identity in one table means a login rename updates one row. The
alternative -- copying `login` onto every table that references a person -- is how
the same human ends up displayed under two names in two panels.
"""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Identity, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class GithubActor(Base):
    __tablename__ = "github_actors"

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)

    # GitHub's global node ID is the only identifier that survives a rename, so
    # it is what every upsert keys on.
    github_node_id: Mapped[str] = mapped_column(String(255), unique=True, index=True)

    login: Mapped[str] = mapped_column(String(255), index=True)
    avatar_url: Mapped[str | None] = mapped_column(String(1024), default=None)

    # Bots are excluded from review-participation metrics via a configurable list;
    # this flag is what GitHub itself reports, which is the cheaper first filter.
    is_bot: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

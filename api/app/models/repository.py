"""A repository we sync.

Keyed on GitHub's node ID, like every other synced entity, because owner and name
both change when a repository is renamed or transferred. `(owner, name)` is
indexed for lookup but deliberately **not** unique: GitHub releases a name when a
repository is renamed, so a stale row and a new repository can legitimately share
one, exactly as two actors can share a login.
"""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Identity, Index, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Repository(Base):
    __tablename__ = "repositories"
    __table_args__ = (Index("ix_repositories_owner_name", "owner", "name"),)

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    github_node_id: Mapped[str] = mapped_column(String(255), unique=True, index=True)

    owner: Mapped[str] = mapped_column(String(255))
    name: Mapped[str] = mapped_column(String(255))
    default_branch: Mapped[str] = mapped_column(String(255), default="main")

    # v1 syncs public repositories only. Stored anyway so that a repository which
    # turns private after we synced it is visible as such rather than as a
    # mysterious run of 404s.
    is_private: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")

    # Summary facts, read from the same /repos payload as the fields above. All
    # nullable: "GitHub did not say" must stay distinguishable from zero.
    description: Mapped[str | None] = mapped_column(Text, default=None)
    homepage: Mapped[str | None] = mapped_column(String(1024), default=None)
    stars: Mapped[int | None] = mapped_column(Integer, default=None)
    forks: Mapped[int | None] = mapped_column(Integer, default=None)
    # subscribers_count. GitHub's `watchers_count` is a legacy alias for stars.
    watchers: Mapped[int | None] = mapped_column(Integer, default=None)
    # open_issues_count, named for what it counts: GitHub includes open PRs.
    open_issues_and_prs: Mapped[int | None] = mapped_column(Integer, default=None)
    license_spdx: Mapped[str | None] = mapped_column(String(100), default=None)
    topics: Mapped[list[str]] = mapped_column(ARRAY(String(100)), default=list, server_default="{}")
    archived: Mapped[bool | None] = mapped_column(Boolean, default=None)
    primary_language: Mapped[str | None] = mapped_column(String(100), default=None)
    github_created_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), default=None
    )
    pushed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)

    # Nullable: a repository outlives the person who added it, and everyone with
    # access syncs the same rows.
    added_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), default=None
    )

    # Set only by a run that finished successfully, so the dashboard's
    # "last synced" never reports a failure as freshness.
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

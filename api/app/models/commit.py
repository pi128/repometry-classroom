"""Commits on the default branch.

The primary key is `(repository_id, sha)`, not `sha` alone: a fork shares its
parent's history, so the same SHA legitimately appears under two repositories.

`author_id` is nullable and `author_email` is kept alongside it. A large share of
commits cannot be linked to a GitHub account -- unmatched emails, imported
history, co-author trailers -- and a required foreign key would mean either
dropping those commits or inventing identities for them. Commit frequency is the
metric most likely to be checked by eye during a demo, so it is the worst one to
quietly distort.

There are no `additions`/`deletions` columns. The commit list endpoint does not
return them, so populating them costs one REST request per commit, and the metric
that needs diff size (pull request size) reads it from GraphQL on the pull request
instead. A column we would never fill is a column that invites someone to trust
an empty chart.
"""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Commit(Base):
    __tablename__ = "commits"
    __table_args__ = (
        Index("ix_commits_repository_id_authored_at", "repository_id", "authored_at"),
    )

    repository_id: Mapped[int] = mapped_column(
        ForeignKey("repositories.id", ondelete="CASCADE"), primary_key=True
    )
    sha: Mapped[str] = mapped_column(String(40), primary_key=True)

    author_id: Mapped[int | None] = mapped_column(
        ForeignKey("github_actors.id", ondelete="RESTRICT"), default=None
    )
    author_email: Mapped[str | None] = mapped_column(String(320), default=None)
    author_name: Mapped[str | None] = mapped_column(String(255), default=None)

    authored_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    committed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    # Merge commits are excluded from commit frequency: they measure how a branch
    # was integrated, not work done.
    is_merge: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")

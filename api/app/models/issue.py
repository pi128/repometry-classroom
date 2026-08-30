"""Issues.

GitHub's issues endpoint returns pull requests as well -- every pull request is an
issue in its data model. Ingestion filters them out; if it did not, issue lead
time would silently become a blend of two different things.
"""

from datetime import datetime

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Issue(Base):
    __tablename__ = "issues"
    __table_args__ = (
        UniqueConstraint("repository_id", "number", name="uq_issues_repo_number"),
        Index("ix_issues_repository_id_created_at", "repository_id", "created_at"),
        Index("ix_issues_repository_id_github_updated_at", "repository_id", "github_updated_at"),
    )

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    github_node_id: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    repository_id: Mapped[int] = mapped_column(ForeignKey("repositories.id", ondelete="CASCADE"))
    number: Mapped[int] = mapped_column(Integer)

    author_id: Mapped[int | None] = mapped_column(
        ForeignKey("github_actors.id", ondelete="RESTRICT"), default=None
    )

    state: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)

    # "completed" or "not_planned". Lead time counts only the former: an issue
    # closed as not planned was abandoned, not delivered, and averaging the two
    # makes a team look faster the more work it drops.
    closed_reason: Mapped[str | None] = mapped_column(String(30), default=None)

    github_updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

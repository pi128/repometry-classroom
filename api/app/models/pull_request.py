"""Pull requests, reviews, and review requests.

Three tables rather than two, because a review request is its own fact and not a
property of a review. A reviewer can be asked twice, a request can be withdrawn,
and a request can be issued to someone who never reviews at all -- none of which
fits in a column on `reviews`. The brief lists exactly those as edge cases for
review turnaround, so the shape that represents them is the one that can answer
it.

Nothing derived is stored. `first_review_at` is in the brief's sketch and is
absent here on purpose: it is a function of the rows in `reviews`, and a cached
derivative silently goes wrong the moment its inputs change without the cache
being told. Phase 3 computes it.
"""

from datetime import datetime

from sqlalchemy import (
    Boolean,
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


class PullRequest(Base):
    __tablename__ = "pull_requests"
    __table_args__ = (
        UniqueConstraint("repository_id", "number", name="uq_pull_requests_repo_number"),
        Index("ix_pull_requests_repository_id_created_at", "repository_id", "created_at"),
        # The incremental sync reads and writes this every run: /pulls ignores
        # `since`, so paging stops at the first record older than the watermark.
        Index(
            "ix_pull_requests_repository_id_github_updated_at",
            "repository_id",
            "github_updated_at",
        ),
    )

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    github_node_id: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    repository_id: Mapped[int] = mapped_column(ForeignKey("repositories.id", ondelete="CASCADE"))
    number: Mapped[int] = mapped_column(Integer)

    # Nullable: GitHub reports a null author for a deleted account, and those pull
    # requests are still part of the repository's history.
    author_id: Mapped[int | None] = mapped_column(
        ForeignKey("github_actors.id", ondelete="RESTRICT"), default=None
    )

    state: Mapped[str] = mapped_column(String(20))
    is_draft: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # From a ReadyForReviewEvent in the timeline. Null for a pull request that was
    # never a draft, which is why time-to-first-review falls back to created_at.
    ready_for_review_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), default=None
    )
    merged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)

    # GitHub's updated_at, not ours. Named explicitly so nobody reads it as a
    # row-modification timestamp -- the incremental sync depends on it meaning
    # what GitHub says it means.
    github_updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    additions: Mapped[int | None] = mapped_column(Integer, default=None)
    deletions: Mapped[int | None] = mapped_column(Integer, default=None)
    changed_files: Mapped[int | None] = mapped_column(Integer, default=None)


class Review(Base):
    """A submitted review. Requests live in `review_requests`."""

    __tablename__ = "reviews"
    __table_args__ = (
        Index("ix_reviews_pull_request_id_submitted_at", "pull_request_id", "submitted_at"),
    )

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    github_node_id: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    pull_request_id: Mapped[int] = mapped_column(ForeignKey("pull_requests.id", ondelete="CASCADE"))
    reviewer_id: Mapped[int | None] = mapped_column(
        ForeignKey("github_actors.id", ondelete="RESTRICT"), default=None
    )

    # APPROVED, CHANGES_REQUESTED, COMMENTED, DISMISSED.
    state: Mapped[str] = mapped_column(String(20))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)


class ReviewRequest(Base):
    """A reviewer being asked, and possibly un-asked.

    One row per request event. `removed_at` is filled in when a matching
    ReviewRequestRemovedEvent appears, so a withdrawn request is distinguishable
    from one that is still outstanding -- and neither is confused with a review.
    """

    __tablename__ = "review_requests"
    __table_args__ = (
        Index("ix_review_requests_pull_request_id_requested_at", "pull_request_id", "requested_at"),
    )

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    github_node_id: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    pull_request_id: Mapped[int] = mapped_column(ForeignKey("pull_requests.id", ondelete="CASCADE"))
    # Null when the request went to a team rather than a person.
    reviewer_id: Mapped[int | None] = mapped_column(
        ForeignKey("github_actors.id", ondelete="RESTRICT"), default=None
    )

    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)

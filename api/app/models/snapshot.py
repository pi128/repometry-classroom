"""What GitHub says about a repository as a whole, replaced on every sync.

Languages and contributors have no "updated since", so they are not synced by
watermark like pull requests: each sync replaces the repository's rows whole.
`repository_snapshot_status` records the last answer per resource, including
*why* there is no data -- an empty repository and one GitHub refuses to list are
different facts, and both differ from "never synced".
"""

from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

SNAPSHOT_RESOURCES = ("languages", "contributors")
UNAVAILABLE_REASONS = ("empty_repository", "too_large", "none_detected")


class RepositoryLanguage(Base):
    __tablename__ = "repository_languages"

    repository_id: Mapped[int] = mapped_column(
        ForeignKey("repositories.id", ondelete="CASCADE"), primary_key=True
    )
    language: Mapped[str] = mapped_column(String(100), primary_key=True)
    # Bytes of code, as GitHub's linguist counts them. BigInteger: monorepos pass 2 GiB.
    bytes: Mapped[int] = mapped_column(BigInteger)


class RepositoryContributor(Base):
    __tablename__ = "repository_contributors"

    repository_id: Mapped[int] = mapped_column(
        ForeignKey("repositories.id", ondelete="CASCADE"), primary_key=True
    )
    #: GitHub's rank, 1-based, in response order. The ordering is what is reported.
    position: Mapped[int] = mapped_column(Integer, primary_key=True)
    #: Null for an anonymous entry: a commit email GitHub could not match to an account.
    actor_id: Mapped[int | None] = mapped_column(
        ForeignKey("github_actors.id", ondelete="SET NULL"), default=None
    )
    anonymous_name: Mapped[str | None] = mapped_column(String(255), default=None)
    #: Stored for bot detection only. Never returned by the API.
    anonymous_email: Mapped[str | None] = mapped_column(String(320), default=None)
    contributions: Mapped[int] = mapped_column(Integer)


class RepositorySnapshotStatus(Base):
    __tablename__ = "repository_snapshot_status"
    __table_args__ = (
        CheckConstraint("resource IN ('languages', 'contributors')", name="resource"),
        CheckConstraint(
            "unavailable_reason IS NULL OR unavailable_reason IN "
            "('empty_repository', 'too_large', 'none_detected')",
            name="reason",
        ),
    )

    repository_id: Mapped[int] = mapped_column(
        ForeignKey("repositories.id", ondelete="CASCADE"), primary_key=True
    )
    resource: Mapped[str] = mapped_column(String(20), primary_key=True)
    unavailable_reason: Mapped[str | None] = mapped_column(String(30), default=None)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

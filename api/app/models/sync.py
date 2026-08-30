"""Sync bookkeeping: what ran, and how far each resource has been read.

Statuses and triggers are plain strings with a CHECK constraint rather than a
Postgres enum type. Adding a value to a native enum in Alembic is awkward enough
that people avoid doing it, which is how a status set ends up wrong; altering a
CHECK constraint is one obvious line.
"""

from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

SYNC_STATUSES = ("running", "succeeded", "failed")
SYNC_TRIGGERS = ("manual", "scheduled", "initial")

# One cursor row per (repository, resource).
SYNC_RESOURCES = ("pull_requests", "issues", "commits", "repository")


class SyncRun(Base):
    __tablename__ = "sync_runs"
    __table_args__ = (
        CheckConstraint("status IN ('running', 'succeeded', 'failed')", name="sync_runs_status"),
        CheckConstraint("trigger IN ('manual', 'scheduled', 'initial')", name="sync_runs_trigger"),
        Index("ix_sync_runs_repository_id_started_at", "repository_id", "started_at"),
    )

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    repository_id: Mapped[int] = mapped_column(ForeignKey("repositories.id", ondelete="CASCADE"))

    trigger: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), default="running")

    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)

    # Full text, not a truncated summary: the failures worth debugging are the
    # ones with a stack trace, and a column that cuts them off is a column that
    # makes us reproduce the bug to read the error.
    error: Mapped[str | None] = mapped_column(Text, default=None)

    # Counts, budget spent, cache hit rate, and whether a page cap truncated the
    # run. This is what the demo shows to prove the second sync was nearly free,
    # so it must record enough to be checked rather than asserted.
    stats_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")


class SyncCursor(Base):
    """How far a resource has been read, per repository.

    `watermark_at` advances **only when a run succeeds**. A failed run leaving it
    advanced would silently skip everything between the last success and the
    failure, and nothing would ever go back for it.
    """

    __tablename__ = "sync_cursors"
    __table_args__ = (
        CheckConstraint(
            "resource IN ('pull_requests', 'issues', 'commits', 'repository')",
            name="sync_cursors_resource",
        ),
    )

    repository_id: Mapped[int] = mapped_column(
        ForeignKey("repositories.id", ondelete="CASCADE"), primary_key=True
    )
    resource: Mapped[str] = mapped_column(String(20), primary_key=True)

    # Null means never synced, which is different from synced and found nothing.
    watermark_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    # GraphQL endCursor, so a run interrupted mid-repository can resume rather
    # than restart.
    cursor: Mapped[str | None] = mapped_column(String(255), default=None)

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

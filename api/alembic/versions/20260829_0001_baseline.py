"""Baseline.

Deliberately empty. This revision creates the ``alembic_version`` table and
establishes the head of the migration chain, so that every table added from
Phase 2 onward arrives as a reviewable diff on top of a known starting point.

Application tables are not defined here. They are written in the same revision as
the ingestion code that populates them, once we have seen the shape of the actual
GitHub payloads rather than guessing at column types in advance.

Revision ID: 0001_baseline
Revises:
Create Date: 2026-08-29
"""

from collections.abc import Sequence

revision: str = "0001_baseline"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass

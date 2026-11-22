"""Repository overview: summary columns, languages, contributors.

Also empties etag_cache, once. A repository synced before this revision has its
/repos ETag stored; the next sync would get 304 and the new summary columns would
stay null until the repository happened to change. Every other cached ETag goes
too -- the cost is one unconditional read per resource on the next sync, and the
watermarks keep those reads incremental.

Revision ID: 0004_repository_overview
Revises: 0003_ingestion_tables
Create Date: 2026-10-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004_repository_overview"
down_revision: str | None = "0003_ingestion_tables"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _columns() -> list[sa.Column]:
    # Built per call: a Column can attach to only one table, and Column.copy() is deprecated.
    return [
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("homepage", sa.String(length=1024), nullable=True),
        sa.Column("stars", sa.Integer(), nullable=True),
        sa.Column("forks", sa.Integer(), nullable=True),
        sa.Column("watchers", sa.Integer(), nullable=True),
        sa.Column("open_issues_and_prs", sa.Integer(), nullable=True),
        sa.Column("license_spdx", sa.String(length=100), nullable=True),
        sa.Column(
            "topics", postgresql.ARRAY(sa.String(length=100)), server_default="{}", nullable=False
        ),
        sa.Column("archived", sa.Boolean(), nullable=True),
        sa.Column("primary_language", sa.String(length=100), nullable=True),
        sa.Column("github_created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("pushed_at", sa.DateTime(timezone=True), nullable=True),
    ]


def upgrade() -> None:
    for column in _columns():
        op.add_column("repositories", column)

    op.create_table(
        "repository_languages",
        sa.Column("repository_id", sa.Integer(), nullable=False),
        sa.Column("language", sa.String(length=100), nullable=False),
        sa.Column("bytes", sa.BigInteger(), nullable=False),
        sa.ForeignKeyConstraint(
            ["repository_id"],
            ["repositories.id"],
            name=op.f("fk_repository_languages_repository_id_repositories"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("repository_id", "language", name=op.f("pk_repository_languages")),
    )
    op.create_table(
        "repository_contributors",
        sa.Column("repository_id", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("actor_id", sa.Integer(), nullable=True),
        sa.Column("anonymous_name", sa.String(length=255), nullable=True),
        sa.Column("anonymous_email", sa.String(length=320), nullable=True),
        sa.Column("contributions", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["repository_id"],
            ["repositories.id"],
            name=op.f("fk_repository_contributors_repository_id_repositories"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["actor_id"],
            ["github_actors.id"],
            name=op.f("fk_repository_contributors_actor_id_github_actors"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint(
            "repository_id", "position", name=op.f("pk_repository_contributors")
        ),
    )
    op.create_table(
        "repository_snapshot_status",
        sa.Column("repository_id", sa.Integer(), nullable=False),
        sa.Column("resource", sa.String(length=20), nullable=False),
        sa.Column("unavailable_reason", sa.String(length=30), nullable=True),
        sa.Column(
            "fetched_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "resource IN ('languages', 'contributors')",
            name=op.f("ck_repository_snapshot_status_resource"),
        ),
        sa.CheckConstraint(
            "unavailable_reason IS NULL OR unavailable_reason IN "
            "('empty_repository', 'too_large', 'none_detected')",
            name=op.f("ck_repository_snapshot_status_reason"),
        ),
        sa.ForeignKeyConstraint(
            ["repository_id"],
            ["repositories.id"],
            name=op.f("fk_repository_snapshot_status_repository_id_repositories"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "repository_id", "resource", name=op.f("pk_repository_snapshot_status")
        ),
    )

    op.execute("DELETE FROM etag_cache")


def downgrade() -> None:
    op.drop_table("repository_snapshot_status")
    op.drop_table("repository_contributors")
    op.drop_table("repository_languages")
    for column in reversed(_columns()):
        op.drop_column("repositories", column.name)

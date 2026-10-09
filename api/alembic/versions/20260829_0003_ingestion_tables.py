"""Ingestion tables.

Ten tables and every index they need, in one revision.

repositories       what we sync, keyed on node ID because owner/name both change
sync_runs          one row per run: status, counts, budget spent, cache hit rate
sync_cursors       how far each resource has been read; advances only on success
repository_access  cached authorization, short TTL
etag_cache         stored ETags, keyed per repository rather than per URL
pull_requests      no derived columns; first_review_at is computed in Phase 3
reviews            submitted reviews
review_requests    request and withdrawal events, which are their own facts
issues             pull requests filtered out during ingestion
commits            (repository_id, sha) primary key, because forks share history

Every time-series table is indexed on (repository_id, created_at) as the brief
requires, and the two incrementally synced ones additionally on
(repository_id, github_updated_at), which is the column the watermark reads.

Revision ID: 0003_ingestion_tables
Revises: 0002_auth_tables
Create Date: 2026-08-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003_ingestion_tables"
down_revision: str | None = "0002_auth_tables"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "repositories",
        sa.Column("id", sa.Integer(), sa.Identity(always=False), nullable=False),
        sa.Column("github_node_id", sa.String(length=255), nullable=False),
        sa.Column("owner", sa.String(length=255), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("default_branch", sa.String(length=255), nullable=False),
        sa.Column("is_private", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("added_by_user_id", sa.Integer(), nullable=True),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["added_by_user_id"],
            ["users.id"],
            name=op.f("fk_repositories_added_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_repositories")),
    )
    op.create_index(
        op.f("ix_repositories_github_node_id"), "repositories", ["github_node_id"], unique=True
    )
    op.create_index("ix_repositories_owner_name", "repositories", ["owner", "name"], unique=False)
    op.create_table(
        "commits",
        sa.Column("repository_id", sa.Integer(), nullable=False),
        sa.Column("sha", sa.String(length=40), nullable=False),
        sa.Column("author_id", sa.Integer(), nullable=True),
        sa.Column("author_email", sa.String(length=320), nullable=True),
        sa.Column("author_name", sa.String(length=255), nullable=True),
        sa.Column("authored_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("committed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("is_merge", sa.Boolean(), server_default="false", nullable=False),
        sa.ForeignKeyConstraint(
            ["author_id"],
            ["github_actors.id"],
            name=op.f("fk_commits_author_id_github_actors"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["repository_id"],
            ["repositories.id"],
            name=op.f("fk_commits_repository_id_repositories"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("repository_id", "sha", name=op.f("pk_commits")),
    )
    op.create_index(
        "ix_commits_repository_id_authored_at",
        "commits",
        ["repository_id", "authored_at"],
        unique=False,
    )
    op.create_table(
        "etag_cache",
        sa.Column("repository_id", sa.Integer(), nullable=False),
        sa.Column("url_hash", sa.String(length=64), nullable=False),
        sa.Column("etag", sa.String(length=255), nullable=False),
        sa.Column(
            "last_fetched_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["repository_id"],
            ["repositories.id"],
            name=op.f("fk_etag_cache_repository_id_repositories"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("repository_id", "url_hash", name=op.f("pk_etag_cache")),
    )
    op.create_table(
        "issues",
        sa.Column("id", sa.Integer(), sa.Identity(always=False), nullable=False),
        sa.Column("github_node_id", sa.String(length=255), nullable=False),
        sa.Column("repository_id", sa.Integer(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("author_id", sa.Integer(), nullable=True),
        sa.Column("state", sa.String(length=20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_reason", sa.String(length=30), nullable=True),
        sa.Column("github_updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["author_id"],
            ["github_actors.id"],
            name=op.f("fk_issues_author_id_github_actors"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["repository_id"],
            ["repositories.id"],
            name=op.f("fk_issues_repository_id_repositories"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_issues")),
        sa.UniqueConstraint("repository_id", "number", name="uq_issues_repo_number"),
    )
    op.create_index(op.f("ix_issues_github_node_id"), "issues", ["github_node_id"], unique=True)
    op.create_index(
        "ix_issues_repository_id_created_at",
        "issues",
        ["repository_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_issues_repository_id_github_updated_at",
        "issues",
        ["repository_id", "github_updated_at"],
        unique=False,
    )
    op.create_table(
        "pull_requests",
        sa.Column("id", sa.Integer(), sa.Identity(always=False), nullable=False),
        sa.Column("github_node_id", sa.String(length=255), nullable=False),
        sa.Column("repository_id", sa.Integer(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("author_id", sa.Integer(), nullable=True),
        sa.Column("state", sa.String(length=20), nullable=False),
        sa.Column("is_draft", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ready_for_review_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("merged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("github_updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("additions", sa.Integer(), nullable=True),
        sa.Column("deletions", sa.Integer(), nullable=True),
        sa.Column("changed_files", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(
            ["author_id"],
            ["github_actors.id"],
            name=op.f("fk_pull_requests_author_id_github_actors"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["repository_id"],
            ["repositories.id"],
            name=op.f("fk_pull_requests_repository_id_repositories"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pull_requests")),
        sa.UniqueConstraint("repository_id", "number", name="uq_pull_requests_repo_number"),
    )
    op.create_index(
        op.f("ix_pull_requests_github_node_id"), "pull_requests", ["github_node_id"], unique=True
    )
    op.create_index(
        "ix_pull_requests_repository_id_created_at",
        "pull_requests",
        ["repository_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_pull_requests_repository_id_github_updated_at",
        "pull_requests",
        ["repository_id", "github_updated_at"],
        unique=False,
    )
    op.create_table(
        "repository_access",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("repository_id", sa.Integer(), nullable=False),
        sa.Column("has_access", sa.Boolean(), nullable=False),
        sa.Column(
            "verified_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["repository_id"],
            ["repositories.id"],
            name=op.f("fk_repository_access_repository_id_repositories"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_repository_access_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", "repository_id", name=op.f("pk_repository_access")),
    )
    op.create_index(
        op.f("ix_repository_access_verified_at"), "repository_access", ["verified_at"], unique=False
    )
    op.create_table(
        "sync_cursors",
        sa.Column("repository_id", sa.Integer(), nullable=False),
        sa.Column("resource", sa.String(length=20), nullable=False),
        sa.Column("watermark_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cursor", sa.String(length=255), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "resource IN ('pull_requests', 'issues', 'commits', 'repository')",
            name=op.f("ck_sync_cursors_sync_cursors_resource"),
        ),
        sa.ForeignKeyConstraint(
            ["repository_id"],
            ["repositories.id"],
            name=op.f("fk_sync_cursors_repository_id_repositories"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("repository_id", "resource", name=op.f("pk_sync_cursors")),
    )
    op.create_table(
        "sync_runs",
        sa.Column("id", sa.Integer(), sa.Identity(always=False), nullable=False),
        sa.Column("repository_id", sa.Integer(), nullable=False),
        sa.Column("trigger", sa.String(length=20), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column(
            "stats_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="{}",
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('running', 'succeeded', 'failed')",
            name=op.f("ck_sync_runs_sync_runs_status"),
        ),
        sa.CheckConstraint(
            "trigger IN ('manual', 'scheduled', 'initial')",
            name=op.f("ck_sync_runs_sync_runs_trigger"),
        ),
        sa.ForeignKeyConstraint(
            ["repository_id"],
            ["repositories.id"],
            name=op.f("fk_sync_runs_repository_id_repositories"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sync_runs")),
    )
    op.create_index(
        "ix_sync_runs_repository_id_started_at",
        "sync_runs",
        ["repository_id", "started_at"],
        unique=False,
    )
    op.create_table(
        "review_requests",
        sa.Column("id", sa.Integer(), sa.Identity(always=False), nullable=False),
        sa.Column("github_node_id", sa.String(length=255), nullable=False),
        sa.Column("pull_request_id", sa.Integer(), nullable=False),
        sa.Column("reviewer_id", sa.Integer(), nullable=True),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["pull_request_id"],
            ["pull_requests.id"],
            name=op.f("fk_review_requests_pull_request_id_pull_requests"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["reviewer_id"],
            ["github_actors.id"],
            name=op.f("fk_review_requests_reviewer_id_github_actors"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_review_requests")),
    )
    op.create_index(
        op.f("ix_review_requests_github_node_id"),
        "review_requests",
        ["github_node_id"],
        unique=True,
    )
    op.create_index(
        "ix_review_requests_pull_request_id_requested_at",
        "review_requests",
        ["pull_request_id", "requested_at"],
        unique=False,
    )
    op.create_table(
        "reviews",
        sa.Column("id", sa.Integer(), sa.Identity(always=False), nullable=False),
        sa.Column("github_node_id", sa.String(length=255), nullable=False),
        sa.Column("pull_request_id", sa.Integer(), nullable=False),
        sa.Column("reviewer_id", sa.Integer(), nullable=True),
        sa.Column("state", sa.String(length=20), nullable=False),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["pull_request_id"],
            ["pull_requests.id"],
            name=op.f("fk_reviews_pull_request_id_pull_requests"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["reviewer_id"],
            ["github_actors.id"],
            name=op.f("fk_reviews_reviewer_id_github_actors"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_reviews")),
    )
    op.create_index(op.f("ix_reviews_github_node_id"), "reviews", ["github_node_id"], unique=True)
    op.create_index(
        "ix_reviews_pull_request_id_submitted_at",
        "reviews",
        ["pull_request_id", "submitted_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_reviews_pull_request_id_submitted_at", table_name="reviews")
    op.drop_index(op.f("ix_reviews_github_node_id"), table_name="reviews")
    op.drop_table("reviews")
    op.drop_index("ix_review_requests_pull_request_id_requested_at", table_name="review_requests")
    op.drop_index(op.f("ix_review_requests_github_node_id"), table_name="review_requests")
    op.drop_table("review_requests")
    op.drop_index("ix_sync_runs_repository_id_started_at", table_name="sync_runs")
    op.drop_table("sync_runs")
    op.drop_table("sync_cursors")
    op.drop_index(op.f("ix_repository_access_verified_at"), table_name="repository_access")
    op.drop_table("repository_access")
    op.drop_index("ix_pull_requests_repository_id_github_updated_at", table_name="pull_requests")
    op.drop_index("ix_pull_requests_repository_id_created_at", table_name="pull_requests")
    op.drop_index(op.f("ix_pull_requests_github_node_id"), table_name="pull_requests")
    op.drop_table("pull_requests")
    op.drop_index("ix_issues_repository_id_github_updated_at", table_name="issues")
    op.drop_index("ix_issues_repository_id_created_at", table_name="issues")
    op.drop_index(op.f("ix_issues_github_node_id"), table_name="issues")
    op.drop_table("issues")
    op.drop_table("etag_cache")
    op.drop_index("ix_commits_repository_id_authored_at", table_name="commits")
    op.drop_table("commits")
    op.drop_index("ix_repositories_owner_name", table_name="repositories")
    op.drop_index(op.f("ix_repositories_github_node_id"), table_name="repositories")
    op.drop_table("repositories")

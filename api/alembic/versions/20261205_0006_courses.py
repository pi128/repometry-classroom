"""Classes: named lists of repositories an instructor follows together.

Revision ID: 0006_courses
Revises: 0005_token_refresh
Create Date: 2026-12-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_courses"
down_revision: str | None = "0005_token_refresh"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "courses",
        sa.Column("id", sa.Integer(), sa.Identity(), primary_key=True),
        sa.Column(
            "user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_courses_user_id", "courses", ["user_id"])
    op.create_table(
        "course_repositories",
        sa.Column(
            "course_id",
            sa.Integer(),
            sa.ForeignKey("courses.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "repository_id",
            sa.Integer(),
            sa.ForeignKey("repositories.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("label", sa.String(200), nullable=True),
        sa.Column(
            "added_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index(
        "ix_course_repositories_repository_id", "course_repositories", ["repository_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_course_repositories_repository_id", table_name="course_repositories")
    op.drop_table("course_repositories")
    op.drop_index("ix_courses_user_id", table_name="courses")
    op.drop_table("courses")

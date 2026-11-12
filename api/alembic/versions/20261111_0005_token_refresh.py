"""Keep GitHub's refresh token so an expiring access token can be renewed.

With expiring tokens on, the OAuth App's access token lasts eight hours. Without
the refresh token every scheduled sync after that failed with a 401 until the
user signed in again.

Revision ID: 0005_token_refresh
Revises: 0004_repository_overview
Create Date: 2026-11-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005_token_refresh"
down_revision: str | None = "0004_repository_overview"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("refresh_token_encrypted", sa.LargeBinary(), nullable=True))
    op.add_column(
        "users",
        sa.Column("access_token_expires_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("users", "access_token_expires_at")
    op.drop_column("users", "refresh_token_encrypted")

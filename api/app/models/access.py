"""Whether a user may see a repository, cached with a short TTL.

Every v1 repository is public, so this check almost always says yes and looks
close to pointless. It is not quite: a repository that is deleted, or turned
private, after we synced it starts failing here, and the dashboard stops serving
rows the requester can no longer see on GitHub.

Its larger purpose is to be the seam that makes private repositories safe later.
Retrofitting an authorization check after the query layer exists means finding
every endpoint that reads repository data; having it from the start means there
is one place.
"""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class RepositoryAccess(Base):
    __tablename__ = "repository_access"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    repository_id: Mapped[int] = mapped_column(
        ForeignKey("repositories.id", ondelete="CASCADE"), primary_key=True
    )

    has_access: Mapped[bool] = mapped_column(Boolean)
    # Indexed so the TTL sweep and the "is this stale?" check are both cheap.
    verified_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )

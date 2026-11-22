"""Stored ETags, so a repeated REST request costs nothing.

Measured, not assumed: a conditional request that returns 304 spends **zero** of
the hourly REST budget and returns an empty body, including on page 2 of a
paginated list. See `docs/github-api-findings.md` section 1.

The primary key is `(repository_id, url_hash)`, not `url_hash` alone. A bare URL
key would be shared across every user, and a 304 means "the copy you already have
is current" -- where the copy we already have is a set of database rows. Scoping
the cache to a repository means it can never answer on behalf of a requester who
was not entitled to those rows in the first place.

One rule this table exists to support, which the spike found the hard way: a 200
returns a **weak** ETag and the 304 for the same resource returns the **strong**
form of the same hash. They differ by a `W/` prefix while nothing has changed, so
nothing may compare a stored ETag to a returned one to decide whether a resource
moved. The status code is the answer.
"""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class EtagCache(Base):
    __tablename__ = "etag_cache"

    repository_id: Mapped[int] = mapped_column(
        ForeignKey("repositories.id", ondelete="CASCADE"), primary_key=True
    )
    # SHA-256 of the full request URL including query string, because page 2 of a
    # list has its own ETag and caching it under the same key as page 1 would
    # make every page after the first a cache miss forever.
    url_hash: Mapped[str] = mapped_column(String(64), primary_key=True)

    etag: Mapped[str] = mapped_column(String(255))
    last_fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

"""Stored ETags, so a repeated REST request costs nothing.

Measured rather than assumed: a conditional request that comes back 304 spends
**zero** of the hourly REST budget and returns an empty body, on page two of a
list as well as page one. `docs/github-api-findings.md` section 1.

The cache key is the full request URL including its query string, hashed. Query
parameters are sorted first so that the same logical request produces the same
key however the caller happened to order them -- otherwise every call site would
have to agree on parameter order, and one that did not would simply never hit the
cache and nobody would notice.

`page` is deliberately part of the key: page two of a list has its own ETag, and
filing it under page one's key would make every page after the first a permanent
miss.
"""

from collections.abc import Mapping
from typing import Any, Protocol
from urllib.parse import urlencode

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import func

from app.crypto import hash_secret
from app.models import EtagCache


def url_cache_key(url: str, params: Mapping[str, Any] | None = None) -> str:
    """A stable digest for one request URL."""
    if params:
        query = urlencode(sorted((str(k), str(v)) for k, v in params.items()))
        url = f"{url}?{query}"
    return hash_secret(url)


class EtagStoreLike(Protocol):
    """What the fetcher needs from a cache."""

    async def get(self, url_hash: str) -> str | None: ...
    async def remember(self, url_hash: str, etag: str) -> None: ...
    async def touch(self, url_hash: str) -> None: ...


class NullEtagStore:
    """Caches nothing.

    For the one lookup that happens before a repository row exists -- checking
    that `owner/name` is real before adding it. There is nothing to scope a cache
    entry to at that point, and inventing a repository id to hang it off would
    write a row that violates its own foreign key.
    """

    async def get(self, url_hash: str) -> str | None:
        return None

    async def remember(self, url_hash: str, etag: str) -> None:
        return None

    async def touch(self, url_hash: str) -> None:
        return None


class EtagStore:
    """The ETag cache, scoped to a repository.

    Scoped rather than global because a 304 means "the copy you already have is
    current", and the copy we have is a set of database rows. A cache shared
    across every user could answer on behalf of a requester who was never
    entitled to those rows.
    """

    def __init__(self, session: AsyncSession, repository_id: int) -> None:
        self._session = session
        self._repository_id = repository_id

    async def get(self, url_hash: str) -> str | None:
        etag: str | None = await self._session.scalar(
            select(EtagCache.etag).where(
                EtagCache.repository_id == self._repository_id,
                EtagCache.url_hash == url_hash,
            )
        )
        return etag

    async def remember(self, url_hash: str, etag: str) -> None:
        """Store the ETag from a 200, replacing any previous one."""
        await self._session.execute(
            insert(EtagCache)
            .values(repository_id=self._repository_id, url_hash=url_hash, etag=etag)
            .on_conflict_do_update(
                index_elements=[EtagCache.repository_id, EtagCache.url_hash],
                set_={"etag": etag, "last_fetched_at": func.now()},
            )
        )

    async def touch(self, url_hash: str) -> None:
        """Record that a 304 confirmed the stored ETag, without replacing it.

        A 200 returns a weak ETag and the 304 for the same resource returns the
        strong form of the same hash. Both are accepted on a later request, so
        overwriting would be harmless -- but keeping the stored value stable means
        the column does not flip between forms for no reason, and it removes any
        temptation to compare the two.
        """
        await self._session.execute(
            update(EtagCache)
            .where(
                EtagCache.repository_id == self._repository_id,
                EtagCache.url_hash == url_hash,
            )
            .values(last_fetched_at=func.now())
        )

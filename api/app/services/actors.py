"""Reading and writing GitHub identities.

The upsert here is the pattern every sync uses: key on GitHub's node ID, insert
or update in one statement, so running the same sync twice produces the same rows
rather than twice as many.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import GithubActor


@dataclass(frozen=True)
class ActorFacts:
    node_id: str
    login: str
    avatar_url: str | None
    is_bot: bool


def parse_actor(payload: dict[str, Any] | None) -> ActorFacts | None:
    """Read an `Actor` from a GraphQL response, or None.

    Null is a real answer: GitHub reports no author for a deleted account, and
    those pull requests are still part of the repository's history. It also
    returns actors with no `id` for a few types we do not model, and those are
    treated the same way -- absent rather than invented.
    """
    if not payload or not payload.get("id") or not payload.get("login"):
        return None
    return ActorFacts(
        node_id=str(payload["id"]),
        login=str(payload["login"]),
        avatar_url=payload.get("avatarUrl"),
        is_bot=payload.get("__typename") == "Bot",
    )


async def upsert_actor(
    session: AsyncSession,
    *,
    node_id: str,
    login: str,
    avatar_url: str | None,
    is_bot: bool = False,
) -> GithubActor:
    """Insert an actor, or update the one already stored under this node ID."""
    statement = (
        insert(GithubActor)
        .values(github_node_id=node_id, login=login, avatar_url=avatar_url, is_bot=is_bot)
        .on_conflict_do_update(
            index_elements=[GithubActor.github_node_id],
            set_={"login": login, "avatar_url": avatar_url, "is_bot": is_bot},
        )
        .returning(GithubActor.id)
    )
    actor_id = await session.scalar(statement)

    # populate_existing, because an actor already loaded in this session would
    # otherwise be returned with the login it had before the update.
    actor = await session.get(GithubActor, actor_id, populate_existing=True)
    if actor is None:  # pragma: no cover - the row was written a statement ago
        raise RuntimeError(f"upserted actor {actor_id} could not be read back")
    return actor


async def upsert_actors(session: AsyncSession, actors: Iterable[ActorFacts]) -> dict[str, int]:
    """Upsert many identities at once, returning node ID -> row ID.

    One statement per page rather than one per person. A page of a hundred pull
    requests names the same reviewers over and over, and issuing a round trip for
    each mention is most of the time a sync spends not waiting on GitHub.
    """
    # Sorted, so every transaction locks `github_actors` rows in the same order.
    # Two repositories syncing at once name many of the same people; in whatever
    # order each page happened to list them, they deadlocked.
    unique = {actor.node_id: actor for actor in sorted(actors, key=lambda a: a.node_id)}
    if not unique:
        return {}

    await session.execute(
        insert(GithubActor)
        .values(
            [
                {
                    "github_node_id": a.node_id,
                    "login": a.login,
                    "avatar_url": a.avatar_url,
                    "is_bot": a.is_bot,
                }
                for a in unique.values()
            ]
        )
        .on_conflict_do_update(
            index_elements=[GithubActor.github_node_id],
            set_={
                "login": insert(GithubActor).excluded.login,
                "avatar_url": insert(GithubActor).excluded.avatar_url,
                "is_bot": insert(GithubActor).excluded.is_bot,
            },
        )
    )

    rows = await session.execute(
        select(GithubActor.github_node_id, GithubActor.id).where(
            GithubActor.github_node_id.in_(unique.keys())
        )
    )
    return dict(rows.all())  # type: ignore[arg-type]

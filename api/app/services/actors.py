"""Reading and writing GitHub identities.

The upsert here is the pattern every Phase 2 sync will use: key on GitHub's node
ID, insert or update in a single statement, so running the same sync twice
produces the same rows rather than twice as many.
"""

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import GithubActor


async def upsert_actor(
    session: AsyncSession,
    *,
    node_id: str,
    login: str,
    avatar_url: str | None,
    is_bot: bool = False,
) -> GithubActor:
    """Insert an actor, or update the one already stored under this node ID.

    A single `INSERT ... ON CONFLICT DO UPDATE` rather than a read followed by a
    write, so two concurrent syncs touching the same person cannot race into a
    duplicate or an integrity error.
    """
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

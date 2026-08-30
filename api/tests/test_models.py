"""What the schema guarantees.

These tests assert constraints, not code. Each one describes a way the data could
go wrong that the database itself must prevent, because by Phase 2 there will be
several code paths writing these tables and "we always remember to check first" is
not a guarantee.
"""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import GithubActor, OAuthState, User, UserSession


async def make_actor(session: AsyncSession, node_id: str, login: str) -> GithubActor:
    actor = GithubActor(github_node_id=node_id, login=login)
    session.add(actor)
    await session.flush()
    return actor


async def make_user(session: AsyncSession, actor: GithubActor) -> User:
    user = User(github_actor_id=actor.id, access_token_encrypted=b"ciphertext")
    session.add(user)
    await session.flush()
    return user


async def test_actor_node_id_is_unique(db_session: AsyncSession) -> None:
    """One row per GitHub identity.

    Every upsert in Phase 2 keys on the node ID. If duplicates were possible, the
    same person would accumulate a second row every time we synced.
    """
    await make_actor(db_session, "MDQ6VXNlcjE=", "octocat")
    db_session.add(GithubActor(github_node_id="MDQ6VXNlcjE=", login="octocat-renamed"))
    with pytest.raises(IntegrityError):
        await db_session.flush()


async def test_a_login_may_be_reused_by_a_different_identity(
    db_session: AsyncSession,
) -> None:
    """Logins are not unique, and must not be.

    GitHub releases a login when an account is deleted, so two different node IDs
    can legitimately carry the same login at different points in a repository's
    history. A unique index on login would reject real data.
    """
    await make_actor(db_session, "NODE_A", "ghost")
    await make_actor(db_session, "NODE_B", "ghost")
    logins = await db_session.scalars(select(GithubActor.login).where(GithubActor.login == "ghost"))
    assert len(list(logins)) == 2


async def test_one_user_per_actor(db_session: AsyncSession) -> None:
    """Signing in twice must not create a second account."""
    actor = await make_actor(db_session, "NODE_C", "octocat")
    await make_user(db_session, actor)
    db_session.add(User(github_actor_id=actor.id, access_token_encrypted=b"other"))
    with pytest.raises(IntegrityError):
        await db_session.flush()


async def test_token_may_be_cleared_without_deleting_the_user(
    db_session: AsyncSession,
) -> None:
    """The revocation path: drop the token, keep the person.

    If this column were NOT NULL, handling a revoked token would mean deleting the
    user row and losing the identity they are linked to.
    """
    actor = await make_actor(db_session, "NODE_D", "octocat")
    user = await make_user(db_session, actor)
    user.access_token_encrypted = None
    await db_session.flush()
    assert user.id is not None
    assert user.access_token_encrypted is None


async def test_deleting_a_user_deletes_their_sessions(db_session: AsyncSession) -> None:
    """No session may outlive the account it belongs to."""
    actor = await make_actor(db_session, "NODE_E", "octocat")
    user = await make_user(db_session, actor)
    db_session.add(
        UserSession(
            session_token_hash="a" * 64,
            user_id=user.id,
            expires_at=datetime.now(UTC) + timedelta(days=7),
        )
    )
    await db_session.flush()

    await db_session.execute(text("DELETE FROM users WHERE id = :id"), {"id": user.id})
    remaining = await db_session.scalar(
        text("SELECT count(*) FROM sessions WHERE user_id = :id"), {"id": user.id}
    )
    assert remaining == 0


async def test_actor_cannot_be_deleted_while_a_user_points_at_it(
    db_session: AsyncSession,
) -> None:
    """RESTRICT, not CASCADE.

    Deleting an actor that someone signed in as should fail loudly rather than
    silently removing their account.
    """
    actor = await make_actor(db_session, "NODE_F", "octocat")
    await make_user(db_session, actor)
    with pytest.raises(IntegrityError):
        await db_session.execute(text("DELETE FROM github_actors WHERE id = :id"), {"id": actor.id})
        await db_session.flush()


async def test_session_token_hash_is_unique(db_session: AsyncSession) -> None:
    actor = await make_actor(db_session, "NODE_G", "octocat")
    user = await make_user(db_session, actor)
    expires = datetime.now(UTC) + timedelta(days=7)
    db_session.add(UserSession(session_token_hash="b" * 64, user_id=user.id, expires_at=expires))
    await db_session.flush()
    db_session.add(UserSession(session_token_hash="b" * 64, user_id=user.id, expires_at=expires))
    with pytest.raises(IntegrityError):
        await db_session.flush()


async def test_oauth_state_hash_is_unique(db_session: AsyncSession) -> None:
    """A state is single-use; the unique index is the backstop if the delete races."""
    expires = datetime.now(UTC) + timedelta(minutes=10)
    db_session.add(OAuthState(state_hash="c" * 64, txn_hash="d" * 64, expires_at=expires))
    await db_session.flush()
    db_session.add(OAuthState(state_hash="c" * 64, txn_hash="e" * 64, expires_at=expires))
    with pytest.raises(IntegrityError):
        await db_session.flush()


async def test_timestamps_are_timezone_aware(db_session: AsyncSession) -> None:
    """Naive timestamps are how a cycle-time metric quietly gains or loses hours."""
    actor = await make_actor(db_session, "NODE_H", "octocat")
    await db_session.refresh(actor)
    assert actor.created_at.tzinfo is not None
    assert actor.updated_at.tzinfo is not None


@pytest.mark.parametrize(
    ("table", "index"),
    [
        ("github_actors", "ix_github_actors_github_node_id"),
        ("github_actors", "ix_github_actors_login"),
        ("sessions", "ix_sessions_session_token_hash"),
        ("sessions", "ix_sessions_user_id"),
        ("sessions", "ix_sessions_expires_at"),
        ("oauth_states", "ix_oauth_states_state_hash"),
        ("oauth_states", "ix_oauth_states_expires_at"),
    ],
)
async def test_expected_index_exists(db_session: AsyncSession, table: str, index: str) -> None:
    """Indexes ship in the same revision as their tables.

    Each of these backs a lookup on a request path: authenticating a cookie,
    consuming an OAuth state, invalidating every session for a user, and sweeping
    expired rows.
    """
    found = await db_session.scalar(
        text("SELECT 1 FROM pg_indexes WHERE tablename = :t AND indexname = :i"),
        {"t": table, "i": index},
    )
    assert found == 1, f"{index} is missing from {table}"

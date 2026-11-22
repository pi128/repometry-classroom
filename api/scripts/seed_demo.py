"""Seed the local database from the recorded fixture, and open a session.

    cd api && uv run python scripts/seed_demo.py

This is the demo path the brief asks for in Phase 5, arriving early because it is
useful now: it renders the whole application with real data and **no network at
all**. The data is the recorded slice of pydantic/pydantic, and it goes in through
the real ingestion code -- the same parsers, upserts, and cursor handling a live
sync uses -- rather than being inserted as rows. If ingestion is wrong, this is
wrong in the same way, which is the point.

It prints a session token to paste into the browser. That is a local convenience
and not an endpoint: there is no dev-login route, and nothing here ships.

**This script empties every table before seeding.** It refuses to run unless the
database name looks disposable, because "seed the demo data" and "delete
everything the team has synced" are the same command with the wrong
DATABASE_URL, and only one of them is recoverable.
"""

import asyncio
import os
import pathlib
import secrets
import sys
from datetime import UTC, datetime, timedelta

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from sqlalchemy import text

from app.crypto import encrypt_token, hash_secret
from app.db import get_sessionmaker
from app.fixture_replay import FIXTURE_PATH, ingest_bundle, load_bundle
from app.models import GithubActor, RepositoryAccess, User, UserSession

#: Substrings that mark a database as disposable. Anything else needs
#: SEED_I_KNOW_WHAT_IM_DOING=1, which is deliberately tedious to type.
DISPOSABLE = ("sp29_dev", "sp29_demo", "sp29_test")


def refuse_unless_disposable() -> None:
    from app.config import get_settings

    settings = get_settings()
    url = str(settings.database_url)
    name = url.rsplit("/", 1)[-1].split("?")[0]

    if settings.app_env == "prod":
        sys.exit("refusing to seed: APP_ENV is prod")
    if any(marker in name for marker in DISPOSABLE):
        return
    if os.environ.get("SEED_I_KNOW_WHAT_IM_DOING") == "1":
        print(f"seeding {name!r} because SEED_I_KNOW_WHAT_IM_DOING is set")
        return
    sys.exit(
        f"refusing to seed: database {name!r} does not look disposable.\n"
        f"This script DELETES every row before seeding. Expected one of "
        f"{', '.join(DISPOSABLE)}.\n"
        f"If you are certain, re-run with SEED_I_KNOW_WHAT_IM_DOING=1."
    )


async def main() -> None:
    refuse_unless_disposable()
    if not FIXTURE_PATH.exists():
        sys.exit(f"fixture missing: {FIXTURE_PATH}")
    bundle = load_bundle()

    async with get_sessionmaker()() as session:
        for table in (
            "review_requests",
            "reviews",
            "pull_requests",
            "issues",
            "commits",
            "etag_cache",
            "sync_cursors",
            "sync_runs",
            "repository_access",
            "repositories",
            "sessions",
            "users",
            "github_actors",
        ):
            await session.execute(text(f"DELETE FROM {table}"))

        actor = GithubActor(
            github_node_id="U_demo",
            login=os.environ.get("DEMO_LOGIN", "demo-user"),
            avatar_url=None,
        )
        session.add(actor)
        await session.flush()

        user = User(
            github_actor_id=actor.id,
            # Never used: nothing here talks to GitHub. Stored encrypted anyway,
            # because the column is the column.
            access_token_encrypted=encrypt_token("gho_demo_seed_not_a_real_token"),
            token_scopes="read:user",
        )
        session.add(user)
        await session.flush()

        print(f"ingesting {bundle['recorded_from']} from the recording ...")
        repository, stats = await ingest_bundle(session, bundle, added_by=user.id)
        session.add(RepositoryAccess(user_id=user.id, repository_id=repository.id, has_access=True))
        repository.last_synced_at = datetime.now(UTC)

        token = secrets.token_urlsafe(32)
        session.add(
            UserSession(
                session_token_hash=hash_secret(token),
                user_id=user.id,
                expires_at=datetime.now(UTC) + timedelta(days=7),
            )
        )
        await session.commit()

    print(
        f"  {stats.pull_requests} pull requests, {stats.reviews} reviews, "
        f"{stats.review_requests} review requests"
    )
    print(f"  {stats.issues} issues ({stats.pull_requests_skipped} pull requests filtered out)")
    print(f"  {stats.commits} commits ({stats.merges} merges)")
    print()
    print("Session cookie for the browser:")
    print(f"  sp29_session={token}")


asyncio.run(main())

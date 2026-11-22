"""One state may be claimed by only one independent PostgreSQL transaction."""

import asyncio
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.sql.dml import Delete

from app.auth.state import consume_pending_auth, create_pending_auth
from app.config import get_settings
from app.models import OAuthState
from tests.conftest import TEST_DATABASE_URL


async def test_state_claim_is_atomic(schema_at_head: None) -> None:
    engine = create_async_engine(TEST_DATABASE_URL)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as session:
        pending = await create_pending_auth(session, get_settings(), None)
        await session.commit()
    reached = 0
    barrier = asyncio.Event()

    async def rendezvous() -> None:
        nonlocal reached
        reached += 1
        if reached == 2:
            barrier.set()
        await asyncio.wait_for(barrier.wait(), timeout=5)

    class RaceSession(AsyncSession):
        async def scalar(self, statement: Any, *args: Any, **kwargs: Any) -> Any:
            # Release both contenders before an atomic claim, or after an unsafe
            # SELECT. The latter deterministically reproduces the old race.
            if isinstance(statement, Delete):
                await rendezvous()
            value = await super().scalar(statement, *args, **kwargs)
            if not isinstance(statement, Delete) and isinstance(value, OAuthState):
                await rendezvous()
            return value

    race_maker = async_sessionmaker(engine, class_=RaceSession, expire_on_commit=False)

    async def consume() -> bool:
        async with race_maker() as session:
            result = await consume_pending_auth(session, pending.state, pending.txn)
            await session.commit()
            return result is not None

    try:
        results = await asyncio.wait_for(asyncio.gather(consume(), consume()), timeout=10)
        assert sorted(results) == [False, True]
    finally:
        await engine.dispose()

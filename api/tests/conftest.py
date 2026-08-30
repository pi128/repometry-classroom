import os
from collections.abc import AsyncIterator, Iterator

import httpx
import pytest
from cryptography.fernet import Fernet
from httpx import ASGITransport
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://postgres:postgres@localhost:5432/sp29_test",
)

TEST_ENCRYPTION_KEY = Fernet.generate_key().decode()


@pytest.fixture(autouse=True)
async def _env(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[None]:
    """Give every test a deterministic environment.

    Tests must never pick up a developer's real .env, and must never reach a
    developer's real database by accident. The cached settings and engine are
    cleared on both sides so that a test changing DATABASE_URL neither inherits
    nor leaks a connection.
    """
    from app.config import get_settings
    from app.crypto import reset_fernet_cache
    from app.db import dispose_engine

    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATABASE_URL", TEST_DATABASE_URL)
    # Generated per run rather than committed, so there is no key in the
    # repository at all -- not even a test one someone might copy into .env.
    monkeypatch.setenv("TOKEN_ENCRYPTION_KEY", TEST_ENCRYPTION_KEY)
    get_settings.cache_clear()
    reset_fernet_cache()
    await dispose_engine()
    yield
    get_settings.cache_clear()
    reset_fernet_cache()
    await dispose_engine()


@pytest.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    """Drive the ASGI app in-process, without a network socket.

    We use httpx's ASGITransport rather than starlette's TestClient: TestClient
    now requires the separate httpx2 package, and pulling a second HTTP library
    into the project purely for tests would leave us mocking one stack (httpx,
    via respx) while exercising another. See ADR 0004.
    """
    from app.main import create_app

    async with httpx.AsyncClient(
        transport=ASGITransport(app=create_app()), base_url="http://test"
    ) as client:
        yield client


@pytest.fixture(scope="session")
def schema_at_head() -> Iterator[None]:
    """Migrate the test database once per test session.

    Session-scoped, so it cannot use the per-test environment fixture; it sets
    DATABASE_URL itself. Tests that deliberately move the schema (the migration
    tests) are responsible for leaving it back at head.
    """
    from alembic import command
    from alembic.config import Config

    os.environ["DATABASE_URL"] = TEST_DATABASE_URL
    command.upgrade(Config("alembic.ini"), "head")
    yield


@pytest.fixture
async def db_session(schema_at_head: None) -> AsyncIterator[AsyncSession]:
    """A session whose writes are rolled back when the test ends.

    The session joins an outer transaction that is never committed, so tests can
    call `commit()` freely and still leave the database exactly as they found it.
    Without this, tests would have to clean up after each other and the first one
    that failed would poison the rest of the run.
    """
    engine = create_async_engine(TEST_DATABASE_URL)
    async with engine.connect() as connection:
        transaction = await connection.begin()
        session = AsyncSession(
            bind=connection,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )
        try:
            yield session
        finally:
            await session.close()
            await transaction.rollback()
    await engine.dispose()

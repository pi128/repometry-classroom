import os
from collections.abc import AsyncIterator, Callable, Iterator

import httpx
import pytest
from cryptography.fernet import Fernet
from httpx import ASGITransport
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://postgres:postgres@localhost:5432/sp29_test",
)

TEST_ENCRYPTION_KEY = Fernet.generate_key().decode()

# A dotted host over https, for two separate cookie reasons:
#   - Python's cookiejar rewrites a dotless host ("test") to "test.local", so a
#     cookie stored for "test" is never matched and never sent.
#   - Outside APP_ENV=dev our cookies carry `Secure`, which a jar will not send
#     over http.
# Either one alone makes the client send no cookies at all, which would let
# every "rejected without the cookie" test pass without testing anything.
TEST_HOST = "sp29.test"
TEST_BASE_URL = f"https://{TEST_HOST}"

ClientFactory = Callable[..., httpx.AsyncClient]


@pytest.fixture(autouse=True)
async def _env(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[None]:
    """Give every test a deterministic environment.

    Tests must never pick up a developer's real .env, and must never reach a
    developer's real database by accident. The cached settings and engine are
    cleared on both sides so that a test changing DATABASE_URL neither inherits
    nor leaks a connection.
    """
    from app.auth.ratelimit import reset_rate_limits
    from app.config import get_settings
    from app.crypto import reset_fernet_cache
    from app.db import dispose_engine
    from app.github.deps import reset_budget_registry

    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATABASE_URL", TEST_DATABASE_URL)
    # Generated per run rather than committed, so there is no key in the
    # repository at all -- not even a test one someone might copy into .env.
    monkeypatch.setenv("TOKEN_ENCRYPTION_KEY", TEST_ENCRYPTION_KEY)
    monkeypatch.setenv("GITHUB_CLIENT_ID", "test-client-id")
    monkeypatch.setenv("GITHUB_CLIENT_SECRET", "test-client-secret")
    # Retries still happen in tests; they just do not sleep for real seconds.
    monkeypatch.setenv("GITHUB_RETRY_BASE_SECONDS", "0")
    monkeypatch.setenv("GITHUB_RETRY_CAP_SECONDS", "0")
    # No scheduler in tests: it would race the assertions rather than help them.
    monkeypatch.setenv("SYNC_ENABLED", "false")
    get_settings.cache_clear()
    reset_fernet_cache()
    reset_rate_limits()
    reset_budget_registry()
    await dispose_engine()
    yield
    get_settings.cache_clear()
    reset_fernet_cache()
    reset_rate_limits()
    reset_budget_registry()
    await dispose_engine()


@pytest.fixture
async def client(db_session: AsyncSession) -> AsyncIterator[httpx.AsyncClient]:
    """Drive the ASGI app in-process, without a network socket.

    We use httpx's ASGITransport rather than starlette's TestClient: TestClient
    now requires the separate httpx2 package, and pulling a second HTTP library
    into the project purely for tests would leave us mocking one stack (httpx,
    via respx) while exercising another. See ADR 0004.

    The request handler's database session is overridden with the test's, so
    anything an endpoint writes is rolled back with everything else. Without the
    override, endpoints would commit to the test database for real and each test
    would inherit the last one's rows.
    """
    from app.db import get_session
    from app.main import create_app

    app = create_app()
    app.dependency_overrides[get_session] = lambda: db_session
    # ASGITransport does not run lifespan events, so the shared HTTP client the
    # app would normally build at startup is created here instead. Without it,
    # any endpoint that talks to GitHub fails on a missing app.state.
    app.state.http = httpx.AsyncClient()
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url=TEST_BASE_URL
    ) as client:
        yield client
    await app.state.http.aclose()


@pytest.fixture
def client_factory(db_session: AsyncSession) -> ClientFactory:
    """Build a client with a chosen source address, for rate-limiter tests.

    Also rebuilds the app per call, so a test that changes APP_ENV or a limit
    sees the new settings -- the shared `client` fixture is built before the test
    body runs and cannot.
    """
    from app.db import get_session
    from app.main import create_app

    def build(host: str = "127.0.0.1") -> httpx.AsyncClient:
        app = create_app()
        app.dependency_overrides[get_session] = lambda: db_session
        app.state.http = httpx.AsyncClient()
        return httpx.AsyncClient(
            transport=ASGITransport(app=app, client=(host, 12345)),
            base_url=TEST_BASE_URL,
        )

    return build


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
async def db_bundle(
    schema_at_head: None,
) -> AsyncIterator[tuple[AsyncSession, async_sessionmaker[AsyncSession]]]:
    """One rolled-back transaction, plus a sessionmaker that joins it.

    Code that opens its own sessions needs a factory pointing at the same
    connection -- the scheduler's job function does, because it must not share one
    session across repositories. Given the real sessionmaker, its writes would
    commit for real and outlive the test.
    """
    engine = create_async_engine(TEST_DATABASE_URL)
    async with engine.connect() as connection:
        transaction = await connection.begin()
        maker = async_sessionmaker(
            bind=connection,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )
        session = maker()
        try:
            yield session, maker
        finally:
            await session.close()
            await transaction.rollback()
    await engine.dispose()


@pytest.fixture
async def db_session(
    db_bundle: tuple[AsyncSession, async_sessionmaker[AsyncSession]],
) -> AsyncSession:
    """A session whose writes are rolled back when the test ends.

    It joins an outer transaction that is never committed, so tests can call
    `commit()` freely and still leave the database exactly as they found it.
    Without this, tests would have to clean up after each other and the first one
    that failed would poison the rest of the run.
    """
    return db_bundle[0]


@pytest.fixture
def db_sessionmaker(
    db_bundle: tuple[AsyncSession, async_sessionmaker[AsyncSession]],
) -> async_sessionmaker[AsyncSession]:
    return db_bundle[1]

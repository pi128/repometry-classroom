import os
from collections.abc import AsyncIterator

import httpx
import pytest
from httpx import ASGITransport

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://postgres:postgres@localhost:5432/sp29_test",
)


@pytest.fixture(autouse=True)
async def _env(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[None]:
    """Give every test a deterministic environment.

    Tests must never pick up a developer's real .env, and must never reach a
    developer's real database by accident. The cached settings and engine are
    cleared on both sides so that a test changing DATABASE_URL neither inherits
    nor leaks a connection.
    """
    from app.config import get_settings
    from app.db import dispose_engine

    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATABASE_URL", TEST_DATABASE_URL)
    get_settings.cache_clear()
    await dispose_engine()
    yield
    get_settings.cache_clear()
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

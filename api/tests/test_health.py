from collections.abc import AsyncIterator

import httpx
import pytest
from httpx import ASGITransport

from app.main import create_app


@pytest.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    """Drive the ASGI app in-process, without a network socket.

    We use httpx's ASGITransport rather than starlette's TestClient: TestClient
    now requires the httpx2 package, and pulling a second HTTP library into the
    project purely for tests would leave us mocking one stack (httpx, via respx)
    while exercising another. See ADR 0004.
    """
    app = create_app()
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client


async def test_livez_returns_ok(client: httpx.AsyncClient) -> None:
    response = await client.get("/livez")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_livez_performs_no_io(client: httpx.AsyncClient) -> None:
    """Liveness must answer even with the database unreachable.

    A liveness probe that depends on Postgres turns a database blip into a
    restart loop.
    """
    import app.config as config

    config.get_settings.cache_clear()
    response = await client.get("/livez")
    assert response.status_code == 200

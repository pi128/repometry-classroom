import httpx
import pytest


async def test_livez_returns_ok(client: httpx.AsyncClient) -> None:
    response = await client.get("/livez")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_healthz_reports_database_connectivity(client: httpx.AsyncClient) -> None:
    """Readiness performs a real query against a real Postgres."""
    response = await client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


async def test_healthz_returns_503_when_database_is_unreachable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An unreachable database is a 503 with a readable body, not a stack trace.

    Pointed at a port nothing is listening on, so this exercises the real driver
    failure path rather than a patched exception.
    """
    from app.db import dispose_engine
    from app.main import create_app

    monkeypatch.setenv(
        "DATABASE_URL", "postgresql+psycopg://postgres:postgres@127.0.0.1:1/nope"
    )
    from app.config import get_settings

    get_settings.cache_clear()
    await dispose_engine()

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=create_app()), base_url="http://test"
    ) as client:
        response = await client.get("/healthz")

    assert response.status_code == 503
    assert response.json() == {"status": "degraded", "database": "unreachable"}


async def test_livez_still_answers_when_database_is_unreachable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Liveness must not depend on Postgres, or a blip becomes a restart loop."""
    from app.db import dispose_engine
    from app.main import create_app

    monkeypatch.setenv(
        "DATABASE_URL", "postgresql+psycopg://postgres:postgres@127.0.0.1:1/nope"
    )
    from app.config import get_settings

    get_settings.cache_clear()
    await dispose_engine()

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=create_app()), base_url="http://test"
    ) as client:
        response = await client.get("/livez")

    assert response.status_code == 200

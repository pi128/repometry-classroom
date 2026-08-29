"""ASGI entry point.

There is deliberately no module-level ``app = create_app()``. Building the app at
import time would read settings at import time, which makes importing anything in
this package fail on a machine with no ``.env`` — including during test collection,
before a fixture has had a chance to supply one. Uvicorn is run with ``--factory``
against ``create_app`` instead.
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import Settings, get_settings
from app.routers import health


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    app = FastAPI(
        title="SP-29 GitHub Analyzer API",
        version="0.1.0",
        description="Read-only GitHub delivery metrics. This API never writes to GitHub.",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["*"],
    )
    app.include_router(health.router)
    return app

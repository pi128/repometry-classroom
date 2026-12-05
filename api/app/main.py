"""ASGI entry point.

There is deliberately no module-level ``app = create_app()``. Building the app at
import time would read settings at import time, which makes importing anything in
this package fail on a machine with no ``.env`` — including during test collection,
before a fixture has had a chance to supply one. Uvicorn is run with ``--factory``
against ``create_app`` instead.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import Settings, get_settings, require_auth_settings
from app.db import dispose_engine, get_engine, get_sessionmaker
from app.github.deps import new_http_client
from app.logging import configure_logging
from app.routers import (
    activity,
    auth,
    courses,
    health,
    hub,
    me,
    metrics,
    overview,
    repositories,
)
from app.scheduler import build_scheduler

log = structlog.get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    # One HTTP client for the process. A client per request would open a fresh
    # TLS connection to api.github.com every time, which across a sync of
    # several hundred pages is most of the wall clock.
    app.state.http = new_http_client()

    settings = get_settings()
    scheduler = None
    if settings.sync_enabled:
        scheduler = build_scheduler(
            settings=settings,
            sessionmaker=get_sessionmaker(),
            engine=get_engine(),
            http=app.state.http,
        )
        scheduler.start()
        log.info("scheduler_started", interval_minutes=settings.sync_interval_minutes)
    app.state.scheduler = scheduler

    yield

    if scheduler is not None:
        scheduler.shutdown(wait=False)
    await app.state.http.aclose()
    # Close pooled connections on shutdown rather than leaving them to be
    # reclaimed by the garbage collector.
    await dispose_engine()


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(app_env=settings.app_env)
    # Fail here rather than on the first click. From Phase 1 onward the
    # application cannot serve a signed-in request without these.
    require_auth_settings(settings)
    app = FastAPI(
        title="SP-29 GitHub Analyzer API",
        version="0.1.0",
        description=(
            "Read-only GitHub delivery metrics. This API never writes to GitHub.\n\n"
            "SP-29, Kennesaw State University, CS 4850-02 Senior Project, Fall 2026. "
            "Team: Ramon Mandujano, Mikkel Welch, Jesus Orellanes, James Widner."
        ),
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["*"],
    )
    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(me.router)
    app.include_router(repositories.router)
    app.include_router(metrics.router)
    app.include_router(overview.router)
    app.include_router(activity.router)
    app.include_router(hub.router)
    app.include_router(courses.router)
    return app

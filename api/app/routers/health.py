"""Health endpoints.

Two endpoints, because they answer different questions and a deploy platform
needs to treat the answers differently:

``/livez``  — is this process up? Touches nothing. A liveness probe that depends
              on Postgres turns a database blip into a restart loop.
``/healthz`` — is this process able to serve? Includes a database round trip.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: str
    database: str


@router.get("/livez")
async def livez() -> dict[str, str]:
    """Liveness only. Deliberately performs no I/O."""
    return {"status": "ok"}


@router.get(
    "/healthz",
    response_model=HealthResponse,
    responses={503: {"model": HealthResponse, "description": "Database unreachable"}},
)
async def healthz(
    response: Response,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> HealthResponse:
    """Readiness, including a real database round trip.

    Returns 503 rather than raising, so that a monitoring check reads a status
    code instead of a stack trace, and so the response still says which component
    failed.
    """
    try:
        await session.execute(text("SELECT 1"))
    except SQLAlchemyError:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return HealthResponse(status="degraded", database="unreachable")
    return HealthResponse(status="ok", database="ok")

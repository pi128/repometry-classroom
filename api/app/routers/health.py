"""Health endpoints.

`/livez` answers "is this process up" and touches nothing, so a deploy platform can
restart a wedged process without a database round trip deciding the answer.
`/healthz` additionally proves the database is reachable; it is added in the commit
that introduces the database session.
"""

from fastapi import APIRouter

router = APIRouter(tags=["health"])


@router.get("/livez")
async def livez() -> dict[str, str]:
    """Liveness only. Deliberately performs no I/O."""
    return {"status": "ok"}

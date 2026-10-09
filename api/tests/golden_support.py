"""The golden metrics for the recorded pydantic/pydantic slice.

Fixed window and fixed bot list, so the file changes only when a formula does.
It stores *samples* (which items were counted, and their values) as well as
summaries: a percentile can come out right by accident, a list of PR numbers
cannot.
"""

import pathlib
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.fixture_replay import ingest_bundle, load_bundle
from app.metrics.service import compute_all
from app.metrics.window import Window

GOLDEN_PATH = pathlib.Path(__file__).parent / "golden/pydantic-metrics.json"
GOLDEN_WINDOW = Window(
    since=datetime(2026, 6, 2, tzinfo=UTC), until=datetime(2026, 8, 31, tzinfo=UTC)
)
GOLDEN_LOGINS = frozenset({"pre-commit-ci", "codecov"})


def _summary(s: Any) -> dict[str, Any]:
    return {"n": s.n, "median": s.median, "p75": s.p75, "suppressed": s.suppressed}


async def build_golden(session: AsyncSession) -> dict[str, Any]:
    repository, _ = await ingest_bundle(session, load_bundle(), added_by=None)
    results = await compute_all(session, repository.id, GOLDEN_WINDOW, GOLDEN_LOGINS)
    return {
        "window": {
            "since": GOLDEN_WINDOW.since.isoformat(),
            "until": GOLDEN_WINDOW.until.isoformat(),
        },
        "bot_logins": sorted(GOLDEN_LOGINS),
        "metrics": {
            r.key: {
                "summary": _summary(r.summary),
                "counts": dict(sorted(r.counts.items())),
                "share": (
                    {"n": r.share.n, "value": r.share.value, "suppressed": r.share.suppressed}
                    if r.share
                    else None
                ),
                "samples": [
                    {"key": s.key, "at": s.at.astimezone(UTC).isoformat(), "value": s.value}
                    for s in r.samples
                ],
            }
            for r in results
        },
    }

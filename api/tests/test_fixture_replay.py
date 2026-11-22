"""The recording replays through real ingestion from app code.

Demo mode and the golden metric file both depend on this path. If it drifted
from what the recording contains, the golden file would be pinned to the drift.
"""

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.fixture_replay import ingest_bundle, load_bundle
from app.models import Commit, Issue, PullRequest


async def test_replaying_the_recording_ingests_every_kind_of_row(
    db_session: AsyncSession,
) -> None:
    repository, stats = await ingest_bundle(db_session, load_bundle(), added_by=None)

    assert (repository.owner, repository.name) == ("pydantic", "pydantic")
    assert stats.pull_requests == 200
    assert stats.issues == 69
    assert stats.commits == 100

    async def count(model: type[PullRequest] | type[Issue] | type[Commit]) -> int:
        total = await db_session.scalar(
            select(func.count()).select_from(model).where(model.repository_id == repository.id)
        )
        return int(total or 0)

    assert await count(PullRequest) == 200
    assert await count(Issue) == 69
    assert await count(Commit) == 100


async def test_the_recording_includes_languages_and_contributors(db_session: AsyncSession) -> None:
    _, stats = await ingest_bundle(db_session, load_bundle(), added_by=None)
    assert stats.languages >= 3  # pydantic is Python + Rust + more
    assert stats.contributors >= 800  # 817 when measured on 2026-10-09

"""What the ingestion schema guarantees.

Two properties dominate this file. Every synced entity must be re-writable without
duplicating, because a sync that runs twice must produce the same rows -- that is
the phase's done-criterion, and the unique constraints are what make it possible
rather than a matter of remembering to check first. And nothing that GitHub can
legitimately return may be rejected: deleted accounts, team review requests, forks
sharing a SHA, commits with no linkable author.
"""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Commit,
    EtagCache,
    GithubActor,
    Issue,
    PullRequest,
    Repository,
    Review,
    ReviewRequest,
    SyncCursor,
    SyncRun,
)

NOW = datetime.now(UTC)


async def make_repo(session: AsyncSession, node_id: str = "R_1", name: str = "httpx") -> Repository:
    repo = Repository(github_node_id=node_id, owner="encode", name=name, default_branch="master")
    session.add(repo)
    await session.flush()
    return repo


async def make_pr(
    session: AsyncSession, repo: Repository, number: int, node_id: str
) -> PullRequest:
    pr = PullRequest(
        github_node_id=node_id,
        repository_id=repo.id,
        number=number,
        state="MERGED",
        created_at=NOW - timedelta(days=3),
        github_updated_at=NOW,
    )
    session.add(pr)
    await session.flush()
    return pr


# --- re-syncing must not duplicate ------------------------------------------


async def test_pull_request_node_id_is_unique(db_session: AsyncSession) -> None:
    """Every upsert keys on the node ID; without this a second sync doubles the rows."""
    repo = await make_repo(db_session)
    await make_pr(db_session, repo, 1, "PR_dup")
    db_session.add(
        PullRequest(
            github_node_id="PR_dup",
            repository_id=repo.id,
            number=2,
            state="OPEN",
            created_at=NOW,
            github_updated_at=NOW,
        )
    )
    with pytest.raises(IntegrityError):
        await db_session.flush()


async def test_issue_node_id_is_unique(db_session: AsyncSession) -> None:
    repo = await make_repo(db_session)
    for number in (1, 2):
        db_session.add(
            Issue(
                github_node_id="I_dup",
                repository_id=repo.id,
                number=number,
                state="OPEN",
                created_at=NOW,
                github_updated_at=NOW,
            )
        )
        if number == 1:
            await db_session.flush()
    with pytest.raises(IntegrityError):
        await db_session.flush()


async def test_review_node_id_is_unique(db_session: AsyncSession) -> None:
    repo = await make_repo(db_session)
    pr = await make_pr(db_session, repo, 1, "PR_for_review")
    db_session.add(Review(github_node_id="RV_dup", pull_request_id=pr.id, state="APPROVED"))
    await db_session.flush()
    db_session.add(Review(github_node_id="RV_dup", pull_request_id=pr.id, state="COMMENTED"))
    with pytest.raises(IntegrityError):
        await db_session.flush()


async def test_a_repository_cannot_have_two_pull_requests_with_one_number(
    db_session: AsyncSession,
) -> None:
    repo = await make_repo(db_session)
    await make_pr(db_session, repo, 7, "PR_a")
    db_session.add(
        PullRequest(
            github_node_id="PR_b",
            repository_id=repo.id,
            number=7,
            state="OPEN",
            created_at=NOW,
            github_updated_at=NOW,
        )
    )
    with pytest.raises(IntegrityError):
        await db_session.flush()


# --- things GitHub legitimately returns -------------------------------------


async def test_a_pull_request_may_have_no_author(db_session: AsyncSession) -> None:
    """GitHub reports a null author for a deleted account.

    Those pull requests are still part of the repository's history, and rejecting
    them would put a hole in every metric for the period the account was active.
    """
    repo = await make_repo(db_session)
    pr = await make_pr(db_session, repo, 1, "PR_ghost")
    assert pr.author_id is None


async def test_a_review_request_may_have_no_reviewer(db_session: AsyncSession) -> None:
    """A request sent to a team names no individual."""
    repo = await make_repo(db_session)
    pr = await make_pr(db_session, repo, 1, "PR_team")
    db_session.add(ReviewRequest(github_node_id="RR_team", pull_request_id=pr.id, requested_at=NOW))
    await db_session.flush()


async def test_a_commit_may_have_no_linkable_author(db_session: AsyncSession) -> None:
    """Unmatched emails, imported history, co-author trailers.

    A required author would mean dropping these commits or inventing identities
    for them, and commit frequency is the metric most likely to be eyeballed.
    """
    repo = await make_repo(db_session)
    db_session.add(
        Commit(
            repository_id=repo.id,
            sha="a" * 40,
            author_email="nobody@example.com",
            author_name="Nobody",
            authored_at=NOW,
            committed_at=NOW,
        )
    )
    await db_session.flush()
    stored = await db_session.scalar(text("SELECT author_id FROM commits"))
    assert stored is None


async def test_a_fork_may_share_a_sha_with_its_parent(db_session: AsyncSession) -> None:
    """The primary key is (repository_id, sha), not sha.

    A fork shares its parent's history, so a sha-only key would make the second
    repository's ingestion collide against the first's rows.
    """
    parent = await make_repo(db_session, "R_parent", "httpx")
    fork = await make_repo(db_session, "R_fork", "httpx-fork")
    for repo in (parent, fork):
        db_session.add(
            Commit(
                repository_id=repo.id,
                sha="b" * 40,
                authored_at=NOW,
                committed_at=NOW,
            )
        )
    await db_session.flush()
    assert await db_session.scalar(text("SELECT count(*) FROM commits")) == 2


# --- the etag cache is scoped per repository --------------------------------


async def test_two_repositories_may_cache_the_same_url(db_session: AsyncSession) -> None:
    """The key is (repository_id, url_hash), not url_hash.

    A URL-only key would be shared across users, and a 304 means "the copy you
    have is current" -- where the copy we have is a set of rows. Scoping to a
    repository means the cache can never answer for data the requester was not
    entitled to.
    """
    first = await make_repo(db_session, "R_one", "one")
    second = await make_repo(db_session, "R_two", "two")
    for repo in (first, second):
        db_session.add(EtagCache(repository_id=repo.id, url_hash="c" * 64, etag='W/"same"'))
    await db_session.flush()
    assert await db_session.scalar(text("SELECT count(*) FROM etag_cache")) == 2


# --- sync bookkeeping -------------------------------------------------------


@pytest.mark.parametrize("status", ["running", "succeeded", "failed"])
async def test_sync_run_accepts_known_statuses(db_session: AsyncSession, status: str) -> None:
    repo = await make_repo(db_session)
    db_session.add(SyncRun(repository_id=repo.id, trigger="manual", status=status))
    await db_session.flush()


async def test_sync_run_rejects_an_invented_status(db_session: AsyncSession) -> None:
    """The status set is enforced by the database, not by whoever writes the row."""
    repo = await make_repo(db_session)
    db_session.add(SyncRun(repository_id=repo.id, trigger="manual", status="probably-fine"))
    with pytest.raises(IntegrityError):
        await db_session.flush()


async def test_a_cursor_that_has_never_synced_is_distinguishable(
    db_session: AsyncSession,
) -> None:
    """Null watermark means never synced, which is not the same as synced-and-empty."""
    repo = await make_repo(db_session)
    db_session.add(SyncCursor(repository_id=repo.id, resource="pull_requests"))
    await db_session.flush()
    stored = await db_session.scalar(text("SELECT watermark_at FROM sync_cursors"))
    assert stored is None


async def test_one_cursor_per_repository_and_resource(db_session: AsyncSession) -> None:
    repo = await make_repo(db_session)
    db_session.add(SyncCursor(repository_id=repo.id, resource="pull_requests"))
    await db_session.flush()
    db_session.add(SyncCursor(repository_id=repo.id, resource="pull_requests"))
    with pytest.raises(IntegrityError):
        await db_session.flush()


# --- removing a repository removes its data ---------------------------------


async def test_deleting_a_repository_removes_everything_under_it(
    db_session: AsyncSession,
) -> None:
    repo = await make_repo(db_session)
    pr = await make_pr(db_session, repo, 1, "PR_cascade")
    db_session.add_all(
        [
            Review(github_node_id="RV_c", pull_request_id=pr.id, state="APPROVED"),
            ReviewRequest(github_node_id="RR_c", pull_request_id=pr.id, requested_at=NOW),
            Issue(
                github_node_id="I_c",
                repository_id=repo.id,
                number=1,
                state="OPEN",
                created_at=NOW,
                github_updated_at=NOW,
            ),
            Commit(repository_id=repo.id, sha="d" * 40, authored_at=NOW, committed_at=NOW),
            SyncRun(repository_id=repo.id, trigger="manual", status="succeeded"),
            SyncCursor(repository_id=repo.id, resource="issues"),
            EtagCache(repository_id=repo.id, url_hash="e" * 64, etag="x"),
        ]
    )
    await db_session.flush()

    await db_session.execute(text("DELETE FROM repositories WHERE id = :i"), {"i": repo.id})

    for table in (
        "pull_requests",
        "reviews",
        "review_requests",
        "issues",
        "commits",
        "sync_runs",
        "sync_cursors",
        "etag_cache",
    ):
        remaining = await db_session.scalar(text(f"SELECT count(*) FROM {table}"))
        assert remaining == 0, f"{table} still has rows"


async def test_an_actor_referenced_by_a_pull_request_cannot_be_deleted(
    db_session: AsyncSession,
) -> None:
    """Deleting an identity out from under its history fails loudly."""
    repo = await make_repo(db_session)
    actor = GithubActor(github_node_id="U_1", login="octocat")
    db_session.add(actor)
    await db_session.flush()
    pr = await make_pr(db_session, repo, 1, "PR_author")
    pr.author_id = actor.id
    await db_session.flush()

    with pytest.raises(IntegrityError):
        await db_session.execute(text("DELETE FROM github_actors WHERE id = :i"), {"i": actor.id})
        await db_session.flush()


# --- indexes the request path depends on ------------------------------------


@pytest.mark.parametrize(
    ("table", "index"),
    [
        ("pull_requests", "ix_pull_requests_repository_id_created_at"),
        ("pull_requests", "ix_pull_requests_repository_id_github_updated_at"),
        ("issues", "ix_issues_repository_id_created_at"),
        ("issues", "ix_issues_repository_id_github_updated_at"),
        ("commits", "ix_commits_repository_id_authored_at"),
        ("reviews", "ix_reviews_pull_request_id_submitted_at"),
        ("review_requests", "ix_review_requests_pull_request_id_requested_at"),
        ("sync_runs", "ix_sync_runs_repository_id_started_at"),
        ("repositories", "ix_repositories_owner_name"),
        ("repository_access", "ix_repository_access_verified_at"),
    ],
)
async def test_expected_index_exists(db_session: AsyncSession, table: str, index: str) -> None:
    found = await db_session.scalar(
        text("SELECT 1 FROM pg_indexes WHERE tablename = :t AND indexname = :i"),
        {"t": table, "i": index},
    )
    assert found == 1, f"{index} is missing from {table}"


async def test_snapshot_rows_cascade_with_their_repository(db_session: AsyncSession) -> None:
    from sqlalchemy import func, select

    from app.models import RepositoryContributor, RepositoryLanguage, RepositorySnapshotStatus

    repo = Repository(github_node_id="R_snap", owner="a", name="b")
    db_session.add(repo)
    await db_session.flush()
    db_session.add_all(
        [
            RepositoryLanguage(repository_id=repo.id, language="Python", bytes=10),
            RepositoryContributor(
                repository_id=repo.id,
                position=1,
                anonymous_name="Ann",
                anonymous_email="ann@example.com",
                contributions=3,
            ),
            RepositorySnapshotStatus(
                repository_id=repo.id, resource="contributors", unavailable_reason="too_large"
            ),
        ]
    )
    await db_session.flush()
    await db_session.delete(repo)
    await db_session.flush()
    for model in (RepositoryLanguage, RepositoryContributor, RepositorySnapshotStatus):
        assert await db_session.scalar(select(func.count()).select_from(model)) == 0


async def test_topics_default_to_an_empty_list(db_session: AsyncSession) -> None:
    repo = Repository(github_node_id="R_topics", owner="a", name="b")
    db_session.add(repo)
    await db_session.flush()
    await db_session.refresh(repo)
    assert repo.topics == []
    assert repo.stars is None


async def test_actors_are_upserted_in_one_stable_order(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Seen live: two repositories syncing at once deadlocked in Postgres.

    Each multi-row upsert locks its `github_actors` rows in the order given, and
    two syncs naming the same people in different orders wait on each other.
    Sorting by node ID gives every transaction the same lock order.
    """
    from app.services.actors import ActorFacts, upsert_actors

    seen: list[list[str]] = []
    real_execute = db_session.execute

    async def spy(statement: Any, *args: Any, **kwargs: Any) -> Any:
        params = statement.compile().params
        ids = [v for k, v in params.items() if k.startswith("github_node_id")]
        if ids:
            seen.append(ids)
        return await real_execute(statement, *args, **kwargs)

    monkeypatch.setattr(db_session, "execute", spy)

    facts = [
        ActorFacts(node_id=n, login=n, avatar_url=None, is_bot=False) for n in ("U_c", "U_a", "U_b")
    ]
    mapping = await upsert_actors(db_session, facts)

    assert seen[0] == ["U_a", "U_b", "U_c"]
    assert set(mapping) == {"U_a", "U_b", "U_c"}

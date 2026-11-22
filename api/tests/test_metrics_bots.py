"""The one bot predicate every metric uses.

GitHub types most bots as Bot, and `is_bot` catches those. A few run under
ordinary user accounts and only the configured list catches them. Both halves
are tested, because either one alone passes a suite that only checks the other.
"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.metrics.bots import human_author, is_human
from app.models import GithubActor, PullRequest
from tests.metrics_factory import Builder

LOGINS = frozenset({"pre-commit-ci"})


async def test_typed_bots_and_listed_logins_are_not_human(db_session: AsyncSession) -> None:
    b = Builder(db_session)
    await b.actor("alice")
    await b.actor("dependabot[bot]", bot=True)
    await b.actor("Pre-Commit-CI")  # typed as a user by GitHub, listed by us

    humans = await db_session.scalars(
        select(GithubActor.login).where(is_human(GithubActor, LOGINS)).order_by(GithubActor.login)
    )
    assert list(humans) == ["alice"]


async def test_a_deleted_author_counts_as_human_and_a_bot_author_does_not(
    db_session: AsyncSession,
) -> None:
    b = Builder(db_session)
    repo = await b.repo()
    bot = await b.actor("renovate[bot]", bot=True)
    await b.pr(repo, 1, author=None)
    await b.pr(repo, 2, author=bot)

    author = aliased(GithubActor)
    numbers = await db_session.scalars(
        select(PullRequest.number)
        .outerjoin(author, author.id == PullRequest.author_id)
        .where(human_author(author, PullRequest.author_id, LOGINS))
    )
    assert list(numbers) == [1]

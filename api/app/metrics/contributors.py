"""Who contributed to a repository.

Two views, answered together so they cannot disagree about who is a bot:

- **All time** is GitHub's own ranking from /contributors (commits only, all
  history), stored by the snapshot sync. Bots stay in it, flagged, because
  hiding part of GitHub's ranking would misreport it.
- **In the window** counts four kinds of activity from data the sync already
  holds, each on the timestamp the count is about, `[since, until)`. Bots are
  excluded and summed separately, as Phase 3 counts bot-authored PRs.

Identity: a linked commit belongs to its account whatever email it used; an
unlinked one is grouped by lower-cased email and shown by the commit's author
name. The email itself is never returned.
"""

import hashlib
import hmac
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.config import get_settings
from app.metrics.bots import BOT_EMAIL_LIKE, is_human
from app.metrics.window import Window
from app.models import (
    Commit,
    GithubActor,
    PullRequest,
    RepositoryContributor,
    RepositorySnapshotStatus,
    Review,
)


def _safe_name(name: str | None) -> str | None:
    """A git user.name can itself be an email address, and no email leaves the API."""
    if name and "@" in name:
        return "Unknown author"
    return name or None


@dataclass(frozen=True)
class AllTimeEntry:
    position: int
    login: str | None
    name: str | None
    avatar_url: str | None
    anonymous: bool
    is_bot: bool
    contributions: int


@dataclass(frozen=True)
class AllTime:
    items: list[AllTimeEntry]
    total: int
    anonymous_count: int
    unavailable: str | None


@dataclass(frozen=True)
class Activity:
    commits: int = 0
    prs_opened: int = 0
    prs_merged: int = 0
    reviews: int = 0

    @property
    def total(self) -> int:
        return self.commits + self.prs_opened + self.prs_merged + self.reviews


@dataclass(frozen=True)
class WindowPerson:
    identity: str
    login: str
    avatar_url: str | None
    email_only: bool
    activity: Activity


@dataclass(frozen=True)
class ContributorsReport:
    all_time: AllTime
    people: list[WindowPerson]
    bot_activity: Activity = field(default_factory=Activity)


async def _all_time(session: AsyncSession, repo_id: int, logins: frozenset[str]) -> AllTime:
    status = await session.get(RepositorySnapshotStatus, (repo_id, "contributors"))
    actor = aliased(GithubActor)
    email = func.lower(RepositoryContributor.anonymous_email)
    bot = or_(
        and_(RepositoryContributor.actor_id.is_not(None), ~is_human(actor, logins)),
        and_(email.is_not(None), email.like(BOT_EMAIL_LIKE)),
    )
    rows = await session.execute(
        select(
            RepositoryContributor.position,
            RepositoryContributor.actor_id,
            actor.login,
            actor.avatar_url,
            RepositoryContributor.anonymous_name,
            RepositoryContributor.contributions,
            bot.label("bot"),
        )
        .outerjoin(actor, actor.id == RepositoryContributor.actor_id)
        .where(RepositoryContributor.repository_id == repo_id)
        .order_by(RepositoryContributor.position)
    )
    items = [
        AllTimeEntry(
            position=position,
            login=login,
            name=None if actor_id else _safe_name(name),
            avatar_url=avatar,
            anonymous=actor_id is None,
            is_bot=bool(is_bot),
            contributions=contributions,
        )
        for position, actor_id, login, avatar, name, contributions, is_bot in rows.all()
    ]
    return AllTime(
        items=items,
        total=len(items),
        anonymous_count=sum(1 for i in items if i.anonymous),
        unavailable="not_synced" if status is None else status.unavailable_reason,
    )


Key = tuple[str, Any]  # ("actor", actor_id) or ("email", lower-cased email)


async def _window(
    session: AsyncSession, repo_id: int, window: Window, logins: frozenset[str]
) -> tuple[list[WindowPerson], Activity]:
    counts: dict[Key, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    bots: dict[str, int] = defaultdict(int)
    names: dict[Key, str] = {}

    # Commits, on authored_at; merges excluded (as commit frequency).
    author = aliased(GithubActor)
    email = func.nullif(func.lower(Commit.author_email), "")
    bot_email = and_(email.is_not(None), email.like(BOT_EMAIL_LIKE))
    human = and_(or_(Commit.author_id.is_(None), is_human(author, logins)), ~bot_email)
    commit_rows = await session.execute(
        select(
            Commit.author_id,
            email,
            human.label("human"),
            func.max(Commit.author_name),
            func.count(),
        )
        .select_from(Commit)
        .outerjoin(author, author.id == Commit.author_id)
        .where(
            Commit.repository_id == repo_id,
            Commit.is_merge.is_(False),
            Commit.authored_at >= window.since,
            Commit.authored_at < window.until,
        )
        .group_by(Commit.author_id, email, human)
    )
    for author_id, address, is_person, name, n in commit_rows.all():
        if author_id is None and address is None:
            continue  # unattributed: nobody to show
        if not is_person:
            bots["commits"] += n
            continue
        key: Key = ("actor", author_id) if author_id is not None else ("email", address)
        counts[key]["commits"] += n
        if key[0] == "email" and name:
            names[key] = _safe_name(name) or "Unknown author"

    # Pull requests opened (created_at) and merged (merged_at), by author.
    pr_author = aliased(GithubActor)
    pr_human = is_human(pr_author, logins)
    for column, kind in (
        (PullRequest.created_at, "prs_opened"),
        (PullRequest.merged_at, "prs_merged"),
    ):
        rows = await session.execute(
            select(PullRequest.author_id, pr_human.label("human"), func.count())
            .join(
                pr_author, pr_author.id == PullRequest.author_id
            )  # deleted authors: no one to show
            .where(
                PullRequest.repository_id == repo_id,
                column >= window.since,
                column < window.until,
            )
            .group_by(PullRequest.author_id, pr_human)
        )
        for author_id, is_person, n in rows.all():
            if is_person:
                counts[("actor", author_id)][kind] += n
            else:
                bots[kind] += n

    # Reviews given (submitted_at), any state, never on one's own pull request.
    reviewer = aliased(GithubActor)
    review_human = is_human(reviewer, logins)
    rows = await session.execute(
        select(Review.reviewer_id, review_human.label("human"), func.count())
        .join(PullRequest, PullRequest.id == Review.pull_request_id)
        .join(reviewer, reviewer.id == Review.reviewer_id)
        .where(
            PullRequest.repository_id == repo_id,
            Review.submitted_at >= window.since,
            Review.submitted_at < window.until,
            or_(PullRequest.author_id.is_(None), Review.reviewer_id != PullRequest.author_id),
        )
        .group_by(Review.reviewer_id, review_human)
    )
    for reviewer_id, is_person, n in rows.all():
        if is_person:
            counts[("actor", reviewer_id)]["reviews"] += n
        else:
            bots["reviews"] += n

    actor_ids = [k[1] for k in counts if k[0] == "actor"]
    actors = (
        {
            a.id: a
            for a in (
                await session.scalars(select(GithubActor).where(GithubActor.id.in_(actor_ids)))
            ).all()
        }
        if actor_ids
        else {}
    )

    people = []
    for key, kinds in counts.items():
        # Keyed digest prevents a dictionary of guessed emails recovering identities.
        # Domain separation keeps this use distinct from token encryption.
        secret = get_settings().token_encryption_key
        if secret is None:
            raise RuntimeError("Contributor identity requires the configured encryption key")
        identity = hmac.new(
            secret.encode(), f"contributor:v1:{key[0]}:{key[1]}".encode(), hashlib.sha256
        ).hexdigest()
        activity = Activity(**kinds)
        if key[0] == "actor":
            a = actors[key[1]]
            people.append(
                WindowPerson(
                    identity=identity,
                    login=a.login,
                    avatar_url=a.avatar_url,
                    email_only=False,
                    activity=activity,
                )
            )
        else:
            people.append(
                WindowPerson(
                    identity=identity,
                    login=names.get(key, "Unknown author"),
                    avatar_url=None,
                    email_only=True,
                    activity=activity,
                )
            )
    people.sort(key=lambda p: (-p.activity.total, p.login.lower()))
    return people, Activity(**bots)


async def contributors_report(
    session: AsyncSession, repo_id: int, window: Window, logins: frozenset[str]
) -> ContributorsReport:
    all_time = await _all_time(session, repo_id, logins)
    people, bot_activity = await _window(session, repo_id, window, logins)
    return ContributorsReport(all_time=all_time, people=people, bot_activity=bot_activity)

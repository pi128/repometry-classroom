"""Who counts as a person.

Two sources, combined in one place so no metric can apply only half: GitHub's
own typing (`github_actors.is_bot`) and BOT_LOGINS for bots that run under
ordinary accounts. Commits add a third: an unlinked commit has no actor row at
all, so its email is the only evidence -- GitHub's bot noreply addresses end in
`[bot]@users.noreply.github.com`.
"""

from typing import Any

from sqlalchemy import ColumnElement, and_, func, or_

from app.config import get_settings

BOT_EMAIL_LIKE = "%[bot]@%"


def bot_logins() -> frozenset[str]:
    return frozenset(get_settings().bot_logins)


def is_human(actor: Any, logins: frozenset[str]) -> ColumnElement[bool]:
    """`actor` is GithubActor or an alias of it, joined into the query."""
    condition: ColumnElement[bool] = actor.is_bot.is_(False)
    if logins:
        condition = and_(condition, func.lower(actor.login).not_in(sorted(logins)))
    return condition


def human_author(author: Any, author_id: Any, logins: frozenset[str]) -> ColumnElement[bool]:
    """A deleted author (null id) is kept: deleted accounts are people, not bots."""
    return or_(author_id.is_(None), is_human(author, logins))

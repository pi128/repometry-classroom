"""Account reports: a list of GitHub accounts in, account-level figures out.

A repository's dashboard answers "how is this project going?". This answers a
different question, asked about a list of people or organisations: how many public
repositories does each one have, how many people work on them, who does most of
the work, in which languages, and how active have they been this year.

Nothing here is stored. A report is computed from GitHub's REST API with the
signed-in user's own token and held in memory (see `app.routers.accounts`): it is
a snapshot to look at and export, not something to sync every hour.

Cost is the design constraint. Listing an account's repositories is cheap (100 per
request), so the repository count and language split cover **every** public
repository. Contributors and weekly commits cost requests per repository, so they
are read only for the `max_repos` most recently pushed non-fork repositories, and
the report says how many that was.
"""

import asyncio
import re
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

import structlog

from app.config import get_settings
from app.github.errors import (
    GithubError,
    RateLimitExceededError,
    ResourceNotFoundError,
    ResourceTooLargeError,
    TokenRevokedError,
)
from app.github.graphql import GraphqlClient
from app.github.pagination import paginate, parse_link_header
from app.github.rest import RestFetcher

log = structlog.get_logger(__name__)

#: GitHub logins: alphanumerics and single hyphens, not starting or ending with one.
LOGIN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}$")
REPO_NAME = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")

#: Paths on github.com that look like a login but are GitHub's own pages.
RESERVED = frozenset(
    {
        "about",
        "apps",
        "collections",
        "enterprise",
        "explore",
        "features",
        "issues",
        "login",
        "marketplace",
        "notifications",
        "orgs",
        "pricing",
        "pulls",
        "search",
        "settings",
        "sponsors",
        "topics",
        "trending",
        "users",
    }
)

#: A first line that is one of these is a spreadsheet's column header.
HEADER_WORDS = frozenset(
    {"url", "urls", "link", "links", "github", "repo", "repository", "account", "accounts", "owner"}
)

MAX_TARGETS = 100
#: 1,000 repositories. Enough for every account in a normal list; an account
#: with more is reported as truncated rather than allowed to eat the budget.
MAX_REPO_LIST_PAGES = 10
#: GitHub computes /stats in the background and answers 202 until it is ready.
STATS_ATTEMPTS = 4
STATS_WAIT_SECONDS = 2.0
REPO_CONCURRENCY = 5


# --- parsing -----------------------------------------------------------------


@dataclass(frozen=True)
class Target:
    """One line of the list: a whole account, or one repository of it."""

    login: str
    repo: str | None = None

    @property
    def key(self) -> str:
        return f"{self.login}/{self.repo}" if self.repo else self.login


@dataclass(frozen=True)
class Rejected:
    line: int
    text: str
    reason: str


@dataclass
class Parsed:
    targets: list[Target] = field(default_factory=list)
    rejected: list[Rejected] = field(default_factory=list)


def _reference(cell: str) -> tuple[str, str | None] | str:
    """(login, repo) from one cell, or the reason it is not a GitHub reference."""
    value = cell.strip().strip("\"'").strip()
    if value.startswith("@"):
        value = value[1:]
    lowered = value.lower()
    if "://" in value or lowered.startswith(("github.com/", "www.github.com/")):
        url = urlsplit(value if "://" in value else f"https://{value}")
        if url.hostname not in {"github.com", "www.github.com"}:
            return "not a github.com address"
        parts = [p for p in url.path.split("/") if p]
    else:
        parts = [p for p in value.split("/") if p]
    if not parts:
        return "no account in it"
    login = parts[0]
    if login.lower() in RESERVED or not LOGIN.match(login):
        return "not a GitHub account name"
    repo = parts[1] if len(parts) > 1 else None
    if repo is not None:
        repo = repo.removesuffix(".git")
        if repo in {".", ".."} or not REPO_NAME.match(repo):
            return "not a repository name"
    return login, repo


def parse_targets(text: str) -> Parsed:
    """Accounts and repositories from pasted text or an uploaded CSV.

    One reference per line. A line with several columns uses the first cell that is
    a GitHub reference, so a spreadsheet with a team name beside each URL works.
    Accepted forms: `https://github.com/owner`, `github.com/owner/repo`, `owner`,
    `owner/repo`, `@owner`. Duplicates are dropped silently, case-insensitively,
    as GitHub treats logins.
    """
    parsed = Parsed()
    seen: set[str] = set()
    for number, raw in enumerate(text.lstrip("﻿").splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        cells = [c for c in re.split(r"[,;\t]", line) if c.strip()]
        if number == 1 and all(c.strip().strip("\"'").lower() in HEADER_WORDS for c in cells):
            continue
        found: tuple[str, str | None] | None = None
        reason = "no account in it"
        for cell in cells:
            result = _reference(cell)
            if isinstance(result, tuple):
                found = result
                break
            reason = result
        if found is None:
            parsed.rejected.append(Rejected(number, line[:200], reason))
            continue
        target = Target(*found)
        if target.key.lower() in seen:
            continue
        if len(parsed.targets) >= MAX_TARGETS:
            parsed.rejected.append(
                Rejected(number, line[:200], f"over the {MAX_TARGETS}-line limit")
            )
            continue
        seen.add(target.key.lower())
        parsed.targets.append(target)
    return parsed


# --- analysis ----------------------------------------------------------------


def _is_bot(contributor: dict[str, Any]) -> bool:
    """Bots GitHub types as Bot, plus ones posing as users (`pyup-bot`, BOT_LOGINS)."""
    login = str(contributor.get("login") or "").lower()
    return (
        contributor.get("type") == "Bot"
        or login.endswith(("[bot]", "-bot"))
        or login in get_settings().bot_logins
    )


def _last_page(link: str | None) -> int | None:
    last = parse_link_header(link).get("last")
    if not last:
        return None
    match = re.search(r"[?&]page=(\d+)", last)
    return int(match.group(1)) if match else None


async def _contributors(
    fetcher: RestFetcher, full_name: str
) -> tuple[int | None, int | None, list[dict[str, Any]], str | None]:
    """(people count, GitHub's own count, the humans on the first page, why unknown).

    GitHub's own count is what `/repos/{owner}/{repo}/contributors` lists, bots
    included, so anyone can check the report against that endpoint directly.

    The first page holds the top 100 by commits, which is what "most active" needs.
    When there are more, one extra request with `per_page=1` makes the last page
    number equal to the total. Bots are left out of the list and, as far as the
    first page shows them, out of the count.
    """
    path = f"/repos/{full_name}/contributors"
    try:
        first = await fetcher.get(path, params={"per_page": 100}, conditional=False)
    except ResourceTooLargeError:
        return None, None, [], "too many contributors for GitHub to list"
    rows = [c for c in (first.payload or []) if isinstance(c, dict)]
    humans = [c for c in rows if not _is_bot(c)]
    bots = len(rows) - len(humans)
    if "next" not in parse_link_header(first.link):
        return len(humans), len(rows), humans, None
    counted = await fetcher.get(path, params={"per_page": 1}, conditional=False)
    total = _last_page(counted.link)
    return (total - bots if total else None), total, humans, None


async def _weekly_commits(
    fetcher: RestFetcher,
    full_name: str,
    sleep: Callable[[float], Awaitable[None]],
) -> list[int] | None:
    """Commits per week for the last 52 weeks, oldest first, or None if not ready."""
    for attempt in range(STATS_ATTEMPTS):
        result = await fetcher.get(f"/repos/{full_name}/stats/participation", conditional=False)
        if result.status_code == 202:
            await sleep(STATS_WAIT_SECONDS * (attempt + 1))
            continue
        weeks = (result.payload or {}).get("all") if isinstance(result.payload, dict) else None
        if isinstance(weeks, list) and all(isinstance(w, int) for w in weeks):
            return list(weeks)
        return None
    return None


CALENDAR_QUERY = """
query($login: String!) {
  user(login: $login) {
    contributionsCollection { contributionCalendar { totalContributions } }
  }
}
"""


async def _calendar_total(graphql: GraphqlClient | None, login: str) -> int | None:
    """A user's public contributions in the last year, as their profile shows it."""
    if graphql is None:
        return None
    try:
        result = await graphql.execute(CALENDAR_QUERY, {"login": login})
    except TokenRevokedError, RateLimitExceededError:
        raise
    except GithubError:
        return None
    user = result.data.get("user") or {}
    calendar = (user.get("contributionsCollection") or {}).get("contributionCalendar") or {}
    total = calendar.get("totalContributions")
    return total if isinstance(total, int) else None


async def _analyse_repo(
    fetcher: RestFetcher,
    repo: dict[str, Any],
    sleep: Callable[[float], Awaitable[None]],
) -> dict[str, Any]:
    full_name = str(repo["full_name"])
    out: dict[str, Any] = {
        "name": repo.get("name"),
        "full_name": full_name,
        "html_url": repo.get("html_url"),
        "language": repo.get("language"),
        "stars": repo.get("stargazers_count", 0),
        "forks": repo.get("forks_count", 0),
        "archived": bool(repo.get("archived")),
        "pushed_at": repo.get("pushed_at"),
        "contributors": None,
        "contributors_github": None,
        "contributions": 0,
        "note": None,
    }
    try:
        count, raw, humans, why = await _contributors(fetcher, full_name)
        out["contributors"] = count
        out["contributors_github"] = raw
        out["contributions"] = sum(int(c.get("contributions") or 0) for c in humans)
        out["note"] = why
        out["_humans"] = humans
        out["weekly_commits"] = await _weekly_commits(fetcher, full_name, sleep)
    except ResourceNotFoundError:
        out["note"] = "not found (deleted or made private)"
        out["_humans"] = []
        out["weekly_commits"] = None
    return out


def _summarise(
    profile: dict[str, Any],
    listed: list[dict[str, Any]],
    truncated: bool,
    analysed: list[dict[str, Any]],
    calendar: int | None,
) -> dict[str, Any]:
    own = [r for r in listed if not r.get("fork")]
    languages = Counter(str(r.get("language")) for r in own if r.get("language"))
    people: dict[str, dict[str, Any]] = {}
    for repo in analysed:
        for c in repo.pop("_humans", []):
            login = str(c.get("login"))
            entry = people.setdefault(
                login,
                {
                    "login": login,
                    "avatar_url": c.get("avatar_url"),
                    "contributions": 0,
                    "repos": 0,
                },
            )
            entry["contributions"] += int(c.get("contributions") or 0)
            entry["repos"] += 1
    weekly = [0] * 52
    weeks_known = 0
    for repo in analysed:
        series = repo.pop("weekly_commits", None)
        if series and len(series) == 52:
            weeks_known += 1
            weekly = [a + b for a, b in zip(weekly, series, strict=True)]
    counts = [r["contributors"] for r in analysed if isinstance(r["contributors"], int)]
    return {
        "login": profile.get("login"),
        "name": profile.get("name"),
        "kind": profile.get("type"),
        "avatar_url": profile.get("avatar_url"),
        "html_url": profile.get("html_url"),
        "public_repos": profile.get("public_repos"),
        "listed_repos": len(listed),
        "list_truncated": truncated,
        "forks": len(listed) - len(own),
        "analysed_repos": len(analysed),
        "multi_contributor_repos": sum(1 for n in counts if n >= 2),
        "median_contributors": _median(counts),
        "max_contributors": max(counts) if counts else None,
        "unique_contributors": len(people),
        "total_contributions": sum(r["contributions"] for r in analysed),
        "calendar_contributions": calendar,
        "languages": [{"language": k, "repos": v} for k, v in languages.most_common()],
        "top_contributors": sorted(people.values(), key=lambda p: -p["contributions"])[:15],
        "weekly_commits": weekly if weeks_known else None,
        "weekly_repos": weeks_known,
        "repos": analysed,
    }


def _median(values: list[int]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    mid = len(ordered) // 2
    return float(ordered[mid]) if len(ordered) % 2 else (ordered[mid - 1] + ordered[mid]) / 2


async def analyse_target(
    fetcher: RestFetcher,
    target: Target,
    *,
    max_repos: int,
    graphql: GraphqlClient | None = None,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> dict[str, Any]:
    """Everything the report shows for one line of the list.

    Token and rate-limit failures propagate: they end the whole report, not one
    row. Anything else about this account becomes its `error` and the report goes on.
    """
    try:
        profile = (await fetcher.get(f"/users/{target.login}", conditional=False)).payload or {}
        listed: list[dict[str, Any]] = []
        truncated = False
        if target.repo:
            repo = (
                await fetcher.get(f"/repos/{target.login}/{target.repo}", conditional=False)
            ).payload
            listed = [repo]
        else:
            async for page in paginate(
                fetcher,
                f"/users/{target.login}/repos",
                params={"type": "owner", "sort": "pushed", "per_page": 100},
                max_pages=MAX_REPO_LIST_PAGES,
                conditional=False,
            ):
                listed.extend(r for r in page.items if isinstance(r, dict))
                truncated = truncated or page.truncated
        candidates = sorted(
            (r for r in listed if not r.get("fork") or target.repo),
            key=lambda r: str(r.get("pushed_at") or ""),
            reverse=True,
        )[:max_repos]
        gate = asyncio.Semaphore(REPO_CONCURRENCY)

        async def one(repo: dict[str, Any]) -> dict[str, Any]:
            async with gate:
                return await _analyse_repo(fetcher, repo, sleep)

        analysed = list(await asyncio.gather(*(one(r) for r in candidates)))
        calendar = (
            await _calendar_total(graphql, str(profile.get("login") or target.login))
            if profile.get("type") == "User" and not target.repo
            else None
        )
    except ResourceNotFoundError:
        return {"login": target.login, "target": target.key, "error": "not found on GitHub"}
    except TokenRevokedError, RateLimitExceededError:
        raise
    except GithubError as exc:
        log.warning("account_report_target_failed", target=target.key, error=str(exc))
        return {"login": target.login, "target": target.key, "error": "GitHub request failed"}
    summary = _summarise(profile, listed, truncated, analysed, calendar)
    summary["target"] = target.key
    summary["error"] = None
    return summary

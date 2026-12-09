"""Account reports: parsing a list, the figures for one account, and the endpoint."""

import asyncio
from typing import Any

import httpx
import pytest
import respx

from app.github.budget import RateLimitBudget
from app.github.cache import NullEtagStore
from app.github.rest import RestFetcher
from app.routers.accounts import reset_reports
from app.services.accounts import Target, analyse_target, parse_targets
from tests.github_mocks import rate_limit_headers
from tests.test_repositories import mock_sign_in, sign_in

# --- parsing -------------------------------------------------------------------


def test_parses_the_professors_csv_shape() -> None:
    text = "".join(f"https://github.com/{x} \r\n" for x in ("pallets", "encode", "tiangolo"))
    parsed = parse_targets(text)
    assert [t.key for t in parsed.targets] == ["pallets", "encode", "tiangolo"]
    assert parsed.rejected == []


def test_accepts_every_reasonable_form_and_drops_duplicates() -> None:
    text = "\n".join(
        [
            "﻿url",  # a header row, with a spreadsheet's BOM
            "github.com/encode/httpx.git",
            "https://www.github.com/pallets/flask/tree/main",
            "@sindresorhus",
            "astral-sh/ruff",
            "Team 5, https://github.com/fyreplace2/SimpLIST-Groceries",
            "ENCODE/HTTPX",
            "https://gitlab.com/someone",
            "https://github.com/settings",
            "# a comment",
            "",
        ]
    )
    parsed = parse_targets(text)
    assert [t.key for t in parsed.targets] == [
        "encode/httpx",
        "pallets/flask",
        "sindresorhus",
        "astral-sh/ruff",
        "fyreplace2/SimpLIST-Groceries",
    ]
    reasons = {r.text: r.reason for r in parsed.rejected}
    assert reasons["https://gitlab.com/someone"] == "not a github.com address"
    assert reasons["https://github.com/settings"] == "not a GitHub account name"


def test_rejects_logins_github_would_not_allow() -> None:
    parsed = parse_targets("-bad\nbad-\na--b\nok-name")
    assert [t.key for t in parsed.targets] == ["ok-name"]
    assert len(parsed.rejected) == 3


# --- one account -----------------------------------------------------------------


def _repo(
    name: str, *, pushed: str, language: str | None = "Python", fork: bool = False
) -> dict[str, Any]:
    return {
        "name": name,
        "full_name": f"acme/{name}",
        "html_url": f"https://github.com/acme/{name}",
        "language": language,
        "stargazers_count": 3,
        "forks_count": 1,
        "archived": False,
        "fork": fork,
        "pushed_at": pushed,
    }


def _person(login: str, n: int, kind: str = "User") -> dict[str, Any]:
    return {"login": login, "type": kind, "contributions": n, "avatar_url": None}


def _fetcher(http: httpx.AsyncClient) -> RestFetcher:
    return RestFetcher(http=http, token="t", budget=RateLimitBudget(floor=0), store=NullEtagStore())


async def _no_sleep(_: float) -> None:
    return None


def _ok(payload: Any, **headers: str) -> httpx.Response:
    return httpx.Response(200, json=payload, headers={**rate_limit_headers(), **headers})


@respx.mock
async def test_an_organisation_gets_every_figure_the_report_shows() -> None:
    respx.get("https://api.github.com/users/acme").mock(
        return_value=_ok(
            {"login": "acme", "type": "Organization", "public_repos": 4, "name": "Acme"}
        )
    )
    respx.get("https://api.github.com/users/acme/repos").mock(
        return_value=_ok(
            [
                _repo("big", pushed="2026-12-01"),
                _repo("solo", pushed="2026-11-01", language="Go"),
                _repo("old", pushed="2020-01-01"),
                _repo("forked", pushed="2026-12-05", fork=True),
            ]
        )
    )
    # big: more than one page of contributors, so the count comes from rel="last".
    respx.get(
        "https://api.github.com/repos/acme/big/contributors", params={"per_page": "100"}
    ).mock(
        return_value=_ok(
            [
                _person("ann", 50),
                _person("bob", 20),
                _person("dependabot[bot]", 9, "Bot"),
                _person("pyup-bot", 8),
                _person("codecov", 2),
            ],
            link='<https://api.github.com/x?per_page=100&page=2>; rel="next"',
        )
    )
    respx.get("https://api.github.com/repos/acme/big/contributors", params={"per_page": "1"}).mock(
        return_value=_ok(
            [_person("ann", 50)],
            link='<https://api.github.com/x?per_page=1&page=2>; rel="next", '
            '<https://api.github.com/x?per_page=1&page=140>; rel="last"',
        )
    )
    respx.get("https://api.github.com/repos/acme/solo/contributors").mock(
        return_value=_ok([_person("ann", 7)])
    )
    participation = respx.get("https://api.github.com/repos/acme/big/stats/participation")
    participation.side_effect = [
        httpx.Response(202, json={}, headers=rate_limit_headers()),
        _ok({"all": [1] * 52, "owner": [0] * 52}),
    ]
    respx.get("https://api.github.com/repos/acme/solo/stats/participation").mock(
        return_value=_ok({"all": [0] * 51 + [4], "owner": [0] * 52})
    )

    async with httpx.AsyncClient() as http:
        result = await analyse_target(_fetcher(http), Target("acme"), max_repos=2, sleep=_no_sleep)

    assert result["error"] is None
    assert result["kind"] == "Organization"
    assert result["public_repos"] == 4
    assert result["listed_repos"] == 4 and result["forks"] == 1
    # The two most recently pushed non-forks; the fork and the stale one are skipped.
    assert [r["name"] for r in result["repos"]] == ["big", "solo"]
    assert result["analysed_repos"] == 2
    big, solo = result["repos"]
    assert big["contributors"] == 137  # 140 less the three bots seen on page one
    assert big["contributors_github"] == 140  # what the contributors endpoint itself says
    assert big["contributions"] == 70
    assert solo["contributors"] == 1 and solo["contributors_github"] == 1
    assert result["multi_contributor_repos"] == 1
    assert result["total_contributions"] == 77
    assert result["unique_contributors"] == 2
    assert result["top_contributors"][0] == {
        "login": "ann",
        "avatar_url": None,
        "contributions": 57,
        "repos": 2,
    }
    assert {lang["language"]: lang["repos"] for lang in result["languages"]} == {
        "Python": 2,
        "Go": 1,
    }
    assert result["weekly_commits"][-1] == 5 and result["weekly_commits"][0] == 1
    assert result["weekly_repos"] == 2
    assert participation.call_count == 2


@respx.mock
async def test_an_unknown_account_is_a_row_with_an_error_not_a_failed_report() -> None:
    respx.get("https://api.github.com/users/nobody-here").mock(
        return_value=httpx.Response(404, json={}, headers=rate_limit_headers())
    )
    async with httpx.AsyncClient() as http:
        result = await analyse_target(
            _fetcher(http), Target("nobody-here"), max_repos=5, sleep=_no_sleep
        )
    assert result == {
        "login": "nobody-here",
        "target": "nobody-here",
        "error": "not found on GitHub",
    }


# --- endpoint --------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _fresh_reports() -> None:
    reset_reports()


async def _wait_until_done(client: httpx.AsyncClient, report_id: str) -> dict[str, Any]:
    for _ in range(100):
        body: dict[str, Any] = (await client.get(f"/api/accounts/reports/{report_id}")).json()
        if body["status"] != "running":
            return body
        await asyncio.sleep(0.02)
    raise AssertionError("report never finished")


@respx.mock
async def test_signed_out_cannot_start_a_report(client: httpx.AsyncClient) -> None:
    response = await client.post("/api/accounts/reports", json={"text": "encode"})
    assert response.status_code == 401


@respx.mock
async def test_a_list_with_no_accounts_is_refused_with_the_reasons(
    client: httpx.AsyncClient,
) -> None:
    mock_sign_in()
    await sign_in(client)
    response = await client.post("/api/accounts/reports", json={"text": "https://gitlab.com/a\n"})
    assert response.status_code == 422
    assert "not a github.com address" in response.json()["detail"]


@respx.mock
async def test_a_report_runs_to_completion_and_only_its_owner_can_read_it(
    client: httpx.AsyncClient, client_factory: Any
) -> None:
    mock_sign_in()
    await sign_in(client)
    respx.get("https://api.github.com/users/acme").mock(
        return_value=_ok({"login": "acme", "type": "Organization", "public_repos": 0})
    )
    respx.get("https://api.github.com/users/acme/repos").mock(return_value=_ok([]))

    started = await client.post(
        "/api/accounts/reports",
        json={"text": "https://github.com/acme\nnot a url at all!", "max_repos": 5},
    )
    assert started.status_code == 202
    body = started.json()
    assert body["total"] == 1
    assert body["rejected"][0]["line"] == 2

    done = await _wait_until_done(client, body["id"])
    assert done["status"] == "done"
    assert done["done"] == 1
    assert done["accounts"][0]["login"] == "acme"
    assert done["accounts"][0]["analysed_repos"] == 0

    # A different browser (no session) sees nothing, and an unknown id is a 404.
    async with client_factory() as stranger:
        assert (await stranger.get(f"/api/accounts/reports/{body['id']}")).status_code == 401
    assert (await client.get("/api/accounts/reports/nope")).status_code == 404

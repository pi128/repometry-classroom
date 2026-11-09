"""Owner/name are GitHub path segments, never URL fragments."""

import httpx
import pytest
import respx

from tests.test_repositories import limits, mock_sign_in, repo_payload, sign_in


@pytest.mark.parametrize(
    "owner,name",
    [
        ("../../user", "repo"),
        ("encode", "httpx?x=1"),
        ("a/b", "repo"),
        ("encode", "a#b"),
        ("encode", "%2e%2e"),
        ("encode", ".."),
        ("encode", "."),
        ("-owner", "repo"),
        ("owner-", "repo"),
        ("a--b", "repo"),
        ("a" * 40, "repo"),
        ("a", "r" * 101),
        ("https://attacker.invalid", "repo"),
        ("a\\b", "repo"),
        ("a", "a b"),
        ("a_b", "repo"),
    ],
)
@respx.mock
async def test_invalid_segments_rejected_before_github(
    client: httpx.AsyncClient, owner: str, name: str
) -> None:
    mock_sign_in()
    await sign_in(client)
    requests_before = respx.calls.call_count
    respx.get(url__regex=r"https://api.github.com/.*").respond(404)
    response = await client.post("/api/repositories", json={"owner": owner, "name": name})
    assert response.status_code == 422
    assert respx.calls.call_count == requests_before


@pytest.mark.parametrize("owner,name", [("A-b9", "my.repo_2-"), ("a", "r" * 100)])
@respx.mock
async def test_valid_github_segments_still_work(
    client: httpx.AsyncClient, owner: str, name: str
) -> None:
    mock_sign_in()
    await sign_in(client)
    payload = repo_payload(name=name)
    payload["owner"] = {"login": owner}
    route = respx.get(f"https://api.github.com/repos/{owner}/{name}").respond(
        200, json=payload, headers=limits()
    )
    response = await client.post("/api/repositories", json={"owner": owner, "name": name})
    assert response.status_code == 201
    assert route.call_count == 1

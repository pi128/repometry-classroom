"""Classes: importing a list of student repositories and seeing them together."""

import httpx
import pytest
import respx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import GithubActor, User
from app.routers.courses import parse_import
from tests.test_repositories import limits, mock_sign_in, sign_in


def payload(owner: str, name: str, *, private: bool = False) -> dict[str, object]:
    return {
        "node_id": f"R_{owner}_{name}",
        "name": name,
        "owner": {"login": owner},
        "default_branch": "main",
        "private": private,
        "description": None,
    }


def mock_repo(owner: str, name: str, *, private: bool = False, missing: bool = False) -> None:
    route = respx.get(f"https://api.github.com/repos/{owner}/{name}")
    if missing:
        route.mock(
            return_value=httpx.Response(404, json={"message": "Not Found"}, headers=limits())
        )
    else:
        route.mock(
            return_value=httpx.Response(
                200, json=payload(owner, name, private=private), headers=limits()
            )
        )


async def make_course(client: httpx.AsyncClient, name: str = "CS 4850 Fall 2026") -> int:
    response = await client.post("/api/courses", json={"name": name})
    assert response.status_code == 201
    return int(response.json()["id"])


# --- parsing -----------------------------------------------------------------


def test_parse_accepts_urls_bare_names_and_labels_on_either_side() -> None:
    lines = parse_import(
        "SP-12 Chess AI, https://github.com/chess-team/chess-ai\n"
        "https://github.com/RepoMetry/github-analyzer.git\tSP-29 GitHub Analyzer\n"
        "octo/widgets\n"
        "github.com/acme/site/tree/main/docs | SP-3\n"
    )
    assert [(p.owner, p.name, p.label, p.problem) for p in lines] == [
        ("chess-team", "chess-ai", "SP-12 Chess AI", None),
        ("RepoMetry", "github-analyzer", "SP-29 GitHub Analyzer", None),
        ("octo", "widgets", None, None),
        ("acme", "site", "SP-3", None),
    ]


def test_parse_explains_lines_it_cannot_use() -> None:
    lines = parse_import(
        "# comment\n\nteam,repository\nhttps://github.com/some-org\nhttps://repometry.github.io/\n"
    )
    assert [p.line for p in lines] == [3, 4, 5]
    assert lines[0].problem == "No GitHub repository found on this line."
    assert lines[1].problem is not None and "organisation" in lines[1].problem
    assert lines[2].problem is not None and "repometry/repometry.github.io" in lines[2].problem


def test_parse_keeps_line_numbers_for_the_report() -> None:
    lines = parse_import("\n\na/b\n\nc/d\n")
    assert [(p.line, p.owner) for p in lines] == [(3, "a"), (5, "c")]


# --- classes -----------------------------------------------------------------


@respx.mock
async def test_import_reports_every_line_and_adds_what_it_can(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    mock_sign_in()
    await sign_in(client)
    course_id = await make_course(client)
    mock_repo("team-a", "app")
    mock_repo("team-b", "secret", private=True)
    mock_repo("team-c", "gone", missing=True)

    response = await client.post(
        f"/api/courses/{course_id}/import",
        json={
            "text": "SP-1 Alpha, https://github.com/team-a/app\n"
            "team-a/app\n"
            "team-b/secret\n"
            "https://github.com/team-c/gone\n"
            "https://team-d.github.io\n"
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["added"] == 1
    assert [r["status"] for r in body["results"]] == [
        "added",
        "already_in_class",
        "private",
        "not_found",
        "invalid",
    ]
    assert body["results"][0]["label"] == "SP-1 Alpha"
    assert await db_session.scalar(text("SELECT count(*) FROM course_repositories")) == 1
    assert await db_session.scalar(text("SELECT label FROM course_repositories")) == "SP-1 Alpha"

    listed = (await client.get("/api/courses")).json()
    assert listed == [
        {
            "id": course_id,
            "name": "CS 4850 Fall 2026",
            "repositories": 1,
            "created_at": listed[0]["created_at"],
        }
    ]


@respx.mock
async def test_import_syncs_new_repositories_one_after_another(
    client: httpx.AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.config import get_settings
    from app.routers import courses as router

    batches: list[list[int]] = []

    async def record(ids: list[int], **_: object) -> None:
        batches.append(list(ids))

    monkeypatch.setattr(router, "sync_in_order", record)
    monkeypatch.setenv("SYNC_ENABLED", "true")
    get_settings.cache_clear()
    mock_sign_in()
    await sign_in(client)
    course_id = await make_course(client)
    mock_repo("team-a", "app")
    mock_repo("team-b", "app")

    response = await client.post(
        f"/api/courses/{course_id}/import", json={"text": "team-a/app\nteam-b/app\n"}
    )

    ids = [r["repository_id"] for r in response.json()["results"]]
    assert batches == [ids]


@respx.mock
async def test_import_refuses_an_oversized_list(client: httpx.AsyncClient) -> None:
    mock_sign_in()
    await sign_in(client)
    course_id = await make_course(client)
    text_body = "\n".join(f"o/r{i}" for i in range(201))

    response = await client.post(f"/api/courses/{course_id}/import", json={"text": text_body})

    assert response.status_code == 422


@respx.mock
async def test_class_hub_shows_each_repository_with_its_label(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    mock_sign_in()
    await sign_in(client)
    course_id = await make_course(client)
    mock_repo("team-b", "app")
    mock_repo("team-a", "app")
    mock_repo("loose", "repo")
    await client.post(
        f"/api/courses/{course_id}/import",
        json={"text": "SP-2 Bravo team-b/app\nSP-1 Alpha team-a/app\nloose/repo\n"},
    )

    response = await client.get(f"/api/courses/{course_id}/hub")

    assert response.status_code == 200
    body = response.json()
    assert body["course"]["repositories"] == 3
    assert body["hidden"] == 0
    assert [(r["label"], r["owner"]) for r in body["repositories"]] == [
        ("SP-1 Alpha", "team-a"),
        ("SP-2 Bravo", "team-b"),
        (None, "loose"),
    ]
    first = body["repositories"][0]
    assert first["contributors"] == []
    assert first["commits"] == 0 and first["prs_opened"] == 0 and first["reviews"] == 0
    assert first["last_synced_at"] is None


@respx.mock
async def test_removing_a_repository_from_a_class_keeps_the_repository(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    mock_sign_in()
    await sign_in(client)
    course_id = await make_course(client)
    mock_repo("team-a", "app")
    imported = await client.post(f"/api/courses/{course_id}/import", json={"text": "team-a/app"})
    repo_id = imported.json()["results"][0]["repository_id"]

    response = await client.delete(f"/api/courses/{course_id}/repositories/{repo_id}")

    assert response.status_code == 204
    assert await db_session.scalar(text("SELECT count(*) FROM course_repositories")) == 0
    assert await db_session.scalar(text("SELECT count(*) FROM repositories")) == 1


@respx.mock
async def test_rename_and_delete_a_class(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    mock_sign_in()
    await sign_in(client)
    course_id = await make_course(client)

    renamed = await client.patch(f"/api/courses/{course_id}", json={"name": "Section 02"})
    deleted = await client.delete(f"/api/courses/{course_id}")

    assert renamed.json()["name"] == "Section 02"
    assert deleted.status_code == 204
    assert await db_session.scalar(text("SELECT count(*) FROM courses")) == 0


@respx.mock
async def test_a_class_belongs_to_the_person_who_made_it(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    mock_sign_in()
    await sign_in(client)
    course_id = await make_course(client)
    actor = GithubActor(github_node_id="U_someone_else", login="someone-else")
    db_session.add(actor)
    await db_session.flush()
    other_user = User(github_actor_id=actor.id)
    db_session.add(other_user)
    await db_session.flush()
    other = other_user.id
    await db_session.execute(text("UPDATE courses SET user_id = :u"), {"u": other})
    await db_session.commit()

    assert (await client.get(f"/api/courses/{course_id}/hub")).status_code == 404
    assert (await client.delete(f"/api/courses/{course_id}")).status_code == 404
    assert (await client.get("/api/courses")).json() == []


async def test_classes_require_sign_in(client: httpx.AsyncClient) -> None:
    assert (await client.get("/api/courses")).status_code == 401

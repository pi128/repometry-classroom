"""The recorder must not overwrite a good recording with an HTTP error body."""

import gzip
import json
import runpy
import sys
from pathlib import Path

import httpx
import pytest
import respx

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "record_fixture.py"
BASE = "https://api.github.com/repos/pydantic/pydantic"


def setup_recorder(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    router: respx.MockRouter,
    extend: bool,
) -> tuple[Path, Path]:
    script = tmp_path / "api" / "scripts" / SCRIPT.name
    script.parent.mkdir(parents=True)
    script.write_text(SCRIPT.read_text())
    output = tmp_path / "api" / "tests" / "fixtures" / "pydantic-pydantic.json.gz"
    output.parent.mkdir(parents=True)
    output.write_bytes(gzip.compress(json.dumps({"original": True}).encode()))
    monkeypatch.setenv("GH_TOKEN", "fixture-recorder-test-token")
    monkeypatch.setattr(sys, "argv", [str(script), *(["--extend"] if extend else [])])
    monkeypatch.setattr(sys, "path", sys.path.copy())
    router.get(BASE).respond(200, json={"default_branch": "main"})
    router.get(f"{BASE}/languages").respond(200, json={"Python": 10})
    router.get(f"{BASE}/contributors", params={"anon": "1", "per_page": "100"}).respond(
        200,
        json=[{"login": "alice", "contributions": 1}],
        headers={"Link": f'<{BASE}/contributors?page=2>; rel="next"'},
    )
    router.get(f"{BASE}/contributors?page=2").respond(
        200, json=[{"login": "bob", "contributions": 2}]
    )
    router.get(f"{BASE}/issues").respond(200, json=[])
    router.get(f"{BASE}/commits").respond(200, json=[])
    router.post("https://api.github.com/graphql").respond(
        200,
        json={
            "data": {
                "rateLimit": {"cost": 1},
                "repository": {"pullRequests": {"nodes": [], "pageInfo": {"hasNextPage": False}}},
            }
        },
    )
    return script, output


@pytest.mark.parametrize(
    ("extend", "failed_url"),
    [
        (False, BASE),
        (False, f"{BASE}/issues"),
        (False, f"{BASE}/commits"),
        (True, f"{BASE}/languages"),
        (True, f"{BASE}/contributors"),
        (True, f"{BASE}/contributors?page=2"),
    ],
)
@pytest.mark.respx(assert_all_called=False)
def test_rest_failure_preserves_recording(
    monkeypatch: pytest.MonkeyPatch,
    respx_mock: respx.MockRouter,
    tmp_path: Path,
    extend: bool,
    failed_url: str,
) -> None:
    script, output = setup_recorder(tmp_path, monkeypatch, respx_mock, extend)
    original = output.read_bytes()
    if failed_url == f"{BASE}/contributors":
        respx_mock.get(failed_url, params={"anon": "1", "per_page": "100"}).respond(
            503, json={"message": "Service unavailable"}
        )
    else:
        respx_mock.get(failed_url).respond(503, json={"message": "Service unavailable"})

    with pytest.raises(httpx.HTTPStatusError):
        runpy.run_path(str(script), run_name="__main__")

    assert output.read_bytes() == original


@pytest.mark.parametrize("extend", [False, True])
@pytest.mark.respx(assert_all_called=False)
def test_successful_recording(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    respx_mock: respx.MockRouter,
    extend: bool,
) -> None:
    script, output = setup_recorder(tmp_path, monkeypatch, respx_mock, extend)

    if extend:
        with pytest.raises(SystemExit) as stopped:
            runpy.run_path(str(script), run_name="__main__")
        assert stopped.value.code == 0
    else:
        runpy.run_path(str(script), run_name="__main__")

    recorded = json.loads(gzip.decompress(output.read_bytes()))
    if extend:
        assert recorded["original"] is True
        assert recorded["languages"] == {"Python": 10}
        assert [person["login"] for person in recorded["contributors"]] == ["alice", "bob"]
    else:
        assert recorded["repository"] == {"default_branch": "main"}
        assert recorded["issues"] == []
        assert recorded["commits"] == []

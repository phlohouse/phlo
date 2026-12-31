"""What the chat may read of a project, what it offers, and what a click on an offer does."""

from __future__ import annotations

import json
import sys
from collections import OrderedDict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from phlo.asks import AskStore
from phlo.hostjobs import store
from security_test_support import authenticated_client

from phlo_api.api import operation_controls

BEFORE = "import phlo\n"
AFTER = "import phlo\n\nx = 1\n"
ADMIN = "test:admin"
NOT_DONE = {"dismissed": False, "change": None, "job": None, "why": "It helps."}
FILE = {
    "path": "domains/shop.py",
    "model": None,
    "before": BEFORE,
    "content": AFTER,
    "added": 2,
    "removed": 0,
}


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(operation_controls, "_RATE_LIMITS", OrderedDict())
    monkeypatch.setattr(operation_controls, "get_authorization_mode", lambda: "required")
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setenv(
        "PHLO_V1_ENVIRONMENTS",
        json.dumps({"dev": {"dagster_location": "phlo", "nessie_ref": "main"}}),
    )
    for path, text in {
        "phlo.yaml": "name: shop\n",
        "domains/shop.py": "import phlo\npassword = 'hunter2hunter2'\n",
        "source/2026-12-20.csv": "id,name\n1,Ada\n",
        ".phlo/secrets/.env": "KEY=x\n",
    }.items():
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(text)
    _helper(tmp_path)
    _here(monkeypatch, None)
    return tmp_path


def _helper(root: Path) -> None:
    state = store.HelperState(seen_at=datetime.now(UTC), version="1", process=1)
    store.write_private(root / store.RECORDS / "helper.json", state.model_dump_json())


def _here(monkeypatch: pytest.MonkeyPatch, why_not: str | None) -> None:
    """Whether the page is open at the lakehouse's own computer."""
    for name in ("v1_assistant_acts", "v1_host_jobs"):
        module = sys.modules[f"phlo_api.api.{name}"]
        if hasattr(module, "why_not_from_here"):
            monkeypatch.setattr(module, "why_not_from_here", lambda *_: why_not)


def _offered(root: Path, *offers: dict[str, Any], person: str = ADMIN) -> str:
    asks = AskStore(root)
    ask = asks.begin(
        env="dev",
        kind="chat",
        person=person,
        role=None,
        chat="c1",
        given={"text": "Fix it"},
        provider="own",
        model="words",
    )
    result = {"steps": [], "queries": [], "tables": [], "offers": [NOT_DONE | o for o in offers]}
    asks.end(ask, "done", said="Here.", result=result)
    return ask


def _press(client: TestClient, ask: str, what: str = "do", number: int = 0, **body: Any) -> Any:
    return client.post(f"/api/v1/assistant/asks/{ask}/offers/{number}/{what}?env=dev", json=body)


def test_what_flo_asked_by_itself_is_of_those_who_may_change_the_project(root: Path) -> None:
    analyst, admin = map(authenticated_client, ("analyst", "admin"))
    offer = {"kind": "models", "files": [FILE]}
    ask = _offered(root, offer, person="phlo:flo")
    someones = _offered(root, offer, person="test:ben")

    for one, statuses in ((ask, (404, 200)), (someones, (404, 404))):
        found = [c.get(f"/api/v1/assistant/asks/{one}?env=dev") for c in (analyst, admin)]
        assert tuple(answer.status_code for answer in found) == statuses
    assert _press(analyst, ask, "dismiss").status_code == 403
    assert _press(admin, ask, "dismiss").json()["result"]["offers"][0]["dismissed"]


def _finish(root: Path, job_id: str, state: Any, said: str | None = None) -> None:
    job = store.find(root, job_id)
    assert job is not None
    job.state, job.said = state, said
    store.keep(root, job)


# -- reading -------------------------------------------------------------------------------


def _get(client: TestClient, path: str) -> Any:
    return client.get(f"/api/v1/project-files{path}")


def test_who_may_read_which_files(root: Path) -> None:
    analyst, operator, admin = map(authenticated_client, ("analyst", "operator", "admin"))
    for path in ("?env=dev", "/text?env=dev&path=domains/shop.py", "/search?env=dev&text=phlo"):
        assert _get(analyst, path).status_code == 403
        assert _get(operator, path).status_code == 200
    # The rows of a source can be what the tables hide.
    data = "/text?env=dev&path=source/2026-12-20.csv"
    assert _get(operator, data).status_code == 403
    assert _get(admin, data).json()["lines"] == ["id,name", "1,Ada"]


def test_no_password_leaves_with_a_file(root: Path) -> None:
    admin = authenticated_client("admin")
    listed = _get(admin, "?env=dev").json()
    assert [(item["path"], item["code"]) for item in listed["items"] if not item["folder"]] == [
        ("phlo.yaml", True),
        ("domains/shop.py", True),
        ("source/2026-12-20.csv", False),
    ]
    assert _get(admin, "/text?env=dev&path=.phlo/secrets/.env").status_code == 404
    for path in ("/text?env=dev&path=domains/shop.py", "/search?env=dev&text=password"):
        found = _get(admin, path)
        assert "password" in found.text
        assert "hunter2" not in found.text


def test_a_long_file_is_read_in_parts(root: Path) -> None:
    (root / "long.py").write_text("\n".join(f"a{number} = 1" for number in range(1, 1001)))
    part = _get(authenticated_client("operator"), "/text?env=dev&path=long.py&first_line=401")
    assert (part.json()["line_count"], part.json()["lines"][0]) == (1000, "a401 = 1")
    assert len(part.json()["lines"]) == 400


# -- doing ---------------------------------------------------------------------------------


MODEL = {**FILE, "path": "sales.sql", "model": "sales"}


def test_someone_can_say_no_to_an_offer(root: Path) -> None:
    admin = authenticated_client("admin")
    ask = _offered(root, {"kind": "models", "files": [MODEL]})
    said = _press(admin, ask, "dismiss")
    assert said.status_code == 200, said.text
    assert said.json()["result"]["offers"][0]["dismissed"] is True
    for what in ("dismiss", "do"):
        assert _press(admin, ask, what).status_code == 409
    assert _press(admin, ask, "dismiss", number=1).status_code == 404


def test_an_offer_belongs_to_who_asked(root: Path) -> None:
    ask = _offered(root, {"kind": "models", "files": [MODEL]})
    for what in ("do", "dismiss"):
        refused = authenticated_client("admin").post(
            f"/api/v1/assistant/asks/{ask}/offers/0/{what}?env=dev",
            json={},
            headers={"X-Test-Subject": "test:someone-else"},
        )
        assert refused.status_code == 404


def test_a_request_is_not_decided_about_here(root: Path) -> None:
    ask = _offered(root, {"kind": "request", "title": "Run", "steps": [], "request": "a" * 32})
    assert _press(authenticated_client("admin"), ask).status_code == 409


def test_the_plain_route_runs_no_command(root: Path) -> None:
    for kind, details in (
        ("commands.run", {"command": "ls"}),
        ("files.write", {"path": "a.py", "was": "new", "content": "x"}),
    ):
        refused = authenticated_client("admin").post(
            "/api/v1/host-jobs", json={"kind": kind, "details": details}
        )
        assert refused.status_code in {400, 403, 404, 409, 422}, refused.text
    assert list(store.requests(root)) == []

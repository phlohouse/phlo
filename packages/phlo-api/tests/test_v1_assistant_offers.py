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
from phlo.project_files import digest
from security_test_support import authenticated_client

from phlo_api.api import operation_controls

BEFORE = "import phlo\n"
AFTER = "import phlo\n\nx = 1\n"
ADMIN = "test:admin"
NOT_DONE = {"change": None, "job": None, "undo_job": None, "why": "It helps."}
FILE = {
    "path": "workflows/shop.py",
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
        "workflows/shop.py": "import phlo\npassword = 'hunter2hunter2'\n",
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
    for path in ("?env=dev", "/text?env=dev&path=workflows/shop.py", "/search?env=dev&text=phlo"):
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
        ("source/2026-12-20.csv", False),
        ("workflows/shop.py", True),
    ]
    assert _get(admin, "/text?env=dev&path=.phlo/secrets/.env").status_code == 404
    for path in ("/text?env=dev&path=workflows/shop.py", "/search?env=dev&text=password"):
        found = _get(admin, path)
        assert "password" in found.text
        assert "hunter2" not in found.text


def test_a_long_file_is_read_in_parts(root: Path) -> None:
    (root / "long.py").write_text("\n".join(f"a{number} = 1" for number in range(1, 1001)))
    part = _get(authenticated_client("operator"), "/text?env=dev&path=long.py&first_line=401")
    assert (part.json()["line_count"], part.json()["lines"][0]) == (1000, "a401 = 1")
    assert len(part.json()["lines"]) == 400


# -- doing ---------------------------------------------------------------------------------


def test_a_click_does_what_was_kept_and_only_once(root: Path) -> None:
    admin = authenticated_client("admin")
    load = {
        "kind": "load",
        "tables": ["dlt_payments"],
        "first_day": "2026-12-20",
        "last_day": "2026-12-23",
        "onwards": True,
    }
    ask = _offered(root, {"kind": "command", "command": "python shop.py open"}, load)
    done = _press(admin, ask)
    assert done.status_code == 202, done.text
    first, second = done.json()["result"]["offers"]
    job = store.find(root, first["job"])
    assert job is not None
    assert (job.kind, job.details) == ("commands.run", {"command": "python shop.py open"})
    assert second["job"] is None
    assert _press(admin, ask).status_code == 409

    loads = _press(admin, ask, number=1).json()["result"]["offers"][1]
    job = store.find(root, loads["job"])
    assert job is not None
    assert (job.kind, job.details["tables"]) == ("runs.many", ["dlt_payments"])
    assert _press(admin, ask, number=2).status_code == 404
    # The record of what was asked for names who asked.
    log = (root / ".phlo/audit/operations.jsonl").read_text()
    assert "host_jobs.commands.run" in log and ADMIN in log


def test_what_did_not_work_can_be_tried_again(root: Path) -> None:
    admin = authenticated_client("admin")
    ask = _offered(root, {"kind": "command", "command": "ls"})
    first = _press(admin, ask).json()["result"]["offers"][0]["job"]
    _finish(root, first, "failed", "No.")
    again = _press(admin, ask)
    assert again.status_code == 202, again.text
    assert again.json()["result"]["offers"][0]["job"] != first


def test_a_file_is_changed_and_changed_back(root: Path) -> None:
    admin = authenticated_client("admin")
    ask = _offered(root, {"kind": "file", "files": [FILE]})
    assert _press(admin, ask, "undo").status_code == 409
    offer = _press(admin, ask).json()["result"]["offers"][0]
    job = store.find(root, offer["job"])
    assert job is not None
    # The text itself is not kept with the job.
    assert job.details == {"path": FILE["path"], "was": digest(BEFORE), "content": None}
    _finish(root, job.id, "done")
    undone = _press(admin, ask, "undo")
    assert undone.status_code == 202, undone.text
    back = store.find(root, undone.json()["result"]["offers"][0]["undo_job"])
    assert back is not None and back.details["was"] == digest(AFTER)
    assert _press(admin, ask, "undo").status_code == 409


def test_nobody_else_and_nowhere_else(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    command = {"kind": "command", "command": "ls"}
    ask = _offered(root, command)
    # It belongs to who asked, and takes the rights of who presses.
    assert (
        authenticated_client("admin")
        .post(
            f"/api/v1/assistant/asks/{ask}/offers/0/do?env=dev",
            json={},
            headers={"X-Test-Subject": "test:someone-else"},
        )
        .status_code
        == 404
    )
    theirs = _offered(root, command, person="test:operator")
    assert _press(authenticated_client("operator"), theirs).status_code == 403

    _here(monkeypatch, "Open Observatory there.")
    refused = _press(authenticated_client("admin"), ask)
    assert refused.status_code == 403
    assert "only at the lakehouse's own computer" in refused.text
    assert list(store.requests(root)) == []
    kept = AskStore(root).find(ask, ADMIN)
    assert kept is not None and kept.result is not None
    assert kept.result["offers"][0]["job"] is None


def test_a_request_from_a_page_elsewhere_is_seen_for_what_it_is(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.undo()
    monkeypatch.setattr(operation_controls, "get_authorization_mode", lambda: "required")
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(root))
    monkeypatch.setenv(
        "PHLO_V1_ENVIRONMENTS",
        json.dumps({"dev": {"dagster_location": "phlo", "nessie_ref": "main"}}),
    )
    ask = _offered(root, {"kind": "command", "command": "ls"})
    admin = authenticated_client("admin")
    for headers in ({"phlo-page-host": "lake.example.com"}, {"origin": "https://evil.example"}):
        refused = admin.post(
            f"/api/v1/assistant/asks/{ask}/offers/0/do?env=dev", json={}, headers=headers
        )
        assert refused.status_code == 403, refused.text
    assert list(store.requests(root)) == []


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

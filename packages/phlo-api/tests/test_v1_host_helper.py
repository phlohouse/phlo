"""An API on the lakehouse's computer can start the helper there, and one in a container cannot."""

import json
import subprocess
from collections import OrderedDict
from datetime import UTC, datetime

import pytest
from phlo.hostjobs import store
from phlo.hostjobs.helper import JOB_ENV
from security_test_support import authenticated_client

from phlo_api.api import operation_controls, v1_host_jobs

WHERE = "/api/v1/host-helper"


@pytest.fixture
def root(monkeypatch, tmp_path):
    monkeypatch.setattr(operation_controls, "_RATE_LIMITS", OrderedDict())
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setenv("PHLO_API_ON_HOST", "true")
    return tmp_path


def _phlo(monkeypatch, does):
    ran = []

    def run(command, **how):
        ran.append((command[1:], how["env"], how["cwd"]))
        return does(command)

    monkeypatch.setattr(v1_host_jobs.subprocess, "run", run)
    return ran


def test_it_starts_without_what_is_the_apis_own(root, monkeypatch):
    # The API's development mode would make every command of the helper an administrator's.
    monkeypatch.setenv("PHLO_DEV_MODE", "true")
    monkeypatch.setenv(JOB_ENV, "a" * 32)
    monkeypatch.setenv("MINE", "kept")
    # A secret that was swapped since the API started: its old value would win over the file.
    monkeypatch.setenv("POSTGRES_PASSWORD", "old")
    (root / ".phlo/secrets").mkdir(parents=True)
    (root / ".phlo/secrets/.env").write_text("POSTGRES_PASSWORD=new\n")

    def starts(command):
        state = store.HelperState(seen_at=datetime.now(UTC), version="1.2.3", process=1)
        store.write_private(root / store.RECORDS / "helper.json", state.model_dump_json())
        return subprocess.CompletedProcess(command, 0, "{}", "")

    ran = _phlo(monkeypatch, starts)
    answer = authenticated_client("admin").post(WHERE)
    assert (answer.status_code, answer.json()) == (200, {"running": True, "version": "1.2.3"})
    [(words, environment, where)] = ran
    assert (words, where) == (["-m", "phlo", "helper", "start", "--json"], root)
    assert environment["MINE"] == "kept"
    assert (
        not {"PHLO_DEV_MODE", "PHLO_API_ON_HOST", "POSTGRES_PASSWORD", JOB_ENV} & environment.keys()
    )
    assert "host_helper.start" in (root / ".phlo/audit/operations.jsonl").read_text()


def test_why_it_did_not_start_is_passed_on(root, monkeypatch):
    said = json.dumps({"errors": ["the helper is turned off in phlo.yaml"]})
    _phlo(monkeypatch, lambda command: subprocess.CompletedProcess(command, 1, "", f"x\n{said}"))
    answer = authenticated_client("admin").post(WHERE)
    assert (answer.status_code, "turned off in phlo.yaml" in answer.text) == (409, True)


@pytest.mark.parametrize("who", ["viewer", "analyst"])
def test_only_an_administrator_starts_it(root, monkeypatch, who):
    ran = _phlo(monkeypatch, lambda command: pytest.fail("it ran"))
    assert authenticated_client(who).post(WHERE).status_code == 403
    assert not ran


def test_one_in_a_container_says_where_to_start_it(root, monkeypatch):
    monkeypatch.delenv("PHLO_API_ON_HOST")
    _phlo(monkeypatch, lambda command: pytest.fail("it ran"))
    answer = authenticated_client("admin").post(WHERE)
    assert (answer.status_code, "phlo helper start" in answer.text) == (409, True)
    listed = authenticated_client("admin").get("/api/v1/host-terminals").json()
    assert listed["can_start_helper"] is False

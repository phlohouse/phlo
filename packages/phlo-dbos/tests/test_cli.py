"""``phlo materialize`` and ``phlo status`` in a real project folder, each in its own process."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time

import pytest

WORKFLOW = """
import time
from pathlib import Path

from phlo.capabilities import register_capability
from phlo.capabilities.specs import AssetSpec, MaterializeResult, RunSpec


def asset(key, deps=(), body=None):
    def build(context):
        with open("built.txt", "a") as log:
            log.write(f"{key} {context.routing.attempt}\\n")
        if body:
            body()
        yield MaterializeResult(metadata={"rows_inserted": 1})

    register_capability(
        "asset",
        AssetSpec(key=key, group="g", description=None, deps=list(deps), run=RunSpec(fn=build)),
    )


def wait():
    while not Path("go").exists():
        time.sleep(0.05)


def fail():
    raise ValueError("no good")


asset("first")
asset("second", ["first"], wait)
asset("broken", body=fail)
"""


@pytest.fixture
def project(tmp_path):
    (tmp_path / "phlo.yaml").write_text("name: shop\n", encoding="utf-8")
    (tmp_path / "workflows").mkdir()
    (tmp_path / "workflows" / "shop.py").write_text(WORKFLOW, encoding="utf-8")
    return tmp_path


def _start(project, *arguments: str) -> subprocess.Popen:
    environment = {**os.environ, "PHLO_ORCHESTRATOR": "dbos", "PHLO_PROJECT_PATH": str(project)}
    return subprocess.Popen(
        [sys.executable, "-c", "from phlo.cli.main import main; main()", *arguments],
        cwd=project,
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def _phlo(project, *arguments: str) -> tuple[int, str, str]:
    process = _start(project, *arguments)
    out, err = process.communicate(timeout=120)
    return process.returncode, out, err


def _built(project) -> list[str]:
    log = project / "built.txt"
    return log.read_text(encoding="utf-8").splitlines() if log.exists() else []


def _until_second_is_running(project) -> None:
    deadline = time.monotonic() + 90
    while not any(line.startswith("second") for line in _built(project)):
        assert time.monotonic() < deadline, "the second asset never started"
        time.sleep(0.1)


def test_a_killed_launch_resumes_without_repeating_finished_work(project):
    process = _start(project, "materialize", "first+")
    _until_second_is_running(project)
    process.kill()
    process.communicate()
    (project / "go").touch()
    code, out, err = _phlo(project, "materialize", "--resume", "--json")
    assert code == 0, err
    [run] = json.loads(out)["data"]["runs"]
    assert [asset["state"] for asset in run["assets"]] == ["success", "success"]
    assert _built(project) == ["first 1", "second 1", "second 2"]


@pytest.mark.skipif(sys.platform == "win32", reason="Windows cannot send another process Ctrl-C")
def test_ctrl_c_cancels_and_leaves_nothing_to_resume(project):
    process = _start(project, "materialize", "first+")
    _until_second_is_running(project)
    process.send_signal(signal.SIGINT)
    out, _err = process.communicate(timeout=60)
    assert process.returncode == 130
    assert "Cancelled" in out
    code, out, _err = _phlo(project, "materialize", "--resume")
    assert code == 0 and "Nothing was interrupted" in out


def test_failures_dry_runs_and_status_in_json(project):
    code, out, _err = _phlo(project, "materialize", "first,broken", "--json")
    answer = json.loads(out)
    assert code == 1
    assert answer["errors"] == [{"message": "broken: ValueError: no good"}] or (
        "broken: ValueError: no good" in str(answer["errors"])
    )
    code, out, _err = _phlo(project, "materialize", "first+", "--dry-run", "--json")
    assert json.loads(out)["data"]["runs"] == [{"partition": None, "assets": ["first", "second"]}]
    code, out, _err = _phlo(project, "status", "--json")
    data = json.loads(out)["data"]
    assert {row["asset"]: row["state"] for row in data["assets"]} == {
        "broken": "failed",
        "first": "success",
        "second": None,
    }
    code, _out, err = _phlo(project, "materialize", "nothing")
    assert code == 2 and "nothing" in err

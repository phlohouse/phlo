"""``phlo run`` and ``phlo status`` in a real project folder, each in its own process."""

from __future__ import annotations

import contextlib
import json
import logging
import os
import signal
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import phlo.telemetry as phlo_telemetry
import pytest
from click.testing import CliRunner
from phlo.capabilities.registry import get_capability_registry
from phlo.cli.commands.why import why_cmd
from phlo.cli.contract import PhloGroup

from phlo_dbos.cli import backfill, run_assets, worker
from phlo_dbos.cli import status as status_cmd
from phlo_dbos.settings import get_settings


def _dbos_cli() -> PhloGroup:
    """Isolated Click group bound to DBOS commands, avoiding global ``phlo_cli`` cache."""
    group = PhloGroup(name="phlo")
    group.add_command(run_assets, "run")
    group.add_command(backfill, "backfill")
    group.add_command(status_cmd, "status")
    group.add_command(worker, "worker")
    group.add_command(why_cmd, "why")
    return group


PIPELINE = """
import time
from pathlib import Path

from phlo.capabilities import register_capability
from phlo.capabilities.specs import AssetSpec, MaterializeResult, PartitionSpec, RunSpec


def asset(key, deps=(), body=None, body_with_context=None, partitions=None):
    def build(context):
        with open("built.txt", "a") as log:
            log.write(f"{key} {context.routing.attempt}\\n")
        if body:
            body()
        if body_with_context:
            body_with_context(context)
        yield MaterializeResult(metadata={"rows_inserted": 1})

    register_capability(
        "asset",
        AssetSpec(
            key=key,
            group="g",
            description=None,
            deps=list(deps),
            partitions=partitions,
            run=RunSpec(fn=build),
        ),
    )


def wait():
    while not Path("go").exists():
        time.sleep(0.01)


def fail():
    raise ValueError("no good")


def wait_on_the_second_day(context):
    if context.partition_key == "2026-01-02":
        wait()


asset("first")
asset("second", ["first"], wait)
asset("broken", body=fail)
asset("daily", body_with_context=wait_on_the_second_day, partitions=PartitionSpec(kind="daily"))
"""


# As a SQL engine does, the tool dies of the signal and leaves its caller without an answer.
RUNS_A_TOOL = """
import subprocess


def run_a_tool():
    if subprocess.run(["sleep", "60"]).returncode:
        raise RuntimeError("the tool gave no answer")


asset("tool", body=run_a_tool)
"""


@pytest.fixture
def project(tmp_path):
    (tmp_path / "phlo.yaml").write_text("name: shop\n", encoding="utf-8")
    (tmp_path / "domains").mkdir()
    (tmp_path / "domains" / "shop.py").write_text(PIPELINE, encoding="utf-8")
    return tmp_path


def _environment(project, *, every_plugin: bool = False) -> dict[str, str]:
    environment = {**os.environ, "PHLO_ORCHESTRATOR": "dbos", "PHLO_PROJECT_PATH": str(project)}
    if not every_plugin:
        # Loading every plugin of the workspace takes most of a process's start.
        environment["PLUGINS_WHITELIST"] = '["dbos"]'
    return environment


def _start(
    project, *arguments: str, every_plugin: bool = False, own_group: bool = False
) -> subprocess.Popen:
    return subprocess.Popen(
        [sys.executable, "-c", "from phlo.cli.main import main; main()", *arguments],
        cwd=project,
        env=_environment(project, every_plugin=every_plugin),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=own_group,
    )


def _phlo(project: Path, *arguments: str) -> tuple[int, str, str]:
    """Run ``phlo`` in-process against ``project`` with isolated env and review state."""
    previous_cwd = Path.cwd()
    previous_env = dict(os.environ)
    handlers = list(logging.getLogger().handlers)
    os.environ["PHLO_ORCHESTRATOR"] = "dbos"
    os.environ["PHLO_PROJECT_PATH"] = str(project)
    os.environ.pop("PHLO_DBOS_DATABASE_URL", None)
    for mod in [
        name for name in list(sys.modules) if name == "domains" or name.startswith("domains.")
    ]:
        sys.modules.pop(mod, None)
    get_capability_registry().clear("asset")
    get_settings.cache_clear()
    try:
        os.chdir(project)
        result = CliRunner().invoke(_dbos_cli(), list(arguments), catch_exceptions=True)
        out = result.stdout
        err = result.stderr
        if result.exception is not None and not isinstance(result.exception, SystemExit):
            err = f"{err}{result.exception}"
        return result.exit_code, out, err
    finally:
        os.chdir(previous_cwd)
        os.environ.clear()
        os.environ.update(previous_env)
        get_capability_registry().clear("asset")
        get_settings.cache_clear()
        logging.getLogger().handlers[:] = handlers
        phlo_telemetry.reset_for_tests()


def _built(project) -> list[str]:
    log = project / "built.txt"
    return log.read_text(encoding="utf-8").splitlines() if log.exists() else []


def _until_second_is_running(project) -> None:
    _until_running(project, "second")


def _until_running(project, asset: str) -> None:
    deadline = time.monotonic() + 90
    while not any(line.startswith(asset) for line in _built(project)):
        assert time.monotonic() < deadline, f"{asset} never started"
        time.sleep(0.02)


def test_a_killed_launch_resumes_without_repeating_finished_work(project):
    process = _start(project, "run", "first+")
    _until_second_is_running(project)
    process.kill()
    process.communicate()
    (project / "go").touch()
    code, out, err = _phlo(project, "run", "--resume", "--json")
    assert code == 0, err
    [run] = json.loads(out)["data"]["runs"]
    assert [asset["state"] for asset in run["assets"]] == ["success", "success"]
    assert _built(project) == ["first 1", "second 1", "second 2"]


def _until_the_second_day(project, process: subprocess.Popen) -> None:
    deadline = time.monotonic() + 90
    while len(_built(project)) < 2:
        assert process.poll() is None and time.monotonic() < deadline, "no second day"
        time.sleep(0.02)


def _killed_on_the_second_day(project) -> str:
    """Kill a launch of two days in the second one; return the launch's id."""
    process = _start(project, "run", "daily", "--partition-range", "2026-01-01..2026-01-02")
    _until_the_second_day(project, process)
    process.kill()
    process.communicate()
    (project / "go").touch()
    _code, out, _err = _phlo(project, "status", "--json")
    [launch] = json.loads(out)["data"]["interrupted"]
    return launch


def _runner(project, launch: str) -> subprocess.Popen:
    return subprocess.Popen(
        [sys.executable, "-m", "phlo_dbos.runner", launch],
        cwd=project,
        env=_environment(project),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def _run_as_the_worker_does(project, launch: str) -> tuple[int, str]:
    runner = _runner(project, launch)
    _out, err = runner.communicate(timeout=120)
    return runner.returncode, err


def _starts_and_stops(project) -> tuple[int, int]:
    with contextlib.closing(sqlite3.connect(project / ".phlo" / "dbos" / "runs.sqlite")) as db:
        return db.execute("SELECT starts, stops FROM launches").fetchone()


def _run_states(project) -> list[tuple[str, str]]:
    with contextlib.closing(sqlite3.connect(project / "elsewhere.sqlite")) as db:
        return db.execute("SELECT partition_key, state FROM runs ORDER BY position").fetchall()


@pytest.mark.parametrize("by", ["resume", "runner"])
def test_a_day_finished_before_the_kill_keeps_its_result(project, by):
    # The database is named in phlo.yaml, which every process has to read first.
    (project / "phlo.yaml").write_text(
        "name: shop\nenv:\n"
        f"  PHLO_DBOS_DATABASE_URL: sqlite:///{(project / 'elsewhere.sqlite').as_posix()}\n",
        encoding="utf-8",
    )
    launch = _killed_on_the_second_day(project)
    if by == "resume":
        code, _out, err = _phlo(project, "run", "--resume")
    else:
        code, err = _run_as_the_worker_does(project, launch)
    assert code == 0, err
    assert _run_states(project) == [("2026-01-01", "success"), ("2026-01-02", "success")]
    assert _built(project) == ["daily 1", "daily 1", "daily 2"]
    assert not (project / ".phlo" / "dbos" / "runs.sqlite").exists()


@pytest.mark.skipif(sys.platform == "win32", reason="Windows ends a process without asking it")
def test_a_stop_is_told_from_a_death_even_while_the_project_loads(project):
    process = _start(project, "run", "first+")
    _until_second_is_running(project)
    process.terminate()
    process.communicate(timeout=60)
    assert _starts_and_stops(project) == (1, 1)
    _code, out, _err = _phlo(project, "status", "--json")
    [launch] = json.loads(out)["data"]["interrupted"]
    source = project / "domains" / "shop.py"
    working = source.read_text(encoding="utf-8")
    source.write_text(
        working + "\nimport pathlib, time\n\npathlib.Path('loading').touch()\ntime.sleep(60)\n",
        encoding="utf-8",
    )
    runner = _runner(project, launch)
    deadline = time.monotonic() + 60
    while not (project / "loading").exists():
        assert time.monotonic() < deadline, "the runner never loaded the project"
        time.sleep(0.02)
    runner.terminate()
    runner.communicate(timeout=30)
    assert _starts_and_stops(project) == (2, 2)
    source.write_text(working + "\nimport os\n\nos._exit(9)\n", encoding="utf-8")
    assert _run_as_the_worker_does(project, launch)[0] == 9
    assert _starts_and_stops(project) == (3, 2)


@pytest.mark.skipif(sys.platform == "win32", reason="Windows cannot send another process Ctrl-C")
def test_ctrl_c_cancels_and_leaves_nothing_to_resume(project):
    # Every plugin, as installed: any library one imports may take the signal.
    process = _start(project, "run", "first+", every_plugin=True)
    _until_second_is_running(project)
    process.send_signal(signal.SIGINT)
    out, _err = process.communicate(timeout=60)
    assert process.returncode == 130
    assert "Cancelled" in out
    code, out, _err = _phlo(project, "run", "--resume")
    assert code == 0 and "Nothing was interrupted" in out
    for asset, status in (("first", "ok"), ("second", "cancelled")):
        _code, out, _err = _phlo(project, "why", asset, "--json")
        assert json.loads(out)["data"]["status"] == status


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no process groups to signal")
@pytest.mark.parametrize(
    ("number", "code", "status"),
    [("SIGINT", 130, "cancelled"), ("SIGHUP", 143, "interrupted")],
)
def test_a_tool_that_dies_of_the_same_signal_is_no_failure(project, number, code, status):
    """A terminal sends Ctrl-C, or its closing, to phlo and to the tools that it runs."""
    (project / "domains" / "shop.py").write_text(PIPELINE + RUNS_A_TOOL, encoding="utf-8")
    process = _start(project, "run", "tool", own_group=True)
    _until_running(project, "tool")
    time.sleep(0.2)  # reason: the tool starts just after its asset says so
    os.killpg(process.pid, getattr(signal, number))
    out, err = process.communicate(timeout=60)
    assert process.returncode == code, out + err
    assert "the tool gave no answer" not in out + err
    _code, out, _err = _phlo(project, "status", "--json")
    states = {row["asset"]: row["state"] for row in json.loads(out)["data"]["assets"]}
    assert states["tool"] == status
    _code, out, _err = _phlo(project, "why", "tool")
    assert "the tool gave no answer" not in out


@pytest.mark.skipif(sys.platform == "win32", reason="Windows cannot send another process Ctrl-C")
@pytest.mark.parametrize("number", [signal.SIGINT, signal.SIGTERM])
def test_a_stopped_backfill_resumes_with_the_days_it_did_not_build(project, number):
    """The process ends as it is stopped, and that had kept every day as still to build."""
    days = ("--start-date", "2026-01-01", "--end-date", "2026-01-03")
    process = _start(project, "backfill", "daily", *days)
    _until_the_second_day(project, process)
    process.send_signal(number)
    _out, err = process.communicate(timeout=60)
    assert process.returncode != 0
    assert "2 of 3 day(s) are still to build" in err
    code, out, _err = _phlo(project, "backfill", "--resume", "--dry-run", "--json")
    assert code == 0
    planned = [run["partition"] for run in json.loads(out)["data"]["runs"]]
    assert planned == ["2026-01-02", "2026-01-03"]


def test_a_backfill_says_when_no_load_can_be_read_ahead(project):
    days = ("--start-date", "2026-01-01", "--end-date", "2026-01-03")
    arguments = ("backfill", "daily", *days, "--parallel", "3", "--dry-run", "--json")
    code, out, _err = _phlo(project, *arguments)
    assert code == 0
    assert "one at a time" in json.loads(out)["warnings"][0]


def test_failures_dry_runs_and_status_in_json(project):
    code, out, _err = _phlo(project, "run", "first,broken", "--json")
    answer = json.loads(out)
    assert code == 1
    [error] = answer["errors"]
    assert error.startswith("broken: ValueError: no good")
    code, out, _err = _phlo(project, "run", "first+", "--dry-run", "--json")
    assert json.loads(out)["data"]["runs"] == [{"partition": None, "assets": ["first", "second"]}]
    code, out, _err = _phlo(project, "status", "--json")
    data = json.loads(out)["data"]
    assert {row["asset"]: row["state"] for row in data["assets"]} == {
        "broken": "failed",
        "daily": None,
        "first": "success",
        "second": None,
    }
    # Another stack loaded it since, and the project moved back with that load.
    database = sqlite3.connect(project / ".phlo" / "dbos" / "runs.sqlite")
    with contextlib.closing(database), database:
        database.execute("INSERT INTO loads VALUES ('broken', '', ?, 'their-run')", (time.time(),))
    code, out, _err = _phlo(project, "status", "--json")
    assert json.loads(out)["data"]["assets"][0]["state"] == "loaded"
    code, _out, err = _phlo(project, "run", "nothing")
    assert code == 2 and "nothing" in err


def test_status_judges_each_table_by_its_own_limit(project):
    """An old load is stale only where the asset's freshness_hours or cron says so."""
    source = project / "domains" / "shop.py"
    text = source.read_text(encoding="utf-8")
    text = text.replace("partitions=None):", "partitions=None, **run):")
    text = text.replace("run=RunSpec(fn=build)", "run=RunSpec(fn=build, **run)")
    text = text.replace('asset("first")', 'asset("first", freshness_hours=(2, 4))')
    text += 'asset("hourly", cron="0 * * * *")\nasset("old")\n'
    source.write_text(text, encoding="utf-8")
    assert _phlo(project, "run", "first,hourly,old")[0] == 0

    def freshness(*options: str) -> dict[str, str]:
        code, out, err = _phlo(project, "status", "--json", *options)
        assert code == 0, err
        rows = json.loads(out)["data"]["assets"]
        return {row["asset"]: row["freshness"] for row in rows}

    never = {"broken": "never_run", "daily": "never_run", "second": "never_run"}
    assert freshness() == {"first": "fresh", "hourly": "fresh", "old": "no_limit", **never}

    database = sqlite3.connect(project / ".phlo" / "dbos" / "runs.sqlite")
    with contextlib.closing(database), database:
        for table in ("asset_runs", "loads"):
            columns = [row[1] for row in database.execute(f"PRAGMA table_info({table})")]
            for column in {"finished_at", "loaded_at", "materialized_at"} & set(columns):
                database.execute(f"UPDATE {table} SET {column} = {column} - 5 * 3600")
    assert freshness("--stale") == {"first": "stale", "hourly": "stale", **never}
    _code, out, _err = _phlo(project, "status", "--stale")
    assert "never run" in out and "old" not in out.split("Worker")[0]

    named = project / "descriptions" / "first.yml"
    named.parent.mkdir()
    named.write_text("table: first\nfreshness_hours: 48\n", encoding="utf-8")
    assert freshness()["first"] == "fresh"


def test_backfill_refuses_a_timeout_that_would_limit_nothing(project):
    days = ("--start-date", "2026-01-01", "--end-date", "2026-01-01")
    code, _out, err = _phlo(project, "backfill", "daily", *days, "--timeout", "5")
    assert code == 2 and "max_runtime_seconds" in err
    assert not (project / ".phlo" / "backfill_state.json").exists()
    assert _built(project) == []


def test_status_shows_what_it_can_while_a_pipeline_does_not_import(project):
    """Only looking goes on without the broken file; running refuses."""
    assert _phlo(project, "run", "first")[0] == 0
    (project / "domains" / "shop.py").write_text("import nothing_here\n", encoding="utf-8")

    code, out, err = _phlo(project, "status")
    assert code == 0, err
    assert "first" in out and "success" in out
    assert "domains/shop.py does not import" in err.replace("\\", "/")
    code, _out, err = _phlo(project, "run", "first")
    assert code != 0 and "nothing_here" in err


def test_a_full_refresh_is_planned_for_whole_tables_and_only_where_supported(project):
    code, _out, err = _phlo(project, "run", "first", "--full-refresh")
    assert code == 2 and "No full refresh of first: it does not support it" in err
    source = project / "domains" / "shop.py"
    text = source.read_text(encoding="utf-8")
    text = text.replace(
        '            group="g",\n',
        '            group="g",\n            tags={"phlo/full_refresh": "supported"},\n',
        1,
    )
    source.write_text(text, encoding="utf-8")

    code, out, err = _phlo(project, "run", "first,daily", "--full-refresh", "--dry-run")
    assert code == 0, err
    assert "would rebuild from scratch" in out
    # No day: the partitioned asset rebuilds its whole table.
    assert "daily, first" in out and "[" not in out
    code, _out, err = _phlo(project, "run", "daily", "--full-refresh", "-p", "2026-01-01")
    assert code == 2 and "not days" in err

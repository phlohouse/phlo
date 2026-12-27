"""Tests for the phlo backfill CLI command.

Covers partition date generation/validation, write-audit-publish backfills
that create a branch per partition and wait for promotion before starting
the next, persisted state for failed partitions and timed-out runs,
lifecycle polling (transient retries, failure rejection), and state file
management.
"""

import contextlib
import errno
import json
import os
import shlex
import signal
import sys
import threading
import time
from contextlib import nullcontext
from datetime import datetime
from itertools import pairwise
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import ANY, patch

import click
import pytest
from click.testing import CliRunner
from phlo.cli.backfill import days_to_build
from phlo.cli.infrastructure.container_backend import DockerBackend, PodmanBackend
from phlo.plugins.compose.secret_env import with_secret_env
from rich.console import Console

from phlo_dagster.cli_backfill import (
    _run_backfill,
    backfill,
)

pytestmark = pytest.mark.usefixtures("synthetic_wap_context")


def _envelope(result):
    """The JSON document a run printed: the result on stdout, or the error on stderr.

    A failure's error document is the last line of stderr.
    """
    return json.loads(result.stdout or result.stderr.strip().splitlines()[-1])


@pytest.fixture(autouse=True)
def _isolated_checkpoint(monkeypatch, tmp_path):
    """Each test owns its checkpoint lock: the default is relative to a cwd that
    parallel workers share, so one test's lock made another report a second owner."""
    import phlo_dagster.cli_backfill as module

    monkeypatch.setattr(module, "BACKFILL_STATE_FILE", tmp_path / ".phlo/backfill_state.json")
    # The WAP launch queue lives in the project: keep it per test too.
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))


async def _ready(*_args, **_kwargs) -> None:
    """Stub the Dagster HTTP readiness wait: the backfill behaviour is under test."""


@pytest.mark.parametrize("locking", ["native", "windows"])
def test_backfill_rejects_a_second_checkpoint_owner(monkeypatch, tmp_path, locking):
    from phlo.orchestrators.wap.launch import (
        wap_lifecycle_lock,
    )

    from phlo_dagster import cli_backfill

    state_file = tmp_path / "state.json"
    monkeypatch.setattr(cli_backfill, "BACKFILL_STATE_FILE", state_file)
    if locking == "windows":

        def lock(*args):
            raise OSError(errno.EACCES, "lock already held")

        monkeypatch.setitem(sys.modules, "msvcrt", SimpleNamespace(locking=lock, LK_NBLCK=2))
        monkeypatch.setattr("phlo.orchestrators.wap.launch.os", SimpleNamespace(name="nt"))
    with wap_lifecycle_lock(state_file) if locking == "native" else nullcontext():
        result = CliRunner().invoke(backfill, ["orders", "--partitions", "2024-01-01"])
    assert result.exit_code == 1
    assert "Another backfill owns" in result.output
    assert not state_file.exists()


@pytest.mark.parametrize("host_platform", ["Linux", "Darwin", "Windows"])
@pytest.mark.parametrize("dry_run", [True, False])
def test_container_backfill_preserves_command_environment(
    monkeypatch, tmp_path, host_platform, dry_run
):
    from phlo_dagster import cli_backfill

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    (tmp_path / "phlo.yaml").write_text(
        'env:\n  PHLO_OBSERVE_PRETTY: "1"\n  PHLO_OBSERVE_PRETTY_VERBOSE: "1"\n'
        '  OBSERVE_DRAINS: "console,file"\n  PHLO_AUTO_REFRESH_CONTRACTS: "1"\n'
        '  PHLO_CONTRACT_REFRESH_SELECTION: "not-forwarded"\n'
    )
    monkeypatch.setattr("platform.system", lambda: host_platform)

    def host_identity(backend_name):
        assert host_platform == "Linux", "non-Linux commands must not query host identity"
        assert backend_name == "podman"
        return 1234, 5678

    monkeypatch.setattr(
        "phlo_dagster.materialization_command.container_host_identity", host_identity
    )
    monkeypatch.setattr(cli_backfill, "console", Console(width=2000))
    monkeypatch.setattr(cli_backfill, "load_wap_config", lambda: SimpleNamespace(enabled=False))
    monkeypatch.setattr(cli_backfill, "select_project_container_backend", PodmanBackend)
    monkeypatch.setattr(cli_backfill, "get_project_name", lambda: "demo")

    def find_container(project_name):
        assert not dry_run, "previews must not discover a running container"
        assert project_name == "demo"
        return "demo-dagster-7"

    monkeypatch.setattr(cli_backfill, "find_dagster_container", find_container)
    monkeypatch.setattr(cli_backfill, "wait_for_dagster_runtime", lambda *a, **kw: None)
    commands = []

    def run_command(cmd, **kwargs):
        commands.append(cmd)
        return 0, ""

    monkeypatch.setattr(cli_backfill._Launches, "run", lambda _self, cmd: run_command(cmd))
    result = CliRunner().invoke(
        backfill,
        ["orders", "--partitions", "2026-02-03"] + (["--dry-run"] if dry_run else []),
    )

    assert result.exit_code == 0, result.output
    if dry_run:
        assert commands == []
        line = next(line for line in result.output.splitlines() if "podman exec" in line)
        # The dry run shows the credential loader as one word.
        argv = shlex.split(line.replace("phlo-secret-env", shlex.join(with_secret_env([]))))
        container_name = "dagster"
    else:
        assert len(commands) == 1
        argv = commands[0]
        container_name = "demo-dagster-7"
        assert not (tmp_path / ".phlo/backfill_state.json").exists()
    assert argv[:2] == ["podman", "exec"]
    assert argv[argv.index("-w") + 1] == "/app"
    assert f"PHLO_HOST_PLATFORM={host_platform}" in argv
    assert "PHLO_PROJECT_PATH=/app" in argv
    assert "PHLO_OBSERVE_PRETTY=1" in argv
    assert "PHLO_OBSERVE_PRETTY_VERBOSE=1" in argv
    assert "OBSERVE_DRAINS=console,file" in argv
    assert not any(
        arg.startswith(("PHLO_AUTO_REFRESH_CONTRACTS=", "PHLO_CONTRACT_REFRESH_SELECTION="))
        for arg in argv
    )
    if host_platform == "Linux":
        assert argv[argv.index("--user") + 1] == "1234:5678"
    else:
        assert "--user" not in argv
    wrapper = with_secret_env([])
    command = argv[argv.index(container_name) + 1 :]
    assert command[: len(wrapper)] == wrapper
    assert command[len(wrapper) :] == [
        "python",
        "-m",
        "phlo_dagster.tagged_materialize",
        "--",
        "-m",
        "phlo_dagster.framework.definitions",
        "--select",
        "orders",
        "--partition",
        "2026-02-03",
    ]


@pytest.mark.parametrize("output_json", [False, True])
@pytest.mark.parametrize("enabled", [False, True])
def test_resume_empty_and_dry_run(monkeypatch, tmp_path, output_json, enabled):
    state_file = tmp_path / "state.json"
    state = {
        "asset_name": "saved_asset",
        "remaining_partitions": [],
        "completed_partitions": ["2024-01-01"],
        "in_flight_wap": {},
    }
    state_file.write_text(json.dumps(state))
    monkeypatch.setattr("phlo_dagster.cli_backfill.BACKFILL_STATE_FILE", state_file)
    monkeypatch.setattr(
        "phlo_dagster.cli_backfill.load_wap_config", lambda: SimpleNamespace(enabled=enabled)
    )
    monkeypatch.setattr(
        "phlo_dagster.cli_backfill.resolve_wap_dagster_url", lambda config: "endpoint"
    )
    for dry_run in (False, True):
        args = ["ignored_asset", "--resume"]
        if output_json:
            args.append("--json")
        if dry_run:
            args.append("--dry-run")
        result = CliRunner().invoke(backfill, args)
        assert result.exit_code == 0, result.output
        if output_json:
            payload = json.loads(result.stdout)
            assert payload["reason_code"] == ("backfill_planned" if dry_run else "no_partitions")
            assert payload["data"]["asset_name"] == "saved_asset"
        else:
            assert "Already completed: 1" in result.output
            assert ("Dry run" if dry_run else "No partitions") in result.output
        assert state_file.exists()


@pytest.mark.parametrize(
    "contents,message", [("invalid", "Could not read"), ("{}", "names no asset")]
)
def test_resume_invalid_state_precedes_parallel_validation(
    monkeypatch, tmp_path, contents, message
):
    state_file = tmp_path / "state.json"
    state_file.write_text(contents)
    monkeypatch.setattr("phlo_dagster.cli_backfill.BACKFILL_STATE_FILE", state_file)
    result = CliRunner().invoke(backfill, ["--resume", "--parallel", "0"])
    assert result.exit_code == 1
    assert message in result.output


@pytest.mark.parametrize(
    "saved", [None, {}, {"completed_partitions": ["2024-01-01"]}, {"in_flight_wap": {"date": {}}}]
)
@pytest.mark.parametrize("output_json", [False, True])
def test_wap_failure_envelope_and_readiness_order(monkeypatch, tmp_path, saved, output_json):
    state_file = tmp_path / "state.json"
    monkeypatch.setattr("phlo_dagster.cli_backfill.BACKFILL_STATE_FILE", state_file)
    monkeypatch.setattr(
        "phlo_dagster.cli_backfill.load_wap_config",
        lambda: SimpleNamespace(
            enabled=True, job_name="job", repository_location_name=None, repository_name=None
        ),
    )
    monkeypatch.setattr(
        "phlo_dagster.cli_backfill.resolve_wap_dagster_url", lambda config: "endpoint"
    )
    order = []

    async def ready(url):
        order.append("ready")

    def fail(*args, **kwargs):
        order.append("execute")
        assert args == ("asset", ["2024-01-02"])
        assert kwargs["requested_parallel"] == 3
        if saved is not None:
            state_file.write_text(json.dumps(saved))
        raise click.ClickException("promotion failed")

    monkeypatch.setattr("phlo_dagster.cli_backfill.wait_for_dagster_http", ready)
    monkeypatch.setattr(
        "phlo_dagster.cli_backfill.discover_capabilities", lambda: order.append("discover")
    )
    monkeypatch.setattr("phlo_dagster.cli_backfill._run_wap_backfill", fail)
    args = ["asset", "--partitions", "2024-01-02", "--parallel", "3"]
    result = CliRunner().invoke(backfill, args + (["--json"] if output_json else []))
    assert result.exit_code == 1
    assert order == ["ready", "discover", "execute"]
    if output_json:
        # Partial progress is a result (stdout); a failure with none is the error line.
        if saved:
            payload = json.loads(result.stdout)
        else:
            assert result.stdout == ""
            payload = json.loads(result.stderr.strip().splitlines()[-1])
        assert payload["status"] == ("partial" if saved else "error")
        assert payload["data"] == (saved or {})
        assert payload["errors"] == ["promotion failed"]
    else:
        assert "Error: promotion failed" in result.output


def test_wap_token_required_before_readiness(monkeypatch):
    monkeypatch.delenv("PHLO_DAGSTER_ACCESS_TOKEN", raising=False)
    monkeypatch.setattr(
        "phlo_dagster.cli_backfill.load_wap_config",
        lambda: SimpleNamespace(enabled=True, requires_access_token=True),
    )
    monkeypatch.setattr(
        "phlo_dagster.cli_backfill.resolve_wap_dagster_url", lambda config: "endpoint"
    )
    result = CliRunner().invoke(backfill, ["asset", "--partitions", "2024-01-01", "--json"])
    assert result.exit_code == 1
    assert "ACCESS_TOKEN is required" in result.output
    assert _envelope(result)["reason_code"] != "backfill_incomplete"


def test_wap_text_preview_is_bounded_without_execution(monkeypatch):
    monkeypatch.setattr(
        "phlo_dagster.cli_backfill.load_wap_config", lambda: SimpleNamespace(enabled=True)
    )
    monkeypatch.setattr(
        "phlo_dagster.cli_backfill.resolve_wap_dagster_url", lambda config: "endpoint"
    )
    result = CliRunner().invoke(
        backfill, ["asset", "--start-date", "2024-01-01", "--end-date", "2024-01-07", "--dry-run"]
    )
    assert result.exit_code == 0, result.output
    assert result.output.count("GraphQL WAP launch") == 5
    assert "... and 2 more" in result.output


class TestBackfillDateGeneration:
    """Test date range generation."""

    def test_generate_single_day(self):
        """Generate partition for a single day."""
        dates = days_to_build("2024-01-01", "2024-01-01", None)
        assert dates == ["2024-01-01"]

    def test_generate_week(self):
        """Generate partitions for a week."""
        dates = days_to_build("2024-01-01", "2024-01-07", None)
        assert len(dates) == 7
        assert dates[0] == "2024-01-01"
        assert dates[-1] == "2024-01-07"

    def test_generate_year(self):
        """Generate partitions for entire year."""
        dates = days_to_build("2024-01-01", "2024-12-31", None)
        assert len(dates) == 366  # 2024 is leap year
        assert dates[0] == "2024-01-01"
        assert dates[-1] == "2024-12-31"

    def test_generate_month(self):
        """Generate partitions for a month."""
        dates = days_to_build("2024-01-01", "2024-01-31", None)
        assert len(dates) == 31

    def test_invalid_start_after_end(self):
        """Reject when start date is after end date."""
        runner = CliRunner()
        result = runner.invoke(
            backfill,
            ["test_asset", "--start-date", "2024-01-05", "--end-date", "2024-01-01"],
        )
        assert result.exit_code == 2
        assert "--start-date 2024-01-05 is after 2024-01-01" in result.output


@pytest.mark.parametrize("output_json", [False, True])
def test_wap_backfill_creates_branch_before_each_partition(monkeypatch, capsys, output_json):
    from phlo_dagster.cli_backfill import _run_wap_backfill

    launched: list[dict[str, object]] = []
    monkeypatch.setattr(
        "phlo_dagster.cli_backfill.prepare_wap_launch",
        lambda **kwargs: SimpleNamespace(
            context=None,
            logical_run_id=kwargs["logical_run_id"],
            branch=f"pipeline-run-{kwargs['logical_run_id']}",
            tags={"phlo/wap_branch": "branch", "phlo/ref": "branch"},
            cleanup_if_created=lambda: None,
            record_launch_result=lambda **_kwargs: True,
        ),
    )

    async def launch(**kwargs):
        launched.append(kwargs)
        return SimpleNamespace(accepted=True, message="ok", run_id=kwargs["partition_key"])

    monkeypatch.setattr("phlo_dagster.wap_launch.launch_materialize", launch)
    promoted: list[str] = []
    monkeypatch.setattr(
        "phlo_dagster.cli_backfill._wait_for_wap_lifecycle",
        lambda **kwargs: promoted.append(kwargs["logical_run_id"]),
    )
    _run_wap_backfill(
        "dlt_events",
        ["2024-01-01", "2024-01-02"],
        dagster_url="http://dagster",
        wap_config=SimpleNamespace(
            job_name="__ASSET_JOB",
            repository_location_name="phlo_dagster",
            repository_name="phlo_dagster",
        ),
        access_token="token",
        output_json=output_json,
    )
    printed = capsys.readouterr()
    if output_json:
        # The result document is the whole output: no progress lines on either stream.
        assert printed.err == ""
        assert json.loads(printed.out)["data"]["asset_name"] == "dlt_events"
    else:
        assert "2024-01-01" in printed.out
    assert [call["partition_key"] for call in launched] == ["2024-01-01", "2024-01-02"]
    # Each run is routed to its branch, and says that the two belong together.
    [first, second] = [call["tags"] for call in launched]
    assert first == second
    assert first.items() >= {"phlo/wap_branch": "branch", "phlo/ref": "branch"}.items()
    assert (first["phlo/backfill_size"], first["phlo/backfill_last"]) == ("2", "2024-01-02")
    assert len(promoted) == 2


def test_wap_backfill_waits_for_promotion_before_next_branch(monkeypatch, tmp_path):
    """A later branch starts from the target hash promoted by the prior partition."""
    from phlo_dagster.cli_backfill import _run_wap_backfill

    main_hash = "main-0"
    created_from: list[str] = []
    launched: list[str] = []

    def prepare(**kwargs):
        nonlocal main_hash
        created_from.append(main_hash)
        return SimpleNamespace(
            context=None,
            logical_run_id=kwargs["logical_run_id"],
            branch=f"pipeline-run-{kwargs['logical_run_id']}",
            tags={},
            record_launch_result=lambda **_kwargs: True,
        )

    async def launch(**kwargs):
        launched.append(kwargs["partition_key"])
        return SimpleNamespace(accepted=True, message="ok", run_id=kwargs["partition_key"])

    def wait(**_kwargs):
        nonlocal main_hash
        main_hash = f"main-{len(launched)}"

    monkeypatch.setattr("phlo_dagster.cli_backfill.prepare_wap_launch", prepare)
    monkeypatch.setattr("phlo_dagster.wap_launch.launch_materialize", launch)
    monkeypatch.setattr("phlo_dagster.cli_backfill._wait_for_wap_lifecycle", wait)
    monkeypatch.setattr("phlo_dagster.cli_backfill.BACKFILL_STATE_FILE", tmp_path / "state.json")

    _run_wap_backfill(
        "dlt_events",
        ["2024-01-01", "2024-01-02"],
        dagster_url="http://dagster",
        wap_config=SimpleNamespace(
            job_name="__ASSET_JOB", repository_location_name=None, repository_name=None
        ),
        access_token=None,
        requested_parallel=2,
    )

    assert launched == ["2024-01-01", "2024-01-02"]
    assert created_from == ["main-0", "main-1"]


def test_wap_backfill_persists_failed_partition_for_resume(monkeypatch, tmp_path):
    from phlo_dagster.cli_backfill import WapLifecycleTerminalError, _run_wap_backfill

    monkeypatch.setattr(
        "phlo_dagster.cli_backfill.prepare_wap_launch",
        lambda **_kwargs: SimpleNamespace(
            context=None,
            logical_run_id=_kwargs["logical_run_id"],
            branch="branch",
            tags={},
            record_launch_result=lambda **_kwargs: True,
        ),
    )

    async def launch(**kwargs):
        return SimpleNamespace(accepted=True, message="ok", run_id=kwargs["partition_key"])

    monkeypatch.setattr("phlo_dagster.wap_launch.launch_materialize", launch)
    monkeypatch.setattr(
        "phlo_dagster.cli_backfill._wait_for_wap_lifecycle",
        lambda **kwargs: (
            None
            if kwargs["dagster_run_id"] == "2024-01-01"
            else (_ for _ in ()).throw(WapLifecycleTerminalError("promotion_failed"))
        ),
    )
    state_file = tmp_path / ".phlo" / "backfill_state.json"
    monkeypatch.setattr("phlo_dagster.cli_backfill.BACKFILL_STATE_FILE", state_file)

    try:
        _run_wap_backfill(
            "dlt_events",
            ["2024-01-01", "2024-01-02"],
            dagster_url="http://dagster",
            wap_config=SimpleNamespace(
                job_name="__ASSET_JOB", repository_location_name=None, repository_name=None
            ),
            access_token=None,
        )
    except click.ClickException as exc:
        assert "promotion_failed" in str(exc)
    else:
        raise AssertionError("expected WAP promotion failure")

    state = json.loads(state_file.read_text())
    assert state["asset_name"] == "dlt_events"
    assert state["remaining_partitions"] == ["2024-01-02"]
    assert state["completed_partitions"] == ["2024-01-01"]
    assert state["in_flight_wap"] == {}
    assert state["last_updated"] == ANY


def test_wap_lifecycle_rejects_failed_dagster_run(monkeypatch):
    from phlo_dagster.cli_backfill import _wait_for_wap_lifecycle

    async def failed_run(**_kwargs):
        return "FAILURE"

    monkeypatch.setattr("phlo_dagster.cli_backfill.get_run_status", failed_run)

    try:
        _wait_for_wap_lifecycle(
            logical_run_id="logical-1",
            dagster_run_id="dagster-1",
            dagster_url="http://dagster",
            access_token=None,
        )
    except click.ClickException as exc:
        assert "Dagster run failed" in str(exc)
    else:
        raise AssertionError("expected failed Dagster run")


@pytest.mark.parametrize(
    "publication_status", ["promotion_failed", "promotion_blocked", "launch_ambiguous"]
)
def test_wap_lifecycle_retains_unresolved_publication(monkeypatch, publication_status):
    from phlo_dagster.cli_backfill import WapLifecycleTerminalError, _wait_for_wap_lifecycle

    async def successful_run(**_kwargs):
        return "SUCCESS"

    monkeypatch.setattr("phlo_dagster.cli_backfill.get_run_status", successful_run)
    monkeypatch.setattr(
        "phlo_dagster.cli_backfill.WapEvidence.read_report",
        lambda _self, _logical_run_id: {
            "status": publication_status,
            "failure_reason": "merge_branch_returned_false",
        },
    )

    try:
        _wait_for_wap_lifecycle(
            logical_run_id="logical-1",
            dagster_run_id="dagster-1",
            dagster_url="http://dagster",
            access_token=None,
        )
    except click.ClickException as exc:
        assert not isinstance(exc, WapLifecycleTerminalError)
        assert "merge_branch_returned_false" in str(exc)
    else:
        raise AssertionError("expected failed WAP promotion")


@pytest.mark.parametrize("run_status", ["SUCCESS", "CANCELING"])
def test_wap_lifecycle_accepts_promoted_report(monkeypatch, run_status):
    from phlo_dagster.cli_backfill import _wait_for_wap_lifecycle

    async def successful_run(**_kwargs):
        return run_status

    monkeypatch.setattr("phlo_dagster.cli_backfill.get_run_status", successful_run)
    monkeypatch.setattr(
        "phlo_dagster.cli_backfill.WapEvidence.read_report",
        lambda _self, _logical_run_id: {"status": "promoted"},
    )

    _wait_for_wap_lifecycle(
        logical_run_id="logical-1",
        dagster_run_id="dagster-1",
        dagster_url="http://dagster",
        access_token=None,
    )


def test_wap_lifecycle_retries_transient_poll_failure(monkeypatch):
    from phlo_dagster.cli_backfill import _wait_for_wap_lifecycle

    calls = 0

    async def eventually_successful_run(**_kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("temporary transport failure")
        return "SUCCESS"

    monkeypatch.setattr("phlo_dagster.cli_backfill.get_run_status", eventually_successful_run)
    monkeypatch.setattr(
        "phlo_dagster.cli_backfill.WapEvidence.read_report",
        lambda _self, _logical_run_id: {"status": "promoted"},
    )
    monkeypatch.setattr("phlo_dagster.cli_backfill._sleep", lambda _seconds: None)

    _wait_for_wap_lifecycle(
        logical_run_id="logical-1",
        dagster_run_id="dagster-1",
        dagster_url="http://dagster",
        access_token=None,
    )

    assert calls == 2


def test_wap_lifecycle_times_out_without_promotion(monkeypatch):
    from phlo_dagster.cli_backfill import _wait_for_wap_lifecycle

    monkeypatch.setenv("PHLO_WAP_BACKFILL_TIMEOUT_SECONDS", "0")

    try:
        _wait_for_wap_lifecycle(
            logical_run_id="logical-1",
            dagster_run_id="dagster-1",
            dagster_url="http://dagster",
            access_token=None,
        )
    except click.ClickException as exc:
        assert "Timed out" in str(exc)
    else:
        raise AssertionError("expected WAP lifecycle timeout")


def test_wap_timeout_resume_reconciles_existing_run_without_relaunch(monkeypatch, tmp_path):
    from phlo_dagster.cli_backfill import _run_wap_backfill

    launches: list[str] = []
    prepared: list[str] = []

    def prepare(**kwargs):
        prepared.append(kwargs["logical_run_id"])
        return SimpleNamespace(
            context=None,
            logical_run_id=kwargs["logical_run_id"],
            branch="branch",
            tags={},
            record_launch_result=lambda **_kwargs: True,
        )

    async def launch(**kwargs):
        launches.append(kwargs["partition_key"])
        return SimpleNamespace(accepted=True, message="ok", run_id="dagster-1")

    monkeypatch.setattr("phlo_dagster.cli_backfill.prepare_wap_launch", prepare)
    monkeypatch.setattr("phlo_dagster.wap_launch.launch_materialize", launch)
    state_file = tmp_path / ".phlo" / "backfill_state.json"
    monkeypatch.setattr("phlo_dagster.cli_backfill.BACKFILL_STATE_FILE", state_file)
    monkeypatch.setattr(
        "phlo_dagster.cli_backfill._wait_for_wap_lifecycle",
        lambda **_kwargs: (_ for _ in ()).throw(click.ClickException("Timed out")),
    )

    try:
        _run_wap_backfill(
            "dlt_events",
            ["2024-01-01"],
            dagster_url="http://dagster",
            wap_config=SimpleNamespace(
                job_name="__ASSET_JOB", repository_location_name=None, repository_name=None
            ),
            access_token=None,
        )
    except click.ClickException:
        pass
    else:
        raise AssertionError("expected timeout")

    state = json.loads(state_file.read_text())
    monkeypatch.setattr("phlo_dagster.cli_backfill._wait_for_wap_lifecycle", lambda **_kwargs: None)
    _run_wap_backfill(
        "dlt_events",
        state["remaining_partitions"],
        dagster_url="http://dagster",
        wap_config=SimpleNamespace(
            job_name="__ASSET_JOB", repository_location_name=None, repository_name=None
        ),
        access_token=None,
        completed_partitions=state["completed_partitions"],
        in_flight_wap=state["in_flight_wap"],
    )

    assert launches == ["2024-01-01"]
    assert len(prepared) == 1


@pytest.mark.parametrize("failure", ["response", "receipt", "unobserved", "config"])
def test_wap_backfill_recovers_lost_acknowledgement_without_relaunch(
    monkeypatch, tmp_path, synthetic_wap_context, failure
):
    from phlo._correlation import resolve_project_identity
    from phlo.config import get_settings
    from phlo.orchestrators.wap.launch import (
        WapLaunch,
    )
    from phlo.wap_evidence import WapEvidence

    from phlo_dagster import cli_backfill
    from phlo_dagster.operations import MaterializationNotSubmitted

    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setenv("PHLO_PROJECT", "warehouse")
    state_file = tmp_path / "state.json"
    monkeypatch.setattr(cli_backfill, "BACKFILL_STATE_FILE", state_file)
    prepared = []
    submissions = []
    submission_checkpoints = []
    project_id = resolve_project_identity({}, get_settings().phlo_project).project_id

    def prepare(**kwargs):
        logical_id = kwargs["logical_run_id"]
        prepared.append(logical_id)
        launch = WapLaunch(
            logical_id,
            f"pipeline-run-{logical_id}",
            None,
            False,
            "candidate",
            "before",
            project_id,
            1,
            context=synthetic_wap_context,
        ).seal()
        assert launch.record_launch_result(status="branch_created")
        return launch

    async def submit(**kwargs):
        submission_checkpoints.append(
            json.loads(state_file.read_text()) if state_file.exists() else {}
        )
        submissions.append(kwargs["idempotency_key"])
        if failure == "config" and len(submissions) == 1:
            raise MaterializationNotSubmitted("journal not configured")
        if failure == "config":
            return SimpleNamespace(accepted=True, message="accepted", run_id="physical-2")
        if failure != "receipt":
            raise RuntimeError("connection lost after acceptance")
        return SimpleNamespace(accepted=True, message="accepted", run_id="physical-1")

    original_record = WapLaunch.record_launch_result
    receipt_failures = 1 if failure == "receipt" else 0

    def record(self, **kwargs):
        nonlocal receipt_failures
        if kwargs.get("dagster_run_id") and receipt_failures:
            receipt_failures -= 1
            return False
        return original_record(self, **kwargs)

    async def lookup(**kwargs):
        assert kwargs["idempotency_key"] == prepared[0]
        return None if failure == "unobserved" else {"runId": "physical-1", "status": "STARTED"}

    def wait(**kwargs):
        recovered = WapLaunch.recover(kwargs["logical_run_id"])
        assert (
            WapEvidence(tmp_path).verify(
                recovered.logical_run_id,
                kwargs["dagster_run_id"],
                recovered.tags,
                project_id=project_id,
            )
            is not None
        )

    monkeypatch.setattr(cli_backfill, "prepare_wap_launch", prepare)
    monkeypatch.setattr("phlo_dagster.wap_launch.launch_materialize", submit)
    monkeypatch.setattr(WapLaunch, "record_launch_result", record)
    monkeypatch.setattr(cli_backfill, "find_materialization_run", lookup)
    monkeypatch.setattr(cli_backfill, "_wait_for_wap_lifecycle", wait)
    config = SimpleNamespace(
        job_name="__ASSET_JOB", repository_location_name=None, repository_name=None
    )
    with pytest.raises(click.ClickException):
        cli_backfill._run_wap_backfill(
            "orders", ["2024-01-01"], wap_config=config, dagster_url="endpoint", access_token=None
        )
    state = json.loads(state_file.read_text())
    if failure == "config":
        assert state["in_flight_wap"] == {}
        assert WapEvidence(tmp_path).read_report(prepared[0])["status"] == "launch_rejected"
        cli_backfill._run_wap_backfill(
            "orders",
            state["remaining_partitions"],
            wap_config=config,
            dagster_url="endpoint",
            access_token=None,
            in_flight_wap=state["in_flight_wap"],
        )
        assert not state_file.exists()
        assert len(prepared) == 2
        assert prepared[0] != prepared[1]
        assert submissions == prepared
        return
    retained = state["in_flight_wap"]["2024-01-01"]
    assert retained["logical_run_id"] == prepared[0]
    assert retained["phase"] == "submission_unknown"
    if failure == "unobserved":
        with pytest.raises(click.ClickException, match="outcome remains unknown"):
            cli_backfill._run_wap_backfill(
                "orders",
                state["remaining_partitions"],
                wap_config=config,
                dagster_url="endpoint",
                access_token=None,
                in_flight_wap=state["in_flight_wap"],
            )
        assert json.loads(state_file.read_text())["in_flight_wap"] == state["in_flight_wap"]
    else:
        cli_backfill._run_wap_backfill(
            "orders",
            state["remaining_partitions"],
            wap_config=config,
            dagster_url="endpoint",
            access_token=None,
            in_flight_wap=state["in_flight_wap"],
        )
        assert not state_file.exists()
    assert submissions == prepared
    assert len(prepared) == 1
    assert submission_checkpoints[0]["in_flight_wap"]["2024-01-01"]["phase"] == "submitting"


def test_enabled_project_wap_backfill_uses_graphql_without_cli_flags(monkeypatch) -> None:
    """The project policy selects the WAP path for every partition."""
    launches: list[tuple[str, list[str]]] = []
    discovery_calls: list[bool] = []
    monkeypatch.setattr(
        "phlo_dagster.cli_backfill.load_wap_config",
        lambda: SimpleNamespace(
            enabled=True,
            dagster_url="http://dagster/graphql",
            job_name="__ASSET_JOB",
            repository_location_name=None,
            repository_name=None,
        ),
    )
    monkeypatch.setattr(
        "phlo_dagster.cli_backfill._run_wap_backfill",
        lambda asset_name, partitions, **_kwargs: launches.append((asset_name, partitions)),
    )
    monkeypatch.setattr(
        "phlo_dagster.cli_backfill.discover_capabilities",
        lambda: discovery_calls.append(True),
    )
    monkeypatch.setattr("phlo_dagster.cli_backfill.wait_for_dagster_http", _ready)

    result = CliRunner().invoke(
        backfill,
        ["dlt_events", "--partitions", "2024-01-01,2024-01-02"],
    )

    assert result.exit_code == 0, result.output
    assert launches == [("dlt_events", ["2024-01-01", "2024-01-02"])]
    assert discovery_calls == [True]


def test_disabled_project_wap_backfill_retains_direct_path(monkeypatch) -> None:
    """Disabled WAP keeps the established container-exec implementation."""
    direct_calls: list[tuple[str, list[str]]] = []
    monkeypatch.setattr(
        "phlo_dagster.cli_backfill.load_wap_config",
        lambda: SimpleNamespace(enabled=False),
    )
    monkeypatch.setattr(
        "phlo_dagster.cli_backfill._run_backfill",
        lambda asset_name, partitions, **_kwargs: direct_calls.append((asset_name, partitions)),
    )

    result = CliRunner().invoke(backfill, ["dlt_events", "--partitions", "2024-01-01"])

    assert result.exit_code == 0, result.output
    assert direct_calls == [("dlt_events", ["2024-01-01"])]


class TestBackfillValidation:
    """Test partition date validation."""

    def test_valid_date_format(self):
        """Accept valid YYYY-MM-DD format."""
        assert days_to_build(None, None, "2024-01-01,2024-12-31") == ["2024-01-01", "2024-12-31"]

    def test_invalid_date_format(self):
        """Reject invalid date format."""
        runner = CliRunner()
        result = runner.invoke(
            backfill,
            [
                "test_asset",
                "--partitions",
                "2024-01-01,01-01-2024",  # Invalid format
            ],
        )
        assert result.exit_code == 2
        assert "'01-01-2024' is not a day written YYYY-MM-DD" in result.output

    def test_whitespace_handling(self):
        """Handle whitespace in date strings."""
        assert days_to_build(None, None, "2024-01-01, 2024-01-02 ") == ["2024-01-01", "2024-01-02"]


class TestBackfillCLI:
    """Test backfill CLI command."""

    def test_help_message(self):
        """Display help message."""
        runner = CliRunner()
        result = runner.invoke(backfill, ["--help"])
        assert result.exit_code == 0
        assert "Run asset materialization across a date range" in result.output
        assert "--start-date" in result.output
        assert "--end-date" in result.output
        assert "--parallel" in result.output
        assert "--resume" in result.output

    def test_missing_asset_name(self):
        """Require asset name when not resuming."""
        runner = CliRunner()
        result = runner.invoke(
            backfill,
            ["--start-date", "2024-01-01", "--end-date", "2024-01-05"],
        )
        assert result.exit_code == 2
        assert "Pass the asset to backfill" in result.output

    def test_missing_date_arguments(self):
        """Require date range or explicit partitions."""
        runner = CliRunner()
        result = runner.invoke(backfill, ["test_asset"])
        assert result.exit_code == 2
        assert "Pass --start-date, or --partitions" in result.output

    @patch("phlo_dagster.cli_backfill.find_dagster_container", return_value="mock-container")
    @patch("phlo_dagster.cli_backfill.get_project_name", return_value="mock-project")
    def test_dry_run_with_date_range(self, mock_project, mock_container):
        """Display commands in dry-run mode."""
        runner = CliRunner()
        result = runner.invoke(
            backfill,
            [
                "glucose_entries",
                "--start-date",
                "2024-01-01",
                "--end-date",
                "2024-01-03",
                "--dry-run",
            ],
        )
        assert result.exit_code == 0
        assert "Dry run" in result.output
        assert "docker exec" in result.output
        assert "2024-01-01" in result.output
        assert "2024-01-02" in result.output
        assert "2024-01-03" in result.output

    @patch(
        "phlo_dagster.cli_backfill.find_dagster_container",
        side_effect=AssertionError("dry-run should not inspect Docker"),
    )
    @patch("phlo_dagster.cli_backfill.get_project_name", return_value="mock-project")
    def test_dry_run_without_running_container(self, mock_project, mock_container):
        """Dry-run previews commands without requiring Docker state."""
        runner = CliRunner()
        result = runner.invoke(
            backfill,
            [
                "glucose_entries",
                "--start-date",
                "2024-01-01",
                "--end-date",
                "2024-01-01",
                "--dry-run",
            ],
        )
        assert result.exit_code == 0
        assert "docker exec" in result.output

    @patch("phlo_dagster.cli_backfill.find_dagster_container", return_value="mock-container")
    @patch("phlo_dagster.cli_backfill.get_project_name", return_value="mock-project")
    def test_dry_run_with_partitions(self, mock_project, mock_container):
        """Display commands with explicit partitions."""
        runner = CliRunner()
        result = runner.invoke(
            backfill,
            [
                "glucose_entries",
                "--partitions",
                "2024-01-01,2024-01-15,2024-01-31",
                "--dry-run",
            ],
        )
        assert result.exit_code == 0
        assert "Total partitions: 3" in result.output
        assert "2024-01-01" in result.output
        assert "2024-01-15" in result.output
        assert "2024-01-31" in result.output

    @patch("phlo_dagster.cli_backfill.find_dagster_container", return_value="mock-container")
    @patch("phlo_dagster.cli_backfill.get_project_name", return_value="mock-project")
    def test_parallel_option(self, mock_project, mock_container):
        """Accept parallel worker count."""
        runner = CliRunner()
        result = runner.invoke(
            backfill,
            [
                "glucose_entries",
                "--start-date",
                "2024-01-01",
                "--end-date",
                "2024-01-10",
                "--parallel",
                "4",
                "--dry-run",
            ],
        )
        assert result.exit_code == 0
        assert "Parallel workers: 4" in result.output

    def test_invalid_parallel_value(self):
        """Reject invalid parallel worker count."""
        runner = CliRunner()
        result = runner.invoke(
            backfill,
            [
                "glucose_entries",
                "--start-date",
                "2024-01-01",
                "--end-date",
                "2024-01-05",
                "--parallel",
                "0",
                "--dry-run",
            ],
        )
        assert result.exit_code == 2
        assert "must be 1 or more" in result.output

    @patch("phlo_dagster.cli_backfill.find_dagster_container", return_value="mock-container")
    @patch("phlo_dagster.cli_backfill.get_project_name", return_value="mock-project")
    @patch("phlo_dagster.cli_backfill.wait_for_dagster_runtime")
    @patch("phlo_dagster.cli_backfill._materialize_partition")
    def test_backfill_waits_for_runtime_before_partitions(
        self,
        mock_materialize,
        mock_wait,
        mock_project,
        mock_container,
        tmp_path,
        monkeypatch,
    ):
        """Wait for Dagster setup before partition docker exec calls."""
        monkeypatch.chdir(tmp_path)
        order: list[str] = []
        mock_wait.side_effect = lambda container, **_kwargs: order.append(f"wait:{container}")
        mock_materialize.side_effect = lambda *_a, **_k: order.append("materialize") or (True, "ok")

        _run_backfill("dlt_events", ["2024-01-01"], parallel=1)

        assert order == ["wait:mock-container", "materialize"]
        mock_materialize.assert_called_once_with(
            "dlt_events",
            "2024-01-01",
            ANY,
            "mock-container",
            ANY,
            {},
        )

    @patch("phlo_dagster.cli_backfill.find_dagster_container", return_value="mock-container")
    @patch("phlo_dagster.cli_backfill.get_project_name", return_value="mock-project")
    @patch(
        "phlo_dagster.cli_backfill.wait_for_dagster_runtime",
        side_effect=FileNotFoundError("docker"),
    )
    def test_backfill_missing_docker_is_actionable(
        self,
        mock_wait,
        mock_project,
        mock_container,
    ):
        """Missing Docker during readiness checks should not show a traceback."""
        runner = CliRunner()
        result = runner.invoke(
            backfill,
            ["dlt_events", "--partitions", "2024-01-01"],
        )

        assert result.exit_code != 0
        assert "Traceback" not in result.output
        assert "Error: dagster is not available" in result.output
        assert "Make sure the dagster service is running." in result.output
        assert "Run: phlo services start" in result.output

    def test_resume_without_state(self, tmp_path: Path):
        """Reject resume without state file."""
        runner = CliRunner()
        with contextlib.chdir(tmp_path):
            result = runner.invoke(backfill, ["--resume"])
            assert result.exit_code == 1
            assert "No backfill state found" in result.output

    @patch("phlo_dagster.cli_backfill.find_dagster_container", return_value="mock-container")
    @patch("phlo_dagster.cli_backfill.get_project_name", return_value="mock-project")
    def test_large_date_range(self, mock_project, mock_container):
        """Handle 365+ partitions efficiently."""
        runner = CliRunner()
        result = runner.invoke(
            backfill,
            [
                "glucose_entries",
                "--start-date",
                "2024-01-01",
                "--end-date",
                "2024-12-31",
                "--dry-run",
            ],
        )
        assert result.exit_code == 0
        assert "366" in result.output  # 2024 is leap year


class TestBackfillStateManagement:
    """Test backfill state file management."""

    def test_state_file_creation(self, tmp_path):
        """Create state file during backfill."""
        # Change to temp directory for test
        import os

        from phlo_dagster.cli_backfill import _save_backfill_state

        original_cwd = Path.cwd()
        try:
            os.chdir(tmp_path)

            _save_backfill_state(
                "test_asset",
                ["2024-01-02", "2024-01-03"],
                ["2024-01-01"],
            )

            state_file = tmp_path / ".phlo" / "backfill_state.json"
            assert state_file.exists()

            state = json.loads(state_file.read_text())
            assert state["asset_name"] == "test_asset"
            assert state["remaining_partitions"] == ["2024-01-02", "2024-01-03"]
            assert state["completed_partitions"] == ["2024-01-01"]
        finally:
            os.chdir(original_cwd)

    def test_state_file_format(self, tmp_path):
        """State file contains all required fields."""
        import os

        from phlo_dagster.cli_backfill import _save_backfill_state

        original_cwd = Path.cwd()
        try:
            os.chdir(tmp_path)

            _save_backfill_state(
                "glucose_entries",
                ["2024-01-05"],
                ["2024-01-01", "2024-01-02"],
            )

            state_file = tmp_path / ".phlo" / "backfill_state.json"
            state = json.loads(state_file.read_text())

            # Verify all required fields
            assert "asset_name" in state
            assert "remaining_partitions" in state
            assert "completed_partitions" in state
            assert "last_updated" in state

            # Verify timestamp format
            datetime.fromisoformat(state["last_updated"])
        finally:
            os.chdir(original_cwd)


def test_host_wap_backfill_runs_its_launcher_inside_the_stack(monkeypatch):
    """From the host the catalog and engine routes differ from the stack's, so a WAP
    backfill runs in the Dagster container with the same arguments and takes no host lock."""
    from click.testing import CliRunner
    from phlo.config_schema import WapConfig

    from phlo_dagster import cli_backfill, cli_materialize

    forwarded: list[list[str]] = []
    monkeypatch.setattr(cli_materialize, "in_stack_network", lambda: False)
    monkeypatch.setattr(cli_backfill, "load_wap_config", lambda: WapConfig(enabled=True))

    def run(command, **_kwargs):
        forwarded.append(command)
        click.echo('{"status": "success", "data": {"promoted": true}}')

    monkeypatch.setattr(cli_materialize, "run_in_stack", run)
    monkeypatch.setattr(
        cli_backfill,
        "wap_lifecycle_lock",
        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("host must not lock")),
    )

    result = CliRunner().invoke(
        cli_backfill.backfill,
        ["--select", "group:orders", "--partitions", "2026-12-13,2026-12-14", "--json"],
    )

    assert result.exit_code == 0, result.output
    assert forwarded == [
        [
            "phlo",
            "backfill",
            "--select",
            "group:orders",
            "--partitions",
            "2026-12-13,2026-12-14",
            "--json",
        ]
    ]


def test_backfill_timeout_bounds_each_partition_wait_and_is_forwarded(monkeypatch):
    import time as real_time

    from phlo_dagster import cli_backfill

    assert cli_backfill._in_stack_backfill_args(
        asset_name="dlt_orders", partitions="2026-12-13", timeout=120.0
    ) == ["phlo", "backfill", "dlt_orders", "--partitions", "2026-12-13", "--timeout", "120"]

    async def running(**_kwargs):
        return "STARTED"

    monkeypatch.setattr(cli_backfill, "get_run_status", running)
    monkeypatch.setattr(cli_backfill.WapEvidence, "read_report", lambda *_a: {"status": "launched"})
    monkeypatch.setattr(cli_backfill, "_sleep", lambda _s: real_time.sleep(0.2))
    with pytest.raises(click.ClickException, match="Timed out"):
        cli_backfill._wait_for_wap_lifecycle(
            logical_run_id="logical",
            dagster_run_id="run",
            dagster_url="http://dagster",
            access_token=None,
            timeout_seconds=0.5,
        )


@pytest.mark.parametrize("status", ["failed", "cancelled", "launch_rejected"])
def test_backfill_stops_waiting_on_an_unpublishable_run(monkeypatch, status):
    from phlo_dagster import cli_backfill

    async def done(**_kwargs):
        return "SUCCESS"

    monkeypatch.setattr(cli_backfill, "get_run_status", done)
    monkeypatch.setattr(
        cli_backfill.WapEvidence,
        "read_report",
        lambda *_a: {"status": status, "failure_reason": "dagster_run_failure"},
    )
    with pytest.raises(cli_backfill.WapLifecycleTerminalError, match="dagster_run_failure"):
        cli_backfill._wait_for_wap_lifecycle(
            logical_run_id="logical",
            dagster_run_id="run",
            dagster_url="http://dagster",
            access_token=None,
        )


def test_wap_backfill_rebuilds_unpartitioned_assets_in_each_partition_run(monkeypatch):
    """A mixed selection backfills one run per partition, each rebuilding the unpartitioned assets."""
    from phlo.orchestrators.wap.context import WapPartitioning

    from phlo_dagster.cli_backfill import _run_wap_backfill
    from phlo_dagster.wap_selection import WapSelection

    async def resolve(**_kwargs):
        return WapSelection(
            keys=("dlt_orders", "orders_export", "seed_regions"), partitioned_keys=("dlt_orders",)
        )

    monkeypatch.setattr("phlo_dagster.cli_backfill.resolve_wap_selection", resolve)
    prepared: list[dict[str, object]] = []

    def prepare(**kwargs):
        prepared.append(kwargs)
        return SimpleNamespace(
            context=None,
            logical_run_id=kwargs["logical_run_id"],
            branch=f"pipeline-run-{kwargs['logical_run_id']}",
            tags={"phlo/wap_branch": "branch"},
            asset_selection=kwargs["asset_selection"],
            record_launch_result=lambda **_kwargs: True,
        )

    monkeypatch.setattr("phlo_dagster.cli_backfill.prepare_wap_launch", prepare)
    launched: list[dict[str, object]] = []

    async def launch(**kwargs):
        launched.append(kwargs)
        return SimpleNamespace(accepted=True, message="ok", run_id=kwargs["partition_key"])

    monkeypatch.setattr("phlo_dagster.wap_launch.launch_materialize", launch)
    monkeypatch.setattr("phlo_dagster.cli_backfill._wait_for_wap_lifecycle", lambda **_k: None)
    _run_wap_backfill(
        "group:orders",
        ["2024-01-01", "2024-01-02"],
        dagster_url="http://dagster",
        wap_config=SimpleNamespace(
            job_name="__ASSET_JOB",
            repository_location_name="phlo_dagster",
            repository_name="phlo_dagster",
        ),
        access_token="token",
    )
    assert [call["partitioning"] for call in prepared] == [
        WapPartitioning("2024-01-01", ("dlt_orders",)),
        WapPartitioning("2024-01-02", ("dlt_orders",)),
    ]
    assert all(
        call["asset_selection"] == ["dlt_orders", "orders_export", "seed_regions"]
        for call in launched
    )


def test_a_failed_partition_names_its_cause_and_how_to_look_closer(monkeypatch, tmp_path):
    """The process only says "Materialization failed."; the run's journal says why."""
    import json

    from phlo.runs import journal

    from phlo_dagster import cli_backfill

    root = tmp_path / ".phlo" / "runs" / "journal"
    root.mkdir(parents=True)
    monkeypatch.setattr(journal, "journal_root", lambda: root)
    run_id = "65342bd3-0000-4000-8000-000000000000"

    def run_command(cmd, **_kwargs):
        session = next(part for part in cmd if part.startswith("PHLO_RUN_SESSION=")).split("=", 1)[
            1
        ]
        drain = journal.RunJournalDrain(root, session=session)
        event = {
            "event_id": "1",
            "event": "pipeline.step",
            "outcome": "failure",
            "started_at": "2026-12-20T10:00:00Z",
            "observed_at": "2026-12-20T10:00:01Z",
            "attributes": {},
            "error": {
                "exception_type": "ConnectionError",
                "message": "503 from the shop API " + "x" * 400,
            },
            "correlation": {"run_id": run_id, "span_id": "s", "asset_key": "dlt_orders"},
        }
        drain.emit_raw([json.dumps(event).encode()])
        drain.close()
        return 1, "Error: Materialization failed."

    monkeypatch.setattr(
        "phlo_dagster.materialization_command.container_host_identity", lambda _name: (1000, 1000)
    )
    monkeypatch.setattr(cli_backfill._Launches, "run", lambda _self, cmd: run_command(cmd))

    ok, error = cli_backfill._materialize_partition(
        "dlt_orders", "2026-12-20", cli_backfill._Launches(), "demo-dagster-1", DockerBackend(), {}
    )

    assert not ok
    assert error.startswith("ConnectionError: 503 from the shop API")
    # The table shortens the message, never the command that shows the rest.
    shown = cli_backfill._shorten(error)
    assert len(shown) < 350
    assert shown.endswith("...\nphlo why 65342bd3")


def test_a_failure_with_no_journal_keeps_the_process_output(monkeypatch):
    from phlo.runs import journal

    from phlo_dagster import cli_backfill

    monkeypatch.setattr(journal, "journal_root", lambda: None)
    monkeypatch.setattr(
        cli_backfill._Launches, "run", lambda _self, _cmd: (1, "Error: no such asset")
    )

    assert cli_backfill._materialize_partition(
        "nope", "2026-12-20", cli_backfill._Launches(), "demo-dagster-1", DockerBackend(), {}
    ) == (False, "no such asset")


def _backfill_of(monkeypatch, command: str) -> None:
    """Have each day's launch run ``command`` (Python; ``DAY`` is the day) on this computer."""
    from phlo_dagster import cli_backfill

    monkeypatch.setattr(cli_backfill, "find_dagster_container", lambda _project: "demo-dagster-1")
    monkeypatch.setattr(cli_backfill, "get_project_name", lambda: "demo")
    monkeypatch.setattr(cli_backfill, "select_project_container_backend", DockerBackend)
    monkeypatch.setattr(cli_backfill, "wait_for_dagster_runtime", lambda *_a, **_k: None)

    def build(_backend, _container, _asset, day, **options):
        assert options["linked"], "Ctrl-C has to reach the run"
        return [sys.executable, "-c", command.replace("DAY", day)]

    monkeypatch.setattr(cli_backfill, "build_materialization_command", build)


def test_ctrl_c_ends_a_backfill_and_keeps_what_is_left(monkeypatch, tmp_path) -> None:
    """It ran on through every other day, and what was left could not be resumed."""
    monkeypatch.chdir(tmp_path)
    # A run ends when its input closes, as the launcher in the container does.
    _backfill_of(
        monkeypatch,
        "import sys, pathlib; pathlib.Path('DAY').touch(); sys.stdin.read(); sys.exit(130)",
    )

    def interrupt() -> None:
        while not (tmp_path / "2026-01-01").exists():
            time.sleep(0.02)
        os.kill(os.getpid(), signal.SIGINT)

    threading.Thread(target=interrupt, daemon=True).start()
    result = CliRunner().invoke(
        backfill, ["orders", "--start-date", "2026-01-01", "--end-date", "2026-01-04"]
    )
    assert result.exit_code != 0
    assert "phlo backfill --resume" in result.output
    assert not (tmp_path / "2026-01-02").exists()
    state = json.loads((tmp_path / ".phlo/backfill_state.json").read_text())
    assert state["remaining_partitions"] == [f"2026-01-0{day}" for day in range(1, 5)]


def test_a_stop_from_elsewhere_ends_a_backfill_that_a_resume_carries_on(
    monkeypatch, tmp_path
) -> None:
    """Observatory knows none of the days to come, and a resumed load was a second one there."""
    from phlo.orchestrators.backfill_stops import note_stop, read_note

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    _backfill_of(
        monkeypatch,
        "import sys, pathlib; pathlib.Path('DAY').touch(); 'DAY'.endswith('1') or sys.stdin.read()",
    )
    given: list[dict[str, str]] = []
    from phlo_dagster import cli_backfill

    build = cli_backfill.build_materialization_command
    monkeypatch.setattr(
        cli_backfill,
        "build_materialization_command",
        lambda *args, **options: given.append(options["tags"]) or build(*args, **options),
    )

    def stop() -> None:
        while not (tmp_path / "2026-01-02").exists():
            time.sleep(0.02)  # reason: the second day of the command is awaited.
        note_stop(tmp_path, given[0]["phlo/backfill"])

    threading.Thread(target=stop, daemon=True).start()
    days = ["--start-date", "2026-01-01", "--end-date", "2026-01-04"]
    result = CliRunner().invoke(backfill, ["orders", *days])
    assert result.exit_code != 0
    assert "stopped in Observatory" in result.output
    assert not (tmp_path / "2026-01-03").exists()

    _backfill_of(monkeypatch, "")
    again = cli_backfill.build_materialization_command
    monkeypatch.setattr(
        cli_backfill,
        "build_materialization_command",
        lambda *args, **options: given.append(options["tags"]) or again(*args, **options),
    )
    result = CliRunner().invoke(backfill, ["--resume"])
    assert result.exit_code == 0, result.output
    assert len(given) == 5 and all(tags == given[0] for tags in given)
    assert given[0]["phlo/backfill_size"] == "4"
    assert read_note(tmp_path, given[0]["phlo/backfill"]).resumed_at is not None


def test_every_day_of_a_backfill_says_that_it_is_part_of_it(monkeypatch, tmp_path) -> None:
    monkeypatch.chdir(tmp_path)
    _backfill_of(monkeypatch, "")
    given: list[dict[str, str]] = []
    from phlo_dagster import cli_backfill

    build = cli_backfill.build_materialization_command
    monkeypatch.setattr(
        cli_backfill,
        "build_materialization_command",
        lambda *args, **options: given.append(options["tags"]) or build(*args, **options),
    )
    result = CliRunner().invoke(backfill, ["orders", "--partitions", "2026-01-01,2026-01-02"])
    assert result.exit_code == 0, result.output
    assert given[0] == given[1]
    assert given[0]["phlo/backfill"] and given[0]["phlo/backfill_size"] == "2"


def test_delay_keeps_launches_apart_with_several_at_once(monkeypatch, tmp_path) -> None:
    monkeypatch.chdir(tmp_path)
    _backfill_of(
        monkeypatch, "import pathlib, time; pathlib.Path('DAY').write_text(repr(time.time()))"
    )
    result = CliRunner().invoke(
        backfill,
        ["orders", "--partitions", "2026-01-01,2026-01-02,2026-01-03", "--parallel", "3"]
        + ["--delay", "0.4"],
    )
    assert result.exit_code == 0, result.output
    began = sorted(float((tmp_path / f"2026-01-0{day}").read_text()) for day in (1, 2, 3))
    assert all(later - earlier > 0.2 for earlier, later in pairwise(began))


@pytest.mark.parametrize(
    ("options", "problem"),
    [
        (["--partitions", "2026-1-5"], "not a day written YYYY-MM-DD"),
        (["--partitions", "2026-01-05,2026-01-05"], "more than once"),
        (["--partitions", "2026-01-05", "--start-date", "2026-01-01"], "not both"),
    ],
)
def test_backfill_refuses_days_it_would_misread(options: list[str], problem: str) -> None:
    result = CliRunner().invoke(backfill, ["orders", *options])
    assert result.exit_code == 2
    assert problem in result.output


def test_backfill_refuses_a_timeout_that_would_limit_nothing(monkeypatch, tmp_path):
    """Without WAP nothing waits for a publication, so --timeout must not be taken silently."""
    monkeypatch.setattr("phlo_dagster.cli_backfill.BACKFILL_STATE_FILE", tmp_path / "state.json")
    result = CliRunner().invoke(
        backfill, ["orders", "--partitions", "2024-01-01", "--timeout", "60", "--dry-run"]
    )
    assert result.exit_code == 2
    assert "max_runtime_seconds" in result.output

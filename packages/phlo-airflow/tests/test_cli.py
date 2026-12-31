"""``phlo run`` / ``phlo status`` on Airflow: the command they run and what they print."""

from __future__ import annotations

import io
import json
import time

import pytest
from click.testing import CliRunner
from phlo.runs.tree import Cause

from phlo_airflow import cli


class _FakeProcess:
    def __init__(self, lines, returncode):
        self.stdout = io.StringIO(
            "".join(
                json.dumps(line) + "\n" if isinstance(line, dict) else line + "\n" for line in lines
            )
        )
        self._returncode = returncode
        # The runner's standard input is the link that stops it on Ctrl-C.
        self.stdin = io.StringIO()
        self.stderr = None
        self.returncode = None

    def wait(self, timeout=None):
        self.returncode = self._returncode
        return self._returncode


@pytest.fixture
def scheduler(monkeypatch):
    calls = {}

    def install(lines, returncode=0):
        monkeypatch.setattr(cli, "_exec_command", lambda child: ["exec", *child])

        def popen(command, **kwargs):
            calls["command"] = command
            return _FakeProcess(lines, returncode)

        monkeypatch.setattr(cli.subprocess, "Popen", popen)
        return calls

    return install


def test_partition_defaults_to_latest_complete_day(scheduler, monkeypatch):
    monkeypatch.setattr(
        "phlo.orchestrators.partition_keys.last_daily_partition_key", lambda: "2026-12-15"
    )
    calls = scheduler(
        [
            {
                "event": "finished",
                "dag_id": "phlo_orders",
                "run_id": "manual__x",
                "state": "success",
                "assets": ["orders"],
            }
        ]
    )
    result = CliRunner().invoke(cli.run_assets, ["orders"])
    assert result.exit_code == 0, result.output
    assert calls["command"][:6] == [
        "exec",
        "python",
        "-m",
        "phlo_airflow.runs",
        "materialize",
        "orders",
    ]
    assert calls["command"][6:8] == ["--partition", "2026-12-15"]
    assert "✓ orders" in result.output


def test_range_and_flags_are_passed(scheduler, tmp_path, monkeypatch):
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    calls = scheduler([])
    result = CliRunner().invoke(
        cli.run_assets,
        [
            "--select",
            "kind:dbt",
            "--partition-range",
            "2026-01-01..2026-01-02",
            "--keep-going",
            "--no-contract-refresh",
            "--tag",
            "team=a",
        ],
    )
    assert result.exit_code == 0, result.output
    command = calls["command"]
    assert command.count("--partition") == 2
    assert "--keep-going" in command and "--no-contract-refresh" in command
    tags = dict(command[at + 1].split("=", 1) for at, word in enumerate(command) if word == "--tag")
    assert (tags["team"], tags["phlo/backfill_size"]) == ("a", "2")


def test_a_stop_from_elsewhere_ends_the_days_and_a_resume_goes_on_with_them(
    scheduler, tmp_path, monkeypatch
):
    """The runner in the scheduler alone knows the days to come."""
    from phlo.orchestrators.backfill_stops import note_stop

    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    given = []

    def stream(command, on_event):
        tags = dict(
            command[at + 1].split("=", 1) for at, word in enumerate(command) if word == "--tag"
        )
        given.append((command.count("--partition"), tags))
        on_event(
            {
                "event": "finished",
                "partition": "2026-01-01",
                "state": "success",
                "assets": ["orders"],
            }
        )
        if len(given) == 1:
            note_stop(tmp_path, tags["phlo/backfill"])
            time.sleep(30)  # reason: the noted stop interrupts it.
        return 0, []

    monkeypatch.setattr(cli, "_exec_command", list)
    monkeypatch.setattr(cli, "_stream", stream)
    days = ["--start-date", "2026-01-01", "--end-date", "2026-01-03"]
    result = CliRunner().invoke(cli.backfill, ["orders", *days])
    assert result.exit_code == 130
    assert "stopped in Observatory" in result.output
    assert "2 of 3 days are still to build" in result.output

    CliRunner().invoke(cli.backfill, ["--resume"])
    assert [days for days, _tags in given] == [3, 2]
    assert given[0][1] == given[1][1]


def test_failed_run_exits_non_zero_and_names_tasks(scheduler):
    scheduler(
        [
            {
                "event": "finished",
                "dag_id": "phlo_orders",
                "run_id": "manual__x",
                "assets": ["orders"],
                "state": "failed",
                "tasks": {"materialize": "failed"},
            }
        ],
        returncode=1,
    )
    result = CliRunner().invoke(cli.run_assets, ["orders", "--no-default-partition"])
    assert result.exit_code == 1
    assert "phlo_orders failed (tasks: materialize)" in result.output


def test_json_result(scheduler):
    scheduler(
        [
            {
                "event": "finished",
                "dag_id": "phlo_orders",
                "run_id": "manual__x",
                "state": "success",
                "assets": ["orders"],
            }
        ]
    )
    result = CliRunner().invoke(cli.run_assets, ["orders", "--no-default-partition", "--json"])
    payload = json.loads(result.output)
    assert payload["status"] == "success"
    assert payload["data"]["runs"][0]["dag_id"] == "phlo_orders"


def test_scheduler_down_is_reported(scheduler):
    scheduler(['service "airflow-scheduler" is not running'], returncode=1)
    result = CliRunner().invoke(cli.run_assets, ["orders", "--no-default-partition"])
    assert result.exit_code != 0
    assert "airflow-scheduler is not available" in result.output


def test_bad_tag_is_a_usage_error(scheduler):
    scheduler([])
    result = CliRunner().invoke(cli.run_assets, ["orders", "--tag", "nope"])
    assert result.exit_code == 2


def test_status_lists_latest_runs(scheduler):
    scheduler(
        [
            {
                "event": "asset_status",
                "dag_id": "phlo_orders",
                "run_id": "manual__x",
                "assets": ["orders"],
                "state": "success",
                "finished_at": "2026-12-16T01:00:00",
            }
        ]
    )
    result = CliRunner().invoke(cli.status, [])
    assert result.exit_code == 0, result.output
    assert "orders  ✓ success  2026-12-16 01:00" in result.output


def test_failure_names_its_cause_from_the_journal(scheduler, monkeypatch):
    scheduler(
        [
            {
                "event": "finished",
                "dag_id": "phlo_refunds",
                "assets": ["refunds"],
                "run_id": "manual__x",
                "state": "failed",
                "tasks": {"materialize": "failed"},
            }
        ],
        returncode=1,
    )
    monkeypatch.setattr(
        "phlo.cli.run_result._cause",
        lambda run_id, _asset: Cause("refunds", None, None, f"boom in {run_id}"),
    )
    result = CliRunner().invoke(cli.run_assets, ["refunds", "--no-default-partition"])
    assert "  Cause   boom in manual__x" in result.output


PUBLISHED = {
    "event": "wap_outcome",
    "published": True,
    "status": "promoted",
    "reason_code": "published",
    "logical_run_id": "airflow-1",
    "run_id": "airflow-batch-1",
    "target_ref": "main",
    "commit_hash": "abc123",
}


@pytest.mark.parametrize("output_json", [False, True])
def test_wait_reports_the_publication_commit(scheduler, output_json):
    calls = scheduler(
        [
            {
                "event": "finished",
                "dag_id": "phlo_orders",
                "run_id": "manual__x",
                "state": "success",
                "assets": ["orders"],
            },
            PUBLISHED,
        ]
    )
    args = ["orders", "--no-default-partition", "--wait", *(["--json"] if output_json else [])]
    result = CliRunner().invoke(cli.run_assets, args)
    assert result.exit_code == 0, result.output
    assert "--wait" in calls["command"]
    if output_json:
        payload = json.loads(result.output)
        assert payload["reason_code"] == "run_published"
        assert payload["data"]["publication"]["commit_hash"] == "abc123"
    else:
        assert "  Live   on main at abc123" in result.output


@pytest.mark.parametrize("output_json", [False, True])
def test_wait_exits_non_zero_with_the_reason(scheduler, output_json):
    blocked = {
        **PUBLISHED,
        "published": False,
        "status": "promotion_blocked",
        "reason_code": "approval_required",
        "commit_hash": None,
    }
    scheduler(
        [
            {
                "event": "finished",
                "dag_id": "phlo_orders",
                "run_id": "manual__x",
                "state": "success",
                "assets": ["orders"],
            },
            blocked,
        ],
        1,
    )
    args = ["orders", "--no-default-partition", "--wait", *(["--json"] if output_json else [])]
    result = CliRunner().invoke(cli.run_assets, args)
    assert result.exit_code == 1
    if output_json:
        assert json.loads(result.output)["reason_code"] == "approval_required"
    else:
        assert (
            "! orders waits for approval\n\n  Checks   passed; the data is not live yet"
            in result.output
        )
        assert "phlo wap approve airflow-1" in result.output


def test_the_runner_is_told_who_launched(scheduler, monkeypatch):
    monkeypatch.setattr(cli, "_launched_by", lambda: "gareth")
    calls = scheduler(
        [
            {
                "event": "finished",
                "dag_id": "phlo_orders",
                "run_id": "manual__x",
                "state": "success",
                "assets": ["orders"],
            }
        ]
    )
    CliRunner().invoke(cli.run_assets, ["orders", "--no-default-partition"])
    command = calls["command"]
    assert command[command.index("--launched-by") + 1] == "gareth"


def test_the_runner_in_the_scheduler_is_linked_to_this_command(monkeypatch, tmp_path):
    """exec forwards no signal: Ctrl-C here closes the runner's input, which stops it."""
    monkeypatch.setattr(
        "phlo.cli.commands.services.utils.ensure_phlo_dir", lambda: tmp_path / ".phlo"
    )
    monkeypatch.setattr(
        "phlo.cli.infrastructure.compose.compose_base_cmd",
        lambda **_kwargs: ["docker", "compose"],
    )
    monkeypatch.setattr(
        "phlo.cli.infrastructure.compose.host_identity_exec_args", lambda service: []
    )
    monkeypatch.setattr("phlo.cli.infrastructure.utils.get_project_name", lambda: "shop")
    monkeypatch.setattr("phlo.plugins.compose.secret_env.with_secret_env", lambda child: child)

    command = cli._exec_command(["python", "-m", "phlo_airflow.runs", "status"])

    assert command[:6] == ["docker", "compose", "exec", "-T", "-e", "PHLO_STOP_WITH_LAUNCHER=1"]
    assert "-i=false" not in command and "--interactive=false" not in command


def test_a_full_refresh_takes_no_partition(scheduler):
    calls = scheduler([])
    result = CliRunner().invoke(cli.run_assets, ["orders", "--full-refresh"])
    assert result.exit_code == 0, result.output
    assert "--full-refresh" in calls["command"] and "--partition" not in calls["command"]

    result = CliRunner().invoke(cli.run_assets, ["orders", "--full-refresh", "-p", "2026-01-01"])
    assert result.exit_code == 2 and "rebuilds whole tables, not days" in result.output

    result = CliRunner().invoke(cli.run_assets, ["orders", "--full-refresh", "--dry-run"])
    assert "Every table that orders selects is rebuilt from scratch" in result.output


def test_materialize_refuses_an_asset_together_with_a_selection(scheduler):
    scheduler([])
    result = CliRunner().invoke(cli.run_assets, ["orders", "--select", "stg", "--dry-run"])
    assert result.exit_code == 2
    assert "Give ASSET_NAME or --select, not both" in result.output

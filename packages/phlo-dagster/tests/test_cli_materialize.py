"""Behavioral tests for the `phlo materialize` CLI command.

Uses fake container backends and patched runtime waits to cover WAP-enabled
launches, contract-refresh defaults, and actionable failure reporting without
live services.
"""

import io
import json
from subprocess import PIPE, STDOUT
from types import SimpleNamespace
from unittest.mock import patch

import click
import httpx
import pytest
from click.testing import CliRunner
from phlo.config_schema import WapConfig

from phlo_dagster.cli_materialize import materialize, wait_for_dagster_runtime


@pytest.fixture(autouse=True)
def _isolated_wap_queue(monkeypatch, tmp_path):
    """WAP launches queue in the project's .phlo: keep each test's out of the checkout."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))


pytestmark = pytest.mark.usefixtures("synthetic_wap_context")


class FakePodmanBackend:
    name = "podman"

    def container_exec_cmd(
        self, *, container_name, command, env=None, workdir=None, user=None, interactive=False
    ):
        cmd = ["podman", "exec"]
        if user:
            cmd.extend(["--user", user])
        for key, value in (env or {}).items():
            cmd.extend(["-e", f"{key}={value}"])
        if workdir:
            cmd.extend(["-w", workdir])
        cmd.append(container_name)
        cmd.extend(command)
        return cmd


def test_materialize_help_is_user_facing() -> None:
    result = CliRunner().invoke(materialize, ["--help"])

    assert result.exit_code == 0
    assert "Materialize Dagster assets via the configured container backend." in result.output
    assert "Args:" not in result.output
    assert "Returns:" not in result.output
    assert "Raises:" not in result.output


def test_wait_for_dagster_runtime_uses_ready_marker(monkeypatch) -> None:
    calls = []

    def fake_run(cmd, check, capture_output, text):
        calls.append(cmd)

        class Result:
            returncode = 0

        return Result()

    monkeypatch.setattr("phlo_dagster.cli_materialize.subprocess.run", fake_run)

    wait_for_dagster_runtime("dagster-1", timeout_seconds=0.1)

    assert len(calls) == 1
    command = calls[0]
    assert command[:3] == ["docker", "exec", "dagster-1"]
    shell = command[-1]
    assert "test -f /tmp/phlo-dagster-ready" in shell
    assert "phlo_dagster.framework.definitions" in shell


async def _ready(*_args, **_kwargs) -> None:
    """Stub the Dagster HTTP readiness wait: the launch behaviour is under test."""


def test_wait_for_dagster_runtime_uses_selected_backend(monkeypatch) -> None:
    calls = []

    def fake_run(cmd, check, capture_output, text):
        calls.append(cmd)

        class Result:
            returncode = 0

        return Result()

    monkeypatch.setattr("phlo_dagster.cli_materialize.subprocess.run", fake_run)

    wait_for_dagster_runtime("dagster-1", timeout_seconds=0.1, backend=FakePodmanBackend())

    assert calls[0][:3] == ["podman", "exec", "dagster-1"]


def test_wait_for_dagster_runtime_times_out(monkeypatch) -> None:
    def fake_run(cmd, check, capture_output, text):
        class Result:
            returncode = 1

        return Result()

    monkeypatch.setattr("phlo_dagster.cli_materialize.subprocess.run", fake_run)
    monkeypatch.setattr("phlo_dagster.cli_materialize._sleep", lambda seconds: None)

    try:
        wait_for_dagster_runtime("dagster-1", timeout_seconds=0)
    except RuntimeError as exc:
        assert "still finishing runtime setup" in str(exc)
        assert "phlo services logs --tail 120 dagster" in str(exc)
    else:
        raise AssertionError("expected RuntimeError")


@patch("phlo_dagster.cli_materialize.find_dagster_container", return_value="mock-container")
@patch("phlo_dagster.cli_materialize.get_project_name", return_value="mock-project")
def test_materialize_sets_contract_refresh_env_by_default(mock_project, mock_container) -> None:
    """Dry-run command enables contract refresh by default."""
    runner = CliRunner()
    result = runner.invoke(materialize, ["dlt_orders", "--dry-run"])

    assert result.exit_code == 0
    assert "PHLO_AUTO_REFRESH_CONTRACTS=1" in result.output
    assert "PHLO_CONTRACT_REFRESH_SELECTION=dlt_orders" in result.output


@patch("phlo_dagster.cli_materialize.find_dagster_container", return_value="mock-container")
@patch("phlo_dagster.cli_materialize.get_project_name", return_value="mock-project")
def test_materialize_can_disable_contract_refresh(mock_project, mock_container) -> None:
    """Dry-run command supports opt-out contract refresh flag."""
    runner = CliRunner()
    result = runner.invoke(
        materialize,
        ["dlt_orders", "--dry-run", "--no-contract-refresh"],
    )

    assert result.exit_code == 0
    assert "PHLO_AUTO_REFRESH_CONTRACTS=0" in result.output


def test_enabled_wap_materialize_uses_graphql_launch_and_retains_a_rejected_branch(
    monkeypatch,
) -> None:
    cleaned: list[bool] = []
    records: list[dict[str, str | None]] = []

    class Launch:
        context = None
        logical_run_id = "request-42"
        branch = "pipeline-run-request-42"
        tags = {
            "phlo/run_id": logical_run_id,
            "phlo/wap_branch": branch,
            "phlo/ref": branch,
        }

        def cleanup_if_created(self) -> None:
            cleaned.append(True)

        def record_launch_result(self, **kwargs) -> bool:
            records.append(kwargs)
            return True

    async def rejected_launch(**kwargs):
        assert kwargs["asset_key_path"] == "dlt_orders"
        assert kwargs["job_name"] == "__ASSET_JOB"
        assert kwargs["idempotency_key"] == "request-42"
        assert kwargs["tags"] == Launch.tags
        assert kwargs["repository_location_name"] == "phlo_dagster"
        assert kwargs["repository_name"] == "phlo_dagster"
        assert kwargs["access_token"] == "user-access-token"
        return type(
            "Result", (), {"accepted": False, "message": "Dagster rejected run", "run_id": None}
        )()

    monkeypatch.setattr(
        "phlo_dagster.cli_materialize.load_wap_config",
        lambda: type(
            "Config",
            (),
            {
                "enabled": True,
                "dagster_url": "http://dagster/graphql",
                "job_name": "__ASSET_JOB",
                "repository_location_name": "phlo_dagster",
                "repository_name": "phlo_dagster",
            },
        )(),
    )
    monkeypatch.setattr(
        "phlo_dagster.cli_materialize.uuid.uuid4",
        lambda: type("ID", (), {"hex": "request-42"})(),
    )
    monkeypatch.setattr("phlo_dagster.cli_materialize.prepare_wap_launch", lambda **_: Launch())
    monkeypatch.setattr("phlo_dagster.wap_launch.launch_materialize", rejected_launch)
    monkeypatch.setattr("phlo_dagster.cli_materialize.wait_for_dagster_http", _ready)
    monkeypatch.setenv("PHLO_DAGSTER_ACCESS_TOKEN", "user-access-token")

    result = CliRunner().invoke(
        materialize,
        [
            "dlt_orders",
        ],
    )

    assert result.exit_code != 0
    assert "Dagster rejected run" in result.output
    assert cleaned == []
    assert records == [{"status": "launch_rejected", "error": "Dagster rejected run"}]


def test_enabled_wap_materialize_retains_new_branch_after_ambiguous_transport_failure(
    monkeypatch,
) -> None:
    cleaned: list[bool] = []
    records: list[dict[str, str | None]] = []

    class Launch:
        context = None
        logical_run_id = "request-42"
        branch = "pipeline-run-request-42"
        tags = {
            "phlo/run_id": logical_run_id,
            "phlo/wap_branch": branch,
            "phlo/ref": branch,
        }

        def cleanup_if_created(self) -> None:
            cleaned.append(True)

        def record_launch_result(self, **kwargs) -> bool:
            records.append(kwargs)
            return True

    async def timeout_launch(**_kwargs):
        raise httpx.ReadTimeout("response lost")

    monkeypatch.setattr(
        "phlo_dagster.cli_materialize.load_wap_config",
        lambda: type(
            "Config",
            (),
            {
                "enabled": True,
                "dagster_url": "http://dagster/graphql",
                "job_name": "__ASSET_JOB",
                "repository_location_name": None,
                "repository_name": None,
            },
        )(),
    )
    monkeypatch.setattr("phlo_dagster.cli_materialize.prepare_wap_launch", lambda **_: Launch())
    monkeypatch.setattr("phlo_dagster.wap_launch.launch_materialize", timeout_launch)
    monkeypatch.setattr("phlo_dagster.cli_materialize.wait_for_dagster_http", _ready)

    result = CliRunner().invoke(
        materialize,
        [
            "dlt_orders",
        ],
    )

    assert result.exit_code != 0
    assert cleaned == []
    assert records[0]["status"] == "launch_ambiguous"
    assert "response lost" in str(records[0]["error"])


def _wap_config(**overrides):
    return WapConfig(enabled=True, dagster_url="http://localhost:3000/graphql", **overrides)


def _capture_launch(monkeypatch, *, keys, partitioned, refreshable=()):
    """Record what a WAP materialize seals and submits for a resolved selection."""
    from phlo_dagster.wap_selection import WapSelection

    captured: dict = {}

    async def resolve(*, selection, **kwargs):
        captured["selection"] = selection
        captured["resolve"] = kwargs
        partitioned_keys = keys if partitioned is True else tuple(partitioned or ())
        return WapSelection(
            keys=keys, partitioned_keys=partitioned_keys, refreshable_keys=refreshable
        )

    class Launch:
        context = None
        logical_run_id = "request-42"
        branch = "pipeline-run-request-42"
        tags = {"phlo/run_id": logical_run_id}

        def __init__(self, asset_selection):
            self.asset_selection = tuple(asset_selection)

        def record_launch_result(self, **_kwargs):
            return True

    def prepare(**kwargs):
        captured["sealed"] = tuple(kwargs["asset_selection"])
        captured["partitioning"] = kwargs.get("partitioning")
        return Launch(kwargs["asset_selection"])

    async def launch(**kwargs):
        captured["launch"] = kwargs
        return type("Result", (), {"accepted": True, "message": "", "run_id": "run-1"})()

    monkeypatch.setattr("phlo_dagster.cli_materialize.load_wap_config", _wap_config)
    monkeypatch.setattr("phlo_dagster.cli_materialize.resolve_wap_selection", resolve)
    monkeypatch.setattr("phlo_dagster.cli_materialize.prepare_wap_launch", prepare)
    monkeypatch.setattr("phlo_dagster.cli_materialize.discover_capabilities", lambda: None)
    monkeypatch.setattr("phlo_dagster.cli_materialize.wait_for_dagster_http", _ready)
    monkeypatch.setattr("phlo_dagster.wap_launch.launch_materialize", launch)
    return captured


def test_enabled_wap_materializes_a_selection_as_one_run(monkeypatch) -> None:
    """--select seals every selected asset on one branch and launches one Dagster run."""
    keys = ("dbt_orders", "dlt_orders", "stg/orders")
    captured = _capture_launch(monkeypatch, keys=keys, partitioned=True)

    result = CliRunner().invoke(
        materialize, ["--select", "group:orders", "--partition", "2026-12-15", "--json"]
    )

    assert result.exit_code == 0, result.output
    assert captured["selection"] == "group:orders"
    assert captured["resolve"]["job_name"] == "__ASSET_JOB"
    assert captured["sealed"] == keys
    assert captured["launch"]["asset_selection"] == list(keys)
    assert captured["launch"]["partition_key"] == "2026-12-15"
    payload = json.loads(result.output)
    assert payload["data"]["assets"] == list(keys)
    assert payload["data"]["selection"] == "group:orders"


def test_enabled_wap_runs_unpartitioned_assets_with_a_partition_in_one_run(monkeypatch) -> None:
    """Seeds and exports around daily marts launch, seal and publish as one run."""
    from phlo.orchestrators.wap.context import WapPartitioning

    keys = ("dlt_orders", "fct_orders", "orders_export", "seed_regions")
    captured = _capture_launch(monkeypatch, keys=keys, partitioned=("dlt_orders", "fct_orders"))

    result = CliRunner().invoke(
        materialize, ["--select", "group:orders", "--partition", "2026-12-15", "--json"]
    )

    assert result.exit_code == 0, result.output
    assert captured["sealed"] == keys
    assert captured["partitioning"] == WapPartitioning("2026-12-15", ("dlt_orders", "fct_orders"))
    assert captured["launch"]["asset_selection"] == list(keys)
    assert captured["launch"]["partition_key"] == "2026-12-15"
    payload = json.loads(result.output)
    assert payload["data"]["partitioned_assets"] == ["dlt_orders", "fct_orders"]


def test_enabled_wap_refuses_partitioned_assets_without_a_partition(monkeypatch) -> None:
    captured = _capture_launch(
        monkeypatch, keys=("dlt_orders", "seed_regions"), partitioned=("dlt_orders",)
    )

    result = CliRunner().invoke(materialize, ["--select", "group:orders", "--no-default-partition"])

    assert result.exit_code != 0
    assert "pass --partition" in result.output
    assert "sealed" not in captured


def test_enabled_wap_rebuilds_partitioned_assets_whole(monkeypatch) -> None:
    """A full refresh seals no partition, and refuses an asset that cannot rebuild."""
    from phlo.orchestrators.wap.context import WapPartitioning

    keys = ("fct_orders", "seed_regions")
    captured = _capture_launch(
        monkeypatch, keys=keys, partitioned=("fct_orders",), refreshable=keys
    )
    result = CliRunner().invoke(materialize, ["--select", "group:orders", "--full-refresh"])
    assert result.exit_code == 0, result.output
    assert "Rebuilding from scratch: fct_orders, seed_regions" in result.output
    assert captured["partitioning"] == WapPartitioning(None, ())
    assert captured["launch"]["partition_key"] is None
    assert captured["launch"]["tags"]["phlo/full_refresh_asset"] == "fct_orders,seed_regions"

    captured = _capture_launch(monkeypatch, keys=keys, partitioned=True, refreshable=keys[:1])
    result = CliRunner().invoke(materialize, ["--select", "group:orders", "--full-refresh"])
    assert result.exit_code != 0
    assert "No full refresh of seed_regions" in result.output
    assert "sealed" not in captured


def test_enabled_wap_drops_the_default_partition_for_unpartitioned_assets(monkeypatch) -> None:
    captured = _capture_launch(monkeypatch, keys=("seed_regions",), partitioned=False)

    result = CliRunner().invoke(materialize, ["seed_regions"])

    assert result.exit_code == 0, result.output
    assert captured["launch"]["partition_key"] is None


def test_enabled_wap_refuses_a_partition_for_unpartitioned_assets(monkeypatch) -> None:
    captured = _capture_launch(monkeypatch, keys=("seed_regions",), partitioned=False)

    result = CliRunner().invoke(materialize, ["seed_regions", "--partition", "2026-12-15"])

    assert result.exit_code != 0
    assert "is not partitioned" in result.output
    assert "sealed" not in captured


def test_enabled_wap_refuses_an_unknown_selection_before_creating_a_branch(monkeypatch) -> None:
    from phlo_dagster.wap_selection import WapSelectionError

    captured = _capture_launch(monkeypatch, keys=("x",), partitioned=True)

    async def unknown(**_kwargs):
        raise WapSelectionError("No asset matches 'nope'")

    monkeypatch.setattr("phlo_dagster.cli_materialize.resolve_wap_selection", unknown)

    result = CliRunner().invoke(materialize, ["--select", "nope"])

    assert result.exit_code != 0
    assert "No asset matches 'nope'" in result.output
    assert "sealed" not in captured
    assert "--wap" not in CliRunner().invoke(materialize, ["--help"]).output


@pytest.mark.parametrize("output_json", [True, False])
def test_wap_wait_exits_zero_only_once_published(monkeypatch, output_json) -> None:
    from phlo_dagster.wap_wait import WapOutcome

    _capture_launch(monkeypatch, keys=("dlt_orders",), partitioned=True)
    waited = {}

    def wait(**kwargs):
        waited.update(kwargs)
        return WapOutcome(True, "promoted", "published", "request-42", "run-1", "main", "abc123")

    monkeypatch.setattr("phlo_dagster.cli_materialize.wait_for_wap_outcome", wait)
    args = ["dlt_orders", "--wait", "--timeout", "120"]
    result = CliRunner().invoke(materialize, [*args, "--json"] if output_json else args)

    assert result.exit_code == 0, result.output
    assert waited["run_id"] == "run-1" and waited["timeout_seconds"] == 120
    if output_json:
        payload = json.loads(result.output)
        assert payload["reason_code"] == "materialization_published"
        assert payload["data"]["publication"]["commit_hash"] == "abc123"
    else:
        assert "Published dlt_orders to main at abc123" in result.output


@pytest.mark.parametrize("output_json", [True, False])
def test_wap_wait_exits_non_zero_with_the_reason(monkeypatch, output_json) -> None:
    from phlo_dagster.wap_wait import WapOutcome

    _capture_launch(monkeypatch, keys=("dlt_orders",), partitioned=True)
    monkeypatch.setattr(
        "phlo_dagster.cli_materialize.wait_for_wap_outcome",
        lambda **_k: WapOutcome(
            False, "promotion_blocked", "approval_required", "request-42", "run-1", "main"
        ),
    )
    args = ["dlt_orders", "--wait"]
    result = CliRunner().invoke(materialize, [*args, "--json"] if output_json else args)

    assert result.exit_code == 1
    if output_json:
        payload = json.loads(result.output)
        assert payload["status"] == "error"
        assert payload["reason_code"] == "approval_required"
        assert payload["data"]["publication"]["published"] is False
    else:
        assert "waiting for approval" in result.output
        assert "Run: phlo wap approve request-42" in result.output
        assert "failed" not in result.output


def test_timeout_needs_wait() -> None:
    result = CliRunner().invoke(materialize, ["dlt_orders", "--timeout", "60"])
    assert result.exit_code != 0
    assert "--timeout applies to --wait" in result.output


def test_in_stack_wap_command_forwards_wait_and_timeout() -> None:
    from phlo_dagster.cli_materialize import WapTarget, wap_in_stack_command

    class Backend:
        name = "docker"

        def container_exec_cmd(
            self, *, container_name, user, env, workdir, command, interactive=False
        ):
            return command

    command = wap_in_stack_command(
        Backend(),
        "dagster",
        WapTarget("dlt_orders", partition="2026-12-15", wait=True, timeout=90),
        dry_run=False,
        output_json=False,
        environment=None,
    )
    assert command[-3:] == ["--wait", "--timeout", "90"]


def test_in_stack_wap_command_forwards_the_selection_and_explicit_partition_only() -> None:
    from phlo_dagster.cli_materialize import WapTarget, wap_in_stack_command

    class Backend:
        name = "docker"

        def container_exec_cmd(
            self, *, container_name, user, env, workdir, command, interactive=False
        ):
            return command

    def command(target):
        return wap_in_stack_command(
            Backend(), "dagster", target, dry_run=False, output_json=False, environment=None
        )

    selected = command(WapTarget("group:orders", is_select=True, partition="2026-12-15"))
    assert selected[-5:] == ["materialize", "--select", "group:orders", "--partition", "2026-12-15"]
    # A default partition is chosen again in the stack, once the selection is known.
    defaulted = command(WapTarget("dlt_orders", partition="2026-12-15", partition_is_default=True))
    assert defaulted[-2:] == ["materialize", "dlt_orders"]
    assert command(WapTarget("dlt_orders"))[-3:] == [
        "materialize",
        "dlt_orders",
        "--no-default-partition",
    ]


@pytest.mark.parametrize("launcher", [None, "local:ana"])
def test_enabled_wap_materialize_uses_project_configuration(monkeypatch, launcher) -> None:
    """The launch carries who ran it, for the commit that later publishes it."""
    captured: dict[str, str] = {}
    monkeypatch.setattr("phlo_dagster.materialization_command.launched_by", lambda: launcher)
    discovery_calls: list[bool] = []

    class Launch:
        context = None
        logical_run_id = "request-42"
        branch = "pipeline-run-request-42"
        tags = {
            "phlo/run_id": logical_run_id,
            "phlo/wap_branch": branch,
            "phlo/ref": branch,
        }

        def cleanup_if_created(self) -> None:
            raise AssertionError("accepted launches retain their branch")

        def record_launch_result(self, **_kwargs) -> bool:
            return True

    async def accepted_launch(**kwargs):
        captured.update(
            {
                "repository_location_name": kwargs["repository_location_name"],
                "repository_name": kwargs["repository_name"],
                "access_token": kwargs["access_token"],
                "tags": kwargs["tags"],
            }
        )
        return type("Result", (), {"accepted": True, "message": "", "run_id": "run-1"})()

    def prepared_launch(**_kwargs):
        assert discovery_calls == [True]
        return Launch()

    monkeypatch.setenv("PHLO_DAGSTER_ACCESS_TOKEN", "verified-user-token")
    monkeypatch.setattr(
        "phlo_dagster.cli_materialize.load_wap_config",
        lambda: type(
            "Config",
            (),
            {
                "enabled": True,
                "dagster_url": "http://dagster/graphql",
                "job_name": "__ASSET_JOB",
                "repository_location_name": "phlo_dagster",
                "repository_name": "phlo_dagster",
            },
        )(),
    )
    monkeypatch.setattr(
        "phlo_dagster.cli_materialize.uuid.uuid4",
        lambda: type("ID", (), {"hex": "request-42"})(),
    )
    monkeypatch.setattr(
        "phlo_dagster.cli_materialize.discover_capabilities", lambda: discovery_calls.append(True)
    )
    monkeypatch.setattr("phlo_dagster.cli_materialize.prepare_wap_launch", prepared_launch)
    monkeypatch.setattr("phlo_dagster.wap_launch.launch_materialize", accepted_launch)
    monkeypatch.setattr("phlo_dagster.cli_materialize.wait_for_dagster_http", _ready)

    result = CliRunner().invoke(
        materialize,
        ["dlt_orders"],
    )

    assert result.exit_code == 0, result.output
    assert captured == {
        "repository_location_name": "phlo_dagster",
        "repository_name": "phlo_dagster",
        "access_token": "verified-user-token",
        "tags": {
            "phlo/run_id": "request-42",
            "phlo/wap_branch": "pipeline-run-request-42",
            "phlo/ref": "pipeline-run-request-42",
            **({"phlo/launched_by": launcher} if launcher else {}),
        },
    }
    assert discovery_calls == [True]


def test_enabled_wap_materialize_waits_for_http_before_launch(monkeypatch) -> None:
    """A warming webserver must be waited out, not failed as an ambiguous launch."""
    calls: list[tuple[str, str]] = []

    class Launch:
        context = None
        logical_run_id = "request-42"
        branch = "pipeline-run-request-42"
        tags = {"phlo/run_id": logical_run_id}

        def record_launch_result(self, **kwargs):
            return True

    async def recording_wait(url, **_kwargs):
        calls.append(("wait", url))

    async def recording_launch(**_kwargs):
        calls.append(("launch", ""))
        return type("Result", (), {"accepted": True, "message": "", "run_id": "run-1"})()

    monkeypatch.setattr(
        "phlo_dagster.cli_materialize.load_wap_config",
        lambda: type(
            "Config",
            (),
            {
                "enabled": True,
                "dagster_url": "http://dagster/graphql",
                "job_name": "__ASSET_JOB",
                "repository_location_name": None,
                "repository_name": None,
            },
        )(),
    )
    monkeypatch.setattr("phlo_dagster.cli_materialize.wait_for_dagster_http", recording_wait)
    monkeypatch.setattr("phlo_dagster.cli_materialize.prepare_wap_launch", lambda **_: Launch())
    monkeypatch.setattr("phlo_dagster.wap_launch.launch_materialize", recording_launch)

    result = CliRunner().invoke(materialize, ["dlt_orders"])

    assert result.exit_code == 0, result.output
    assert calls[0] == ("wait", "http://dagster/graphql")
    assert [kind for kind, _ in calls] == ["wait", "launch"]


@patch("phlo_dagster.cli_materialize.find_dagster_container", return_value="lakehouse-dagster-1")
@patch("phlo_dagster.cli_materialize.get_project_name", return_value="mock-project")
def test_materialize_accepts_select_without_asset_argument(mock_project, mock_container) -> None:
    """Dry runs resolve the active Compose Dagster container."""
    runner = CliRunner()
    result = runner.invoke(materialize, ["--select", "tag:bronze", "--dry-run"])

    assert result.exit_code == 0
    assert "PHLO_CONTRACT_REFRESH_SELECTION=tag:bronze" in result.output
    assert "--select tag:bronze" in result.output
    assert "lakehouse-dagster-1" in result.output


@patch("phlo_dagster.cli_materialize.find_dagster_container", return_value="mock-container")
@patch("phlo_dagster.cli_materialize.get_project_name", return_value="mock-project")
def test_materialize_failure_hides_raw_process_output(
    mock_project, mock_container, monkeypatch
) -> None:
    """Container stdout should go to structured debug logs, not normal CLI output."""

    class FakeStdout:
        closed = True

        def __iter__(self):
            return iter(['{"event":"internal"}\n', "User-facing failure\n"])

    class FakeProcess:
        stdin = stderr = None
        stdout = FakeStdout()
        returncode = 2

        def wait(self) -> int:
            return 2

    def fake_popen(cmd, stdin, stdout, stderr, text, start_new_session):
        assert stdin is PIPE, "closing it is how Ctrl-C reaches the run"
        assert stdout is PIPE
        assert stderr is STDOUT
        assert text is True
        return FakeProcess()

    monkeypatch.setattr("phlo_dagster.cli_materialize.subprocess.Popen", fake_popen)
    # The rootless probe also spawns a process; keep it out of the fake Popen
    # so the result does not depend on which test populated its cache first.
    monkeypatch.setattr(
        "phlo_dagster.materialization_command.container_host_identity",
        lambda _backend: (1000, 1000),
    )
    monkeypatch.setattr(
        "phlo_dagster.cli_materialize.wait_for_dagster_runtime",
        lambda *args, **kwargs: None,
    )

    result = CliRunner().invoke(materialize, ["dlt_orders"])

    assert result.exit_code != 0
    assert '{"event":"internal"}' not in result.output
    assert "Error: materialization failed" in result.output
    assert "Exit code: 2" in result.output
    assert "User-facing failure" in result.output
    assert "Run: phlo materialize dlt_orders --dry-run" in result.output


@patch(
    "phlo_dagster.cli_materialize.find_dagster_container",
    side_effect=RuntimeError("Could not find running dagster container"),
)
@patch("phlo_dagster.cli_materialize.get_project_name", return_value="mock-project")
def test_materialize_missing_dagster_container_is_actionable(mock_project, mock_container) -> None:
    runner = CliRunner()

    result = runner.invoke(materialize, ["dlt_orders"])

    assert result.exit_code != 0
    assert "Traceback" not in result.output
    assert "Error: dagster is not available" in result.output
    assert "Make sure the dagster service is running." in result.output
    assert "Run: phlo services start" in result.output


@patch("phlo_dagster.cli_materialize.find_dagster_container", return_value="mock-container")
@patch("phlo_dagster.cli_materialize.get_project_name", return_value="mock-project")
def test_materialize_dry_run_uses_configured_container_backend(
    mock_project,
    mock_container,
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        "phlo_dagster.cli_materialize.select_project_container_backend",
        lambda: FakePodmanBackend(),
    )

    result = CliRunner().invoke(materialize, ["dlt_orders", "--dry-run"])

    assert result.exit_code == 0, result.output
    assert "podman exec" in result.output
    assert "docker exec" not in result.output


@patch("phlo_dagster.cli_materialize.find_dagster_container", return_value="mock-container")
@patch("phlo_dagster.cli_materialize.get_project_name", return_value="mock-project")
def test_materialize_defaults_partition_to_the_latest_complete_day(
    mock_project, mock_container
) -> None:
    """Omitted --partition picks a partition that exists, so partitioned assets never run bare.

    Today's daily partition only exists once the day ends; defaulting to it
    made every bare ``phlo materialize`` of a daily asset fail.
    """
    from phlo_dagster.partitions import daily_partition

    runner = CliRunner()
    result = runner.invoke(materialize, ["dlt_orders", "--dry-run"])

    assert result.exit_code == 0
    latest = daily_partition.get_last_partition_key()
    assert latest in daily_partition.get_partition_keys()
    # A default the CLI picked applies only to partitioned assets, so
    # unpartitioned assets (Kafka consumers, for one) still run.
    assert f"--default-partition {latest}" in result.output
    assert "--partition " not in result.output


@patch("phlo_dagster.cli_materialize.find_dagster_container", return_value="mock-container")
@patch("phlo_dagster.cli_materialize.get_project_name", return_value="mock-project")
def test_materialize_passes_an_explicit_partition_as_given(mock_project, mock_container) -> None:
    result = CliRunner().invoke(materialize, ["dlt_orders", "--dry-run", "-p", "2026-01-02"])

    assert result.exit_code == 0
    assert "--partition 2026-01-02" in result.output
    assert "--default-partition" not in result.output


@patch("phlo_dagster.cli_materialize.find_dagster_container", return_value="mock-container")
@patch("phlo_dagster.cli_materialize.get_project_name", return_value="mock-project")
def test_materialize_accepts_the_dotted_key_runs_print(mock_project, mock_container) -> None:
    """Run output shows ``kafka.orders``; Dagster selects that asset as ``kafka/orders``."""
    result = CliRunner().invoke(materialize, ["kafka.orders", "--dry-run"])

    assert result.exit_code == 0
    assert "--select kafka/orders" in result.output


@patch("phlo_dagster.cli_materialize.find_dagster_container", return_value="mock-container")
@patch("phlo_dagster.cli_materialize.get_project_name", return_value="mock-project")
def test_materialize_can_skip_default_partition(mock_project, mock_container) -> None:
    """--no-default-partition restores the bare, unpartitioned launch."""
    runner = CliRunner()
    result = runner.invoke(
        materialize,
        ["dlt_orders", "--dry-run", "--no-default-partition"],
    )

    assert result.exit_code == 0
    assert "--partition" not in result.output
    # The rest of the dry run must still be produced: absence of a partition is
    # only meaningful next to the plan the command would execute.
    assert "PHLO_CONTRACT_REFRESH_SELECTION=dlt_orders" in result.output
    assert "docker exec" in result.output


@pytest.mark.parametrize("host_platform", ["Linux", "Darwin", "Windows"])
@pytest.mark.parametrize("refresh_contracts", [True, False])
def test_materialize_json_dry_run_preserves_selection_partition_and_backend(
    monkeypatch, tmp_path, host_platform, refresh_contracts
) -> None:
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    (tmp_path / "phlo.yaml").write_text(
        'env:\n  PHLO_OBSERVE_PRETTY: "1"\n  PHLO_OBSERVE_PRETTY_VERBOSE: ""\n'
        '  OBSERVE_DRAINS: "console,file"\n  UNRELATED: "not-forwarded"\n'
    )
    monkeypatch.setattr("platform.system", lambda: host_platform)

    def host_identity(backend_name):
        assert host_platform == "Linux", "non-Linux commands must not query host identity"
        assert backend_name == "podman"
        return 1234, 5678

    monkeypatch.setattr(
        "phlo_dagster.materialization_command.container_host_identity", host_identity
    )
    monkeypatch.setattr(
        "phlo_dagster.cli_materialize.find_dagster_container", lambda _: "dagster-7"
    )
    monkeypatch.setattr("phlo_dagster.cli_materialize.get_project_name", lambda: "demo")
    monkeypatch.setattr(
        "phlo_dagster.cli_materialize.load_wap_config",
        lambda: type("Config", (), {"enabled": False})(),
    )
    monkeypatch.setattr(
        "phlo_dagster.cli_materialize.select_project_container_backend", FakePodmanBackend
    )

    result = CliRunner().invoke(
        materialize,
        [
            "--select",
            "tag:silver",
            "--partition",
            "2026-02-03",
            "--dry-run",
            "--json",
        ]
        + ([] if refresh_contracts else ["--no-contract-refresh"]),
    )

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["status"] == "planned"
    assert payload["data"]["selection"] == "tag:silver"
    assert payload["data"]["partition"] == "2026-02-03"
    argv = payload["data"]["argv"]
    assert argv[:2] == ["podman", "exec"]
    assert "dagster-7" in argv
    assert f"PHLO_HOST_PLATFORM={host_platform}" in argv
    assert "PHLO_PROJECT_PATH=/app" in argv
    assert argv[argv.index("-w") + 1] == "/app"
    assert "PHLO_OBSERVE_PRETTY=1" in argv
    assert "OBSERVE_DRAINS=console,file" in argv
    assert not any(arg.startswith(("PHLO_OBSERVE_PRETTY_VERBOSE=", "UNRELATED=")) for arg in argv)
    assert f"PHLO_AUTO_REFRESH_CONTRACTS={int(refresh_contracts)}" in argv
    assert "PHLO_CONTRACT_REFRESH_SELECTION=tag:silver" in argv
    if host_platform == "Linux":
        assert argv[argv.index("--user") + 1] == "1234:5678"
    else:
        assert "--user" not in argv
    assert argv[-4:] == ["--select", "tag:silver", "--partition", "2026-02-03"]


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        (("2026-08-04", None), ["2026-08-04"]),
        (("2026-08-05, 2026-08-04", None), ["2026-08-05", "2026-08-04"]),
        ((None, "2026-08-04..2026-08-06"), ["2026-08-04", "2026-08-05", "2026-08-06"]),
        ((None, "2026-08-04..2026-08-04"), ["2026-08-04"]),
        ((None, None), []),
    ],
)
def test_partitions_come_in_the_order_given(args, expected) -> None:
    from phlo_dagster.cli_materialize import parse_partitions

    assert parse_partitions(*args) == expected


@pytest.mark.parametrize(
    "args",
    [
        ("2026-08-04", "2026-08-04..2026-08-05"),
        ("2026-08-04,,2026-08-05", None),
        ("2026-08-04,2026-08-04", None),
        (None, "2026-08-04"),
        (None, "2026-08-05..2026-08-04"),
        (None, "yesterday..today"),
    ],
)
def test_malformed_partition_lists_are_refused(args) -> None:
    import click

    from phlo_dagster.cli_materialize import parse_partitions

    with pytest.raises(click.UsageError):
        parse_partitions(*args)


@patch("phlo_dagster.cli_materialize.find_dagster_container", return_value="mock-container")
@patch("phlo_dagster.cli_materialize.get_project_name", return_value="mock-project")
def test_several_partitions_run_in_one_command(mock_project, mock_container) -> None:
    result = CliRunner().invoke(
        materialize,
        ["dlt_orders", "--dry-run", "--partition-range", "2026-01-02..2026-01-04", "--keep-going"],
    )

    assert result.exit_code == 0, result.output
    assert "--partitions 2026-01-02,2026-01-03,2026-01-04 --keep-going" in result.output
    assert "--partition " not in result.output
    assert "--default-partition" not in result.output


@patch("phlo_dagster.cli_materialize.find_dagster_container", return_value="mock-container")
@patch("phlo_dagster.cli_materialize.get_project_name", return_value="mock-project")
def test_keep_going_needs_several_partitions(mock_project, mock_container) -> None:
    result = CliRunner().invoke(materialize, ["dlt_orders", "-p", "2026-01-02", "--keep-going"])

    assert result.exit_code != 0
    assert "--keep-going needs several partitions" in result.output


def test_wap_materializes_one_partition_per_call(monkeypatch) -> None:
    monkeypatch.setattr(
        "phlo_dagster.cli_materialize.load_wap_config",
        lambda: type("Config", (), {"enabled": True})(),
    )
    result = CliRunner().invoke(materialize, ["dlt_orders", "-p", "2026-01-02,2026-01-03"])

    assert result.exit_code != 0
    assert "use phlo backfill for several" in result.output


@pytest.mark.parametrize("output_json", [False, True])
@patch("phlo_dagster.cli_materialize.find_dagster_container", return_value="mock-container")
@patch("phlo_dagster.cli_materialize.get_project_name", return_value="mock-project")
def test_each_partition_reports_its_own_outcome(
    mock_project, mock_container, monkeypatch, output_json
) -> None:
    from phlo_dagster.tagged_materialize import PARTITION_RESULT_PREFIX

    lines = [
        PARTITION_RESULT_PREFIX
        + json.dumps({"partition": "2026-01-02", "status": "success", "run_id": "aaaa1111bbbb"}),
        "Dagster chatter\n",
        PARTITION_RESULT_PREFIX
        + json.dumps({"partition": "2026-01-03", "status": "failure", "error": "boom"}),
    ]

    class FakeProcess:
        stdin = stderr = None
        stdout = io.StringIO("".join(line.rstrip() + "\n" for line in lines))
        returncode = 1

        def wait(self) -> int:
            return 1

    monkeypatch.setattr(
        "phlo_dagster.cli_materialize.subprocess.Popen", lambda *_args, **_kwargs: FakeProcess()
    )
    monkeypatch.setattr(
        "phlo_dagster.materialization_command.container_host_identity",
        lambda _backend: (1000, 1000),
    )
    monkeypatch.setattr(
        "phlo_dagster.cli_materialize.wait_for_dagster_runtime", lambda *args, **kwargs: None
    )
    args = ["dlt_orders", "-p", "2026-01-02,2026-01-03,2026-01-04"]
    result = CliRunner().invoke(materialize, [*args, "--json"] if output_json else args)

    assert result.exit_code == 1
    if output_json:
        payload = json.loads(result.output)
        assert payload["status"] == "error"
        assert [item["status"] for item in payload["data"]["partitions"]] == [
            "success",
            "failure",
            "not_run",
        ]
        assert payload["data"]["partitions"][1]["error"] == "boom"
    else:
        assert "2026-01-02  ok  (phlo logs --run aaaa1111)" in result.output
        assert "2026-01-03  failed" in result.output
        assert "2026-01-04  not run" in result.output
        assert PARTITION_RESULT_PREFIX not in result.output


def test_host_wap_materialize_launches_from_inside_the_stack(monkeypatch) -> None:
    """From the host, the catalog and engine routes differ from the stack's, so the
    launch runs in the Dagster container and names the host user as who ran it."""
    from phlo_dagster import cli_materialize

    commands: list[list[str]] = []
    monkeypatch.setattr(cli_materialize, "in_stack_network", lambda: False)
    monkeypatch.setattr("phlo_dagster.materialization_command.launched_by", lambda: "local:ana")
    monkeypatch.setattr(
        cli_materialize,
        "load_wap_config",
        lambda: WapConfig(enabled=True),
    )
    monkeypatch.setattr(
        "phlo.orchestrators.wap.context.select_wap_target", lambda environment: None
    )
    monkeypatch.setattr(cli_materialize, "get_project_name", lambda: "shop")
    monkeypatch.setattr(cli_materialize, "find_dagster_container", lambda project: "shop-dagster-1")
    monkeypatch.setattr(cli_materialize, "wait_for_dagster_runtime", lambda *a, **k: None)
    monkeypatch.setattr(
        cli_materialize,
        "prepare_wap_launch",
        lambda **_kwargs: (_ for _ in ()).throw(AssertionError("must not launch on the host")),
    )

    class Backend:
        name = "docker"

        def container_exec_cmd(self, *, container_name, user, env, workdir, command, interactive):
            # Standard input stays attached: it links Ctrl-C here to the launcher there.
            assert interactive is True
            return ["exec", container_name, json.dumps(env, sort_keys=True), *command]

    monkeypatch.setattr(cli_materialize, "select_project_container_backend", Backend)

    def run(cmd, **_kwargs):
        if "materialize" in cmd:
            commands.append(cmd)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(cli_materialize, "run_linked", run)

    result = CliRunner().invoke(materialize, ["dlt_orders", "--partition", "2026-12-15"])

    assert result.exit_code == 0, result.output
    [cmd] = commands
    assert cmd[1] == "shop-dagster-1"
    assert json.loads(cmd[2])["PHLO_LAUNCHED_BY"] == "local:ana"
    assert json.loads(cmd[2])["PHLO_STOP_WITH_LAUNCHER"] == "1"
    assert cmd[-5:] == ["phlo", "materialize", "dlt_orders", "--partition", "2026-12-15"]


def test_a_traceback_is_reduced_to_the_error_it_ends_with() -> None:
    from phlo_dagster.cli_materialize import _readable_output

    lines = [
        "Traceback (most recent call last):",
        '  File "/usr/local/lib/python3.12/site-packages/dagster/_cli/asset.py", line 90',
        "    execute_materialize_command(",
        "dagster._core.errors.DagsterInvalidSubsetError: no such thing",
    ]
    assert _readable_output(lines) == ["DagsterInvalidSubsetError: no such thing"]
    assert _readable_output(["plain failure"]) == ["plain failure"]


def test_a_partition_the_asset_does_not_have_is_named() -> None:
    from phlo_dagster.cli_materialize import unknown_partition_hint

    lines = [
        "dagster._core.errors.DagsterInvalidSubsetError: All selected assets must have a "
        "PartitionsDefinition containing the passed partition key `2024-01-01` or have no "
        "PartitionsDefinition."
    ]
    assert unknown_partition_hint(lines, "dlt_events") == [
        "'dlt_events' has no partition '2024-01-01'."
    ]
    assert unknown_partition_hint(["other"], "dlt_events") is None


def test_a_manual_wap_run_waits_for_an_open_run_of_the_same_asset(monkeypatch) -> None:
    """A run of a table a schedule is still writing stages on what it publishes."""
    from datetime import UTC, datetime
    from pathlib import Path

    from phlo.orchestrators.wap import serial
    from phlo.wap_evidence import WapEvidence

    captured = _capture_launch(monkeypatch, keys=("dlt_orders",), partitioned=False)
    evidence = WapEvidence(Path(serial.project_launch_queue().project_root))
    evidence.directory.mkdir(parents=True)
    report = evidence.report_path("cron-open")
    report.write_text(
        json.dumps(
            {
                "status": "promotion_pending",
                "created_at": datetime.now(UTC).isoformat(),
                "asset_selection": ["dlt_orders"],
            }
        )
    )

    def settle(seconds):
        assert "sealed" not in captured  # nothing is prepared while it is open
        report.write_text(report.read_text().replace("promotion_pending", "promoted"))

    monkeypatch.setattr(serial, "_sleep", settle)

    result = CliRunner().invoke(materialize, ["dlt_orders"])

    assert result.exit_code == 0, result.output
    assert "Waiting for earlier WAP runs of dlt_orders to settle: cron-open" in result.output
    assert captured["sealed"] == ("dlt_orders",)


def test_a_cancelled_run_says_it_was_cancelled_not_failed() -> None:
    from phlo_dagster.cli_materialize import _materialization_failure
    from phlo_dagster.tagged_materialize import CANCELLED_EXIT_CODE

    error = _materialization_failure(
        [], ["phlo: the run did not stop"], "dlt_orders", CANCELLED_EXIT_CODE, False
    )

    assert "cancelled" in error.format_message()
    assert "failed" not in error.format_message()
    assert getattr(error, "reason_code", None) == "cancelled"


def test_a_cancelled_several_partition_run_reports_cancelled_json(
    capsys: pytest.CaptureFixture[str],
) -> None:
    from phlo_dagster.cli_materialize import _report_partitions
    from phlo_dagster.tagged_materialize import CANCELLED_EXIT_CODE

    outcomes = [
        {"partition": "2026-12-17", "status": "success", "run_id": "a"},
        {"partition": "2026-12-18", "status": "cancelled", "run_id": "b"},
    ]
    with pytest.raises(click.exceptions.Exit):
        _report_partitions(outcomes, [], [], "dlt_orders", CANCELLED_EXIT_CODE, True)

    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "cancelled"
    assert payload["reason_code"] == "cancelled"


def test_materialize_refuses_an_asset_together_with_a_selection() -> None:
    result = CliRunner().invoke(materialize, ["dlt_orders", "--select", "stg", "--dry-run"])

    assert result.exit_code == 2
    assert "Give ASSET_NAME or --select, not both." in result.output


def test_wap_refuses_an_option_its_runs_do_not_carry(monkeypatch) -> None:
    captured = _capture_launch(monkeypatch, keys=("dlt_orders",), partitioned=True)

    result = CliRunner().invoke(materialize, ["dlt_orders", "--no-contract-refresh"])

    assert result.exit_code == 2
    assert "--no-contract-refresh does nothing" in result.output
    assert "launch" not in captured

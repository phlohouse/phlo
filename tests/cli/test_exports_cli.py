"""CLI tests for `phlo exports` (destinations are faked; no stack is used)."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from click.testing import CliRunner

import phlo
from phlo.capabilities import ExportDestinationSpec
from phlo.capabilities.export_destinations import DeliveryReceipt, ExportDeliveryError, ExportTarget
from phlo.capabilities.registry import clear_capabilities, get_capability_registry
from phlo.capabilities.runtime import RuntimeRouting
from phlo.cli.commands.exports import exports_group


class Destination:
    def __init__(self) -> None:
        self.delivered: list[str] = []

    def match(self, url: str) -> int:
        return 10 if url.startswith("mem://") else 0

    def check(self, target) -> None:
        return None

    def probe(self, target) -> str:
        if "down" in target.url:
            raise ExportDeliveryError("connection refused")
        return "all good"

    def deliver(self, target, delivery) -> DeliveryReceipt:
        self.delivered.append(f"{target.name}:{delivery.run_id}")
        return DeliveryReceipt(location=target.url, items=("x",))


@pytest.fixture()
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    families = ("asset", "export_destination")
    previous = {family: get_capability_registry().list(family) for family in families}
    for family in families:
        clear_capabilities(family)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setattr("phlo.application.discovery.discover_capabilities", lambda: None)
    monkeypatch.setattr(
        "phlo.orchestrators.selection.get_active_orchestrator",
        lambda: SimpleNamespace(load_user_pipelines=lambda: None),
    )
    (tmp_path / "phlo.yaml").write_text(
        yaml.safe_dump(
            {
                "name": "t",
                "exports": {
                    "destinations": {
                        "acme": "mem://acme",
                        "down": "mem://down",
                        "secretless": {"to": "mem://x", "key": "${NOT_SET_ANYWHERE}"},
                    }
                },
            }
        )
    )
    destination = Destination()
    get_capability_registry().register(
        "export_destination", ExportDestinationSpec(name="mem", provider=destination)
    )
    yield SimpleNamespace(root=tmp_path, destination=destination)
    for family in families:
        clear_capabilities(family)
        for spec in previous[family]:
            get_capability_registry().register(family, spec)


def test_destinations_lists_each_and_fails_on_a_bad_one(project) -> None:
    result = CliRunner().invoke(exports_group, ["destinations", "--json"])
    assert result.exit_code == 1
    rows = {row["name"]: row for row in json.loads(result.output)["data"]["destinations"]}
    assert rows["acme"]["kind"] == "mem"
    assert rows["acme"]["status"] == "ok"
    assert "NOT_SET_ANYWHERE is not set" in rows["secretless"]["error"]


@pytest.mark.parametrize("to", ["acme", "own"])
def test_destinations_lists_the_projects_own_database_once_a_table_goes_there(
    project, monkeypatch, to: str
) -> None:
    own = SimpleNamespace(export_target=lambda name: ExportTarget(name, "mem://own"))
    monkeypatch.setattr("phlo.export_delivery.serving_targets", lambda: {"own": own})
    exports = {
        "destinations": {"acme": "mem://acme"},
        "tables": {"sales": {"table": "gold.sales", "to": to}},
    }
    (project.root / "phlo.yaml").write_text(yaml.safe_dump({"name": "t", "exports": exports}))

    result = CliRunner().invoke(exports_group, ["destinations", "--json"])

    assert result.exit_code == 0, result.output
    rows = json.loads(result.output)["data"]["destinations"]
    assert [row["name"] for row in rows] == sorted({"acme", to})


def test_test_probes_one_destination(project) -> None:
    ok = CliRunner().invoke(exports_group, ["test", "acme", "--local"])
    assert ok.exit_code == 0, ok.output
    assert "✓ acme can be reached" in ok.output and "all good" in ok.output
    down = CliRunner().invoke(exports_group, ["test", "down", "--local"])
    assert down.exit_code == 1
    assert "connection refused" in down.output


def test_deliver_sends_the_current_set_again(project, monkeypatch) -> None:
    monkeypatch.setenv("PHLO_DEV_MODE", "true")

    @phlo.export(
        name="survey",
        destination=project.root / "exports",
        outputs={"a": "a.csv"},
        deliver_to=["acme"],
    )
    def write(context) -> None:
        (context.staging_dir / "a.csv").write_text("x\n1\n")

    spec = get_capability_registry().list("asset")[0]
    runtime = SimpleNamespace(routing=RuntimeRouting(run_id="run-7"), run_id="run-7")
    list(spec.run.fn(runtime))
    assert project.destination.delivered == ["acme:run-7"]

    result = CliRunner().invoke(exports_group, ["deliver", "survey", "--local", "--json"])
    assert result.exit_code == 0, result.output
    data = json.loads(result.output)["data"]
    assert data["run_id"] == "run-7"
    assert project.destination.delivered == ["acme:run-7", "acme:run-7"]

    missing = CliRunner().invoke(exports_group, ["deliver", "nothing", "--local"])
    assert missing.exit_code == 1
    assert "No @phlo.export named 'nothing'" in missing.output


def test_json_from_the_orchestrator_container_is_the_commands_result(monkeypatch) -> None:
    import subprocess

    from phlo.cli.main import cli

    child_result = '{"data": {"name": "acme"}, "errors": [], "warnings": [], "status": "success"}\n'
    calls: list[list[str]] = []

    def run(command, check, stdout, stderr, text):
        calls.append(command)
        return subprocess.CompletedProcess(command, 0, stdout=child_result)

    monkeypatch.setattr("phlo.cli.commands.exports.subprocess.run", run)
    monkeypatch.setattr("phlo.cli.commands.services.utils.ensure_phlo_dir", lambda: Path())
    monkeypatch.setattr(
        "phlo.cli.infrastructure.compose.compose_base_cmd", lambda **_: ["docker", "compose"]
    )
    monkeypatch.setattr("phlo.cli.infrastructure.utils.get_project_name", lambda: "p")
    # The host identity probes the container engine with subprocess.run, which
    # is faked above; keep the test independent of what earlier tests cached.
    monkeypatch.setattr(
        "phlo.cli.infrastructure.compose.host_identity_exec_args",
        lambda service: ["--user", "1001:1001"] if service == "dagster" else [],
    )
    monkeypatch.setattr(
        "phlo.orchestrators.selection.get_active_orchestrator",
        lambda name=None: SimpleNamespace(exec_service_name=lambda: "dagster"),
    )
    monkeypatch.setattr("phlo.plugins.compose.secret_env.with_secret_env", lambda child: child)

    result = CliRunner().invoke(cli, ["exports", "test", "acme", "--json"])

    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["data"] == {"name": "acme"}
    assert calls[0][-5:] == ["exports", "test", "acme", "--local", "--json"]
    assert calls[0][calls[0].index("--user") + 1] == "1001:1001"

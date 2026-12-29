"""Tests for "phlo doctor": probes, JSON payloads, and remediation hints.

Lazy root command resolution keeps plugin loading out of diagnostics. Fresh
process import regressions live in test_cli_startup.py.
"""

from subprocess import CompletedProcess, TimeoutExpired

import pytest
import yaml
from click.testing import CliRunner

from phlo.cli.commands.doctor import (
    DiagnosticResult,
    DiagnosticStatus,
    check_environment,
    check_live_services,
    check_project,
    doctor_cmd,
    run_diagnostics,
)
from phlo.cli.commands.services.ports import PortMapping
from phlo.cli.main import cli

pytestmark = pytest.mark.usefixtures("installed_once")


def test_diagnostic_result_serializes_to_json_payload() -> None:
    result = DiagnosticResult(
        id="env.docker",
        group="Environment",
        status=DiagnosticStatus.FAIL,
        message="Docker daemon is not reachable",
        fix="Start Docker Desktop, then run phlo doctor again.",
        details={"returncode": 1},
    )

    assert result.to_payload() == {
        "id": "env.docker",
        "group": "Environment",
        "status": "fail",
        "message": "Docker daemon is not reachable",
        "fix": "Start Docker Desktop, then run phlo doctor again.",
        "details": {"returncode": 1},
    }


def test_doctor_json_outputs_summary(monkeypatch) -> None:
    monkeypatch.setattr(
        "phlo.cli.commands.doctor.run_diagnostics",
        lambda verbose=False: [
            DiagnosticResult("env.python", "Environment", DiagnosticStatus.OK, "Python 3.13.5"),
            DiagnosticResult("env.docker", "Environment", DiagnosticStatus.FAIL, "Docker missing"),
        ],
    )

    result = CliRunner().invoke(doctor_cmd, ["--json"])

    assert result.exit_code == 1
    assert '"ok": 1' in result.output
    assert '"fail": 1' in result.output
    assert '"env.docker"' in result.output


def test_doctor_json_suppresses_probe_stdout(monkeypatch) -> None:
    def noisy_diagnostics(verbose=False):
        print("probe log line")
        return [
            DiagnosticResult("env.python", "Environment", DiagnosticStatus.OK, "Python 3.13.5"),
        ]

    monkeypatch.setattr("phlo.cli.commands.doctor.run_diagnostics", noisy_diagnostics)

    result = CliRunner().invoke(doctor_cmd, ["--json"])

    assert result.exit_code == 0
    assert result.output.startswith("{")
    assert "probe log line" not in result.output


def test_doctor_is_registered_on_root_cli(monkeypatch) -> None:
    monkeypatch.setattr(
        "phlo.cli.commands.doctor.run_diagnostics",
        lambda verbose=False: [
            DiagnosticResult(
                "doctor.bootstrap", "Environment", DiagnosticStatus.OK, "Doctor command loaded"
            )
        ],
    )

    result = CliRunner().invoke(cli, ["doctor", "--json"])

    assert result.exit_code == 0
    assert '"doctor.bootstrap"' in result.output


def test_doctor_outside_project_points_to_init(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("phlo.cli.commands.doctor.shutil.which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(
        "phlo.cli.commands.doctor._run_probe",
        lambda command: CompletedProcess(command, 0, "ok", ""),
    )
    monkeypatch.setattr("phlo.cli.commands.doctor.shutil.disk_usage", lambda path: (100, 50, 50))

    result = CliRunner().invoke(cli, ["doctor"])

    assert result.exit_code == 0, result.output
    assert "phlo.yaml not found" in result.output
    assert "Run this command inside a phlo project, or create one with phlo init." in result.output


def test_doctor_missing_generated_services_points_to_services_init(tmp_path, monkeypatch) -> None:
    (tmp_path / "phlo.yaml").write_text("name: demo\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("phlo.cli.commands.doctor.shutil.which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(
        "phlo.cli.commands.doctor._run_probe",
        lambda command: CompletedProcess(command, 0, "ok", ""),
    )
    monkeypatch.setattr("phlo.cli.commands.doctor.shutil.disk_usage", lambda path: (100, 50, 50))

    result = CliRunner().invoke(cli, ["doctor"])

    assert "phlo services init" in result.output
    assert ".phlo/docker-compose.yml is missing" in result.output


def test_doctor_fails_when_generated_compose_is_malformed(tmp_path, monkeypatch) -> None:
    (tmp_path / "phlo.yaml").write_text("name: demo\n")
    (tmp_path / ".phlo").mkdir()
    (tmp_path / ".phlo" / "docker-compose.yml").write_text("services: [unterminated\n")
    (tmp_path / ".phlo" / ".env").write_text("")
    (tmp_path / ".phlo" / ".env.local").write_text("")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("phlo.cli.commands.doctor.shutil.which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(
        "phlo.cli.commands.doctor._run_probe",
        lambda command: CompletedProcess(command, 0, "ok", ""),
    )
    monkeypatch.setattr("phlo.cli.commands.doctor.shutil.disk_usage", lambda path: (100, 50, 50))

    result = CliRunner().invoke(cli, ["doctor", "--json"])

    assert result.exit_code == 1
    assert '"project.compose"' in result.output
    assert ".phlo/docker-compose.yml could not be read or parsed" in result.output
    assert "Traceback" not in result.output


def test_environment_checks_report_missing_docker(monkeypatch) -> None:
    monkeypatch.setattr(
        "phlo.cli.commands.doctor.shutil.which",
        lambda name: None if name == "docker" else f"/usr/bin/{name}",
    )
    monkeypatch.setattr(
        "phlo.cli.commands.doctor._run_probe",
        lambda command: CompletedProcess(command, 0, "Docker Compose version v2.0.0", ""),
    )
    monkeypatch.setattr("phlo.cli.commands.doctor.shutil.disk_usage", lambda path: (100, 50, 50))

    results = [result for result in run_diagnostics() if result.group == "Environment"]

    assert any(
        result.id == "env.docker.cli" and result.status == DiagnosticStatus.FAIL
        for result in results
    )
    assert any(result.id == "env.uv" and result.status == DiagnosticStatus.OK for result in results)


def test_environment_checks_report_compose_failure(monkeypatch) -> None:
    monkeypatch.setattr("phlo.cli.commands.doctor.shutil.which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(
        "phlo.cli.commands.doctor._run_probe",
        lambda command: CompletedProcess(command, 1, "", "compose missing"),
    )
    monkeypatch.setattr("phlo.cli.commands.doctor.shutil.disk_usage", lambda path: (100, 50, 50))

    results = run_diagnostics()

    assert any(
        result.id == "env.docker.compose" and result.status == DiagnosticStatus.FAIL
        for result in results
    )


def test_environment_checks_report_compose_probe_timeout(monkeypatch) -> None:
    monkeypatch.setattr("phlo.cli.commands.doctor.shutil.which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(
        "phlo.cli.commands.doctor._run_probe",
        lambda command: (_ for _ in ()).throw(
            TimeoutExpired(command, timeout=10, output="", stderr="timed out")
        ),
    )
    monkeypatch.setattr("phlo.cli.commands.doctor.shutil.disk_usage", lambda path: (100, 50, 50))

    results = check_environment(verbose=True)

    failure = next(result for result in results if result.id == "env.docker.compose")
    assert failure.status == DiagnosticStatus.FAIL
    assert "probe failed" in failure.message
    assert failure.details["type"] == "TimeoutExpired"


def test_environment_checks_use_podman_backend_from_phlo_yaml(
    tmp_path,
    monkeypatch,
) -> None:
    (tmp_path / "phlo.yaml").write_text(
        yaml.safe_dump({"infrastructure": {"container_backend": "podman"}})
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        "phlo.cli.commands.doctor.shutil.which",
        lambda name: f"/usr/bin/{name}" if name in {"podman", "uv"} else None,
    )
    monkeypatch.setattr(
        "phlo.cli.commands.doctor._run_probe",
        lambda command: CompletedProcess(command, 0, "ok", ""),
    )
    monkeypatch.setattr("phlo.cli.commands.doctor.shutil.disk_usage", lambda path: (100, 50, 50))

    results = [result for result in check_environment() if result.group == "Environment"]

    assert any(
        result.id == "env.container_backend"
        and result.status == DiagnosticStatus.OK
        and result.message == "Container backend: podman"
        for result in results
    )
    assert any(
        result.id == "env.podman.compose" and result.status == DiagnosticStatus.OK
        for result in results
    )
    assert not any(result.id == "env.docker.cli" for result in results)


@pytest.mark.parametrize(
    ("version", "status"),
    [
        ((3, 11, 9), DiagnosticStatus.FAIL),
        ((3, 12, 0), DiagnosticStatus.OK),
        ((3, 14, 2), DiagnosticStatus.OK),
        ((3, 15, 0), DiagnosticStatus.WARN),
    ],
)
def test_environment_checks_python_against_the_supported_range(
    monkeypatch, version, status
) -> None:
    monkeypatch.setattr("phlo.cli.commands.doctor.sys.version_info", version)
    monkeypatch.setattr("phlo.cli.commands.doctor.shutil.which", lambda name: None)
    monkeypatch.setattr("phlo.cli.commands.doctor.shutil.disk_usage", lambda path: (100, 50, 50))

    python = next(result for result in check_environment() if result.id == "env.python")

    assert python.status == status
    if status == DiagnosticStatus.WARN:
        assert "3.12 to 3.14" in python.fix
        assert "uv tool install --python 3.14 phlo" in python.fix


def test_project_checks_report_missing_services_init(tmp_path, monkeypatch) -> None:
    (tmp_path / "phlo.yaml").write_text(yaml.safe_dump({"name": "demo"}))
    monkeypatch.chdir(tmp_path)

    results = run_diagnostics()

    assert any(
        result.id == "project.config" and result.status == DiagnosticStatus.OK for result in results
    )
    assert any(
        result.id == "project.compose" and result.status == DiagnosticStatus.WARN
        for result in results
    )


def test_discovery_check_summarizes_exception(monkeypatch) -> None:
    class BrokenDiscovery:
        def discover(self):
            raise RuntimeError("entry point exploded")

    monkeypatch.setattr("phlo.cli.commands.doctor.ServiceDiscovery", BrokenDiscovery)

    results = run_diagnostics(verbose=False)

    assert any(
        result.id == "discovery.services" and result.status == DiagnosticStatus.FAIL
        for result in results
    )
    failure = next(result for result in results if result.id == "discovery.services")
    # Non-verbose runs summarize failures; raw exception text stays out of
    # default output.
    assert "entry point exploded" not in failure.message


def test_discovery_check_reports_entry_point_failures(monkeypatch) -> None:
    monkeypatch.setattr(
        "phlo.cli.commands.doctor._collect_service_plugin_failures",
        lambda: [
            {
                "plugin_name": "broken",
                "entry_point": "broken:Plugin",
                "plugin_type": "service",
                "error": "exploded",
                "error_type": "RuntimeError",
            }
        ],
    )

    results = run_diagnostics(verbose=False)

    failure = next(result for result in results if result.id == "discovery.entry_points")
    assert failure.status == DiagnosticStatus.FAIL
    assert "1 service plugin entry point" in failure.message
    assert failure.details == {}


def test_port_checks_report_conflicts(monkeypatch) -> None:
    monkeypatch.setattr(
        "phlo.cli.commands.doctor._collect_port_mappings",
        lambda: [
            PortMapping("postgres", 5432, 5432, "default", "Running"),
            PortMapping("trino", 5432, 8080, "env", "Running", env_var="TRINO_PORT"),
        ],
    )

    results = run_diagnostics()

    assert any(
        result.id == "ports.conflicts" and result.status == DiagnosticStatus.FAIL
        for result in results
    )


def test_live_checks_skip_without_compose_file(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)

    results = run_diagnostics()

    assert any(
        result.id == "live.services" and result.status == DiagnosticStatus.SKIP
        for result in results
    )


def _write_advisor_project(root, ports) -> None:
    phlo_dir = root / ".phlo"
    (phlo_dir / "secrets").mkdir(parents=True)
    (phlo_dir / "docker-compose.yml").write_text(
        yaml.safe_dump({"services": {"trino": {"ports": ports}}})
    )
    (root / "phlo.yaml").write_text("name: lake\n")
    secrets = phlo_dir / "secrets" / ".env"
    secrets.write_text("POSTGRES_PASSWORD=generated\n")
    secrets.chmod(0o600)


def _advisor_cli(monkeypatch, tmp_path, ports):
    from phlo.cli.commands import security_advisor as advisor

    for name in ("PHLO_REGULATED", "PHLO_AUTHORIZATION_MODE", "PHLO_AUTHORIZATION_BACKEND"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(advisor, "_provider_checks", lambda ctx: [])
    _write_advisor_project(tmp_path, ports)
    return CliRunner()


def test_doctor_security_exits_zero_even_when_it_warns(monkeypatch, tmp_path) -> None:
    runner = _advisor_cli(monkeypatch, tmp_path, ["8080:8080"])

    result = runner.invoke(doctor_cmd, ["--security"])

    assert result.exit_code == 0
    assert "WARN   network.published_on_all_interfaces" in result.output
    assert not result.output.startswith("phlo doctor\n")


def test_doctor_security_strict_exits_non_zero_only_on_warnings(monkeypatch, tmp_path) -> None:
    runner = _advisor_cli(monkeypatch, tmp_path, ["8080:8080"])
    assert runner.invoke(doctor_cmd, ["--security", "--strict"]).exit_code == 1

    (tmp_path / ".phlo" / "docker-compose.yml").write_text(
        yaml.safe_dump({"services": {"trino": {"ports": ["127.0.0.1:8080:8080"]}}})
    )
    assert runner.invoke(doctor_cmd, ["--security", "--strict"]).exit_code == 0


def test_doctor_security_json_is_the_shared_envelope(monkeypatch, tmp_path) -> None:
    import json

    runner = _advisor_cli(monkeypatch, tmp_path, ["8080:8080"])

    result = runner.invoke(cli, ["doctor", "--security", "--json"])

    document = json.loads(result.output)
    assert result.exit_code == 0
    assert document["schema_version"] == 1
    assert document["status"] == "success"
    assert document["data"]["summary"]["warn"] >= 1
    assert any(
        check["id"] == "network.published_on_all_interfaces" and check["state"] == "warn"
        for check in document["data"]["checks"]
    )


def test_doctor_strict_requires_security(monkeypatch) -> None:
    result = CliRunner().invoke(doctor_cmd, ["--strict"])

    assert result.exit_code == 2
    assert "--strict requires --security" in result.output


def test_doctor_refuses_verbose_with_security() -> None:
    result = CliRunner().invoke(doctor_cmd, ["--security", "--verbose"])

    assert result.exit_code == 2
    assert "--verbose has no effect with --security" in result.output


def test_doctor_reports_an_object_store_that_cannot_be_used(monkeypatch) -> None:
    from phlo.cli.commands.doctor import _object_store_diagnostic
    from phlo.config.object_store import ObjectStoreUnreachable

    class Store:
        def check_access(self) -> str:
            raise ObjectStoreUnreachable("Bucket b does not exist", fix="Create the bucket first.")

    monkeypatch.setattr("phlo.plugins.object_store.selected_object_store", lambda: Store())
    result = _object_store_diagnostic(verbose=False)
    assert result is not None
    assert result.status == DiagnosticStatus.FAIL
    assert result.message == "Bucket b does not exist"
    assert result.fix == "Create the bucket first."


def test_doctor_skips_object_stores_without_an_access_check(monkeypatch) -> None:
    from phlo.cli.commands.doctor import _object_store_diagnostic

    monkeypatch.setattr("phlo.plugins.object_store.selected_object_store", lambda: object())
    assert _object_store_diagnostic(verbose=False) is None


def test_project_python_range_matches_the_supported_versions() -> None:
    from phlo.cli import python_support

    oldest, newest = python_support.OLDEST_SUPPORTED, python_support.NEWEST_SUPPORTED
    assert (
        f">={oldest[0]}.{oldest[1]},<{newest[0]}.{newest[1] + 1}"
    ) == python_support.PROJECT_REQUIRES_PYTHON


def test_doctor_asks_for_no_services_where_assets_run_on_this_machine(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "phlo.yaml").write_text("name: demo\n", encoding="utf-8")
    monkeypatch.setattr("phlo.cli.commands.doctor.shutil.which", lambda name: f"/bin/{name}")
    monkeypatch.setattr("phlo.orchestrators.selection.runs_in_container", lambda: False)

    results = [*check_environment(), *check_project(), *check_live_services()]

    assert not [r for r in results if r.fix and "services init" in r.fix]
    [backend] = [r for r in results if r.id == "env.container_backend"]
    assert backend.status == DiagnosticStatus.OK
    assert backend.message == "This project needs no containers"


def test_a_profile_service_counts_once_it_has_a_container(monkeypatch, tmp_path) -> None:
    from types import SimpleNamespace

    from phlo.infrastructure.container_backend import ServiceStatus

    services = {
        "postgres": {"restart": "unless-stopped"},
        "setup": {"restart": "no"},
        "phlo-api": {"restart": "unless-stopped", "profiles": ["api"]},
        "pgweb": {"restart": "unless-stopped", "profiles": ["api"]},
    }
    (tmp_path / ".phlo").mkdir()
    (tmp_path / ".phlo" / "docker-compose.yml").write_text(yaml.safe_dump({"services": services}))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("phlo.cli.commands.doctor._needs_services", lambda: True)
    statuses = [
        ServiceStatus("postgres", "running", "healthy"),
        ServiceStatus("phlo-api", "exited", None),
    ]
    monkeypatch.setattr(
        "phlo.infrastructure.container_backend.select_project_container_backend",
        lambda: SimpleNamespace(project_service_statuses=lambda *_args, **_kwargs: statuses),
    )

    [result] = check_live_services()
    assert (result.status, result.message) == (
        DiagnosticStatus.FAIL,
        "Not running or unhealthy: phlo-api",
    )
    statuses[1] = ServiceStatus("phlo-api", "running", None)
    [result] = check_live_services()
    assert result.message == "2 long-running services are up"


def test_doctor_reports_unreadable_secrets_once_and_goes_on(monkeypatch) -> None:
    from phlo.config.project_secrets import SecretsUnavailableError

    def fine(name: str):
        return lambda verbose=False: [DiagnosticResult(name, name, DiagnosticStatus.OK, "ok")]

    def unreadable(verbose=False):
        raise SecretsUnavailableError("no OpenBao token on this machine")

    for name, check in {
        "check_environment": fine("environment"),
        "check_project": unreadable,
        "check_discovery": fine("discovery"),
        "check_ports": unreadable,
        "check_live_services": fine("live"),
    }.items():
        monkeypatch.setattr(f"phlo.cli.commands.doctor.{name}", check)

    results = run_diagnostics()

    assert [result.id for result in results] == [
        "environment",
        "project.secrets",
        "discovery",
        "live",
    ]
    assert results[1].status is DiagnosticStatus.FAIL
    assert results[1].fix == "no OpenBao token on this machine"

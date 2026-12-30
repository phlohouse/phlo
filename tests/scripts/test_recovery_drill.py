"""Tests for scripts/recovery_drill.py: pinned stack images, isolated
ports, generated compose output, and drill lifecycle behaviour."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

SCRIPT_PATH = Path(__file__).parents[2] / "scripts" / "recovery_drill.py"
SPEC = importlib.util.spec_from_file_location("recovery_drill", SCRIPT_PATH)
assert SPEC and SPEC.loader
recovery_drill = importlib.util.module_from_spec(SPEC)
sys.modules["recovery_drill"] = recovery_drill
SPEC.loader.exec_module(recovery_drill)


def test_compose_uses_isolated_ports_and_supported_stack_images(tmp_path):
    stack = recovery_drill.Stack("owned-drill", tmp_path / "source")

    services = yaml.safe_load(recovery_drill.compose_yaml(stack))["services"]

    assert services["postgres"]["image"] == recovery_drill.POSTGRES_IMAGE
    assert services["minio"]["image"] == recovery_drill.MINIO_IMAGE
    assert services["nessie"]["image"] == recovery_drill.NESSIE_IMAGE

    expected_binds = {
        "postgres": ["127.0.0.1::5432"],
        "minio": ["127.0.0.1::9000"],
        "nessie": ["127.0.0.1::19120"],
    }
    for service, ports in expected_binds.items():
        assert services[service]["ports"] == ports

    assert services["postgres"]["volumes"] == ["postgres-data:/var/lib/postgresql"]
    assert services["nessie"]["depends_on"]["postgres"]["condition"] == "service_healthy"

    nessie_env = services["nessie"]["environment"]
    assert nessie_env["QUARKUS_DATASOURCE_JDBC_URL"] == (
        "jdbc:postgresql://postgres:5432/phlo?currentSchema=public"
    )
    assert nessie_env["nessie.catalog.warehouses.warehouse.location"] == "s3://lake/warehouse"
    assert nessie_env["nessie.catalog.service.s3.default-options.endpoint"] == "http://minio:9000/"
    assert nessie_env["nessie.catalog.service.s3.default-options.path-style-access"] == "true"
    assert recovery_drill.MC_IMAGE == recovery_drill.MINIO_IMAGE
    assert recovery_drill.MC_IMAGE == "ghcr.io/phlohouse/phlo-minio:0.17.7"
    # Credentials come from the project's generated secrets, never literals.
    assert services["postgres"]["environment"]["POSTGRES_PASSWORD"] == "${POSTGRES_PASSWORD:?}"
    assert services["minio"]["environment"]["MINIO_ROOT_PASSWORD"] == "${MINIO_ROOT_PASSWORD:?}"
    assert services["nessie"]["volumes"] == ["../state:/state"]
    assert ":latest" not in recovery_drill.MC_IMAGE


def test_helper_is_network_local_and_uses_locked_dependency_export(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(recovery_drill, "run", lambda command, **_: calls.append(command))

    recovery_drill.prepare_helper(tmp_path)

    assert recovery_drill.HELPER_IMAGE.startswith("python@sha256:")
    assert "http://nessie:19120/iceberg/main" in recovery_drill.helper_source()
    assert '"s3.endpoint": "http://minio:9000"' in recovery_drill.helper_source()
    export, install = calls
    assert install[:3] == ["uv", "pip", "install"]
    assert "--require-hashes" in install
    assert install[-1] == str(tmp_path / "requirements.txt")
    assert install[install.index("--target") + 1] == str(tmp_path / "libraries")
    assert export == [
        "uv",
        "export",
        "--locked",
        "--package",
        "phlo-iceberg",
        "--no-dev",
        "--prune",
        "phlo",
        "--no-emit-workspace",
        "--no-editable",
        "--format",
        "requirements-txt",
        "--output-file",
        str(tmp_path / "requirements.txt"),
    ]
    assert (tmp_path / "iceberg_helper.py").read_text(
        encoding="utf-8"
    ) == recovery_drill.helper_source()


def test_minio_client_uses_host_owner_and_passes_password_by_environment(tmp_path, monkeypatch):
    calls = []
    envs = []
    monkeypatch.setattr(
        recovery_drill,
        "run",
        lambda command, env=None, **_: calls.append(command) or envs.append(env),
    )
    monkeypatch.setattr(recovery_drill.os, "name", "posix")
    monkeypatch.setattr(recovery_drill.os, "getuid", lambda: 1001, raising=False)
    monkeypatch.setattr(recovery_drill.os, "getgid", lambda: 118, raising=False)
    stack = recovery_drill.Stack("owned-drill", tmp_path / "source")
    secrets = recovery_drill.write_secrets(stack)

    recovery_drill.mc(stack, "true", mounts=[(tmp_path, "/backup")])

    assert calls == [
        [
            "docker",
            "run",
            "--rm",
            "--user",
            "1001:118",
            "-e",
            "HOME=/tmp",
            "-e",
            "MINIO_PASSWORD",
            "--network",
            "owned-drill_default",
            "-v",
            f"{tmp_path.resolve()}:/backup",
            "--entrypoint",
            "/bin/sh",
            recovery_drill.MC_IMAGE,
            "-c",
            'mc alias set lake http://minio:9000 minio "$MINIO_PASSWORD" >/dev/null && true',
        ]
    ]
    assert envs == [{"MINIO_PASSWORD": secrets["MINIO_ROOT_PASSWORD"]}]
    assert secrets["MINIO_ROOT_PASSWORD"] not in " ".join(calls[0])


def test_restored_evidence_requires_exact_resource_and_catalog_change():
    fixture = {"project_id": "project", "table_name": "recovery.rows", "snapshot_id": "42"}

    class Store:
        def get_run(self, *_):
            return {"run_id": "fixture", "status": "success", "evidence_completeness": "complete"}

        def list_resources(self, *_):
            return [
                {
                    "resource_id": "rows",
                    "resource_kind": "iceberg_table",
                    "role": "output",
                    "table_name": "recovery.rows",
                    "catalog": "iceberg",
                    "ref_name": "main",
                    "record_count": 3,
                    "snapshot_after": "42",
                }
            ]

        def list_catalog_changes(self, *_):
            return [
                {
                    "catalog_change_id": "main",
                    "content_key": "recovery.rows",
                    "catalog_ref": "main",
                    "operation": "create_or_replace",
                    "snapshot_after": "42",
                }
            ]

    recovery_drill.verify_evidence(Store(), fixture)

    class MissingCatalog(Store):
        def list_catalog_changes(self, *_):
            return []

    with pytest.raises(recovery_drill.RecoveryDrillError, match="RunCatalogChange"):
        recovery_drill.verify_evidence(MissingCatalog(), fixture)


def test_cleanup_uses_only_project_scoped_compose_down(tmp_path, monkeypatch):
    stack = recovery_drill.Stack("owned-drill", tmp_path / "source")
    stack.compose_file.parent.mkdir(parents=True)
    stack.compose_file.write_text("services: {}\n", encoding="utf-8")
    calls = []
    monkeypatch.setattr(recovery_drill, "run", lambda command, **_: calls.append(command))

    recovery_drill.cleanup(stack)

    assert calls == [
        [
            "docker",
            "compose",
            "-p",
            "owned-drill",
            "-f",
            str(stack.compose_file),
            "--env-file",
            str(stack.phlo_dir / "overrides" / ".env"),
            "--env-file",
            str(stack.secrets_file),
            "down",
            "--volumes",
            "--remove-orphans",
        ]
    ]


def test_remove_owned_only_removes_matching_drill_directory(tmp_path):
    owned = tmp_path / "owned"
    owned.mkdir()
    (owned / recovery_drill.OWNER_MARKER).write_text(
        json.dumps({"token": "mine"}), encoding="utf-8"
    )
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    (foreign / recovery_drill.OWNER_MARKER).write_text(
        json.dumps({"token": "other"}), encoding="utf-8"
    )

    recovery_drill.remove_owned(owned, "mine")
    recovery_drill.remove_owned(foreign, "mine")

    assert not owned.exists()
    assert foreign.exists()


@pytest.mark.parametrize("error", [subprocess.TimeoutExpired(["docker"], 1), OSError("no docker")])
def test_run_normalizes_process_start_failures(monkeypatch, error):
    def fail(*_, **__):
        raise error

    monkeypatch.setattr(recovery_drill.subprocess, "run", fail)

    with pytest.raises(recovery_drill.RecoveryDrillError):
        recovery_drill.run(["docker"], timeout=1)


def test_published_port_requires_loopback(monkeypatch, tmp_path):
    stack = recovery_drill.Stack("owned-drill", tmp_path / "source")
    monkeypatch.setattr(
        recovery_drill,
        "compose",
        lambda *_args, **_kwargs: subprocess.CompletedProcess([], 0, stdout=b"127.0.0.1:45678\n"),
    )
    assert recovery_drill.published_port(stack, "postgres", 5432) == 45678
    monkeypatch.setattr(
        recovery_drill,
        "compose",
        lambda *_args, **_kwargs: subprocess.CompletedProcess([], 0, stdout=b"0.0.0.0:45678\n"),
    )
    with pytest.raises(recovery_drill.RecoveryDrillError, match="loopback"):
        recovery_drill.published_port(stack, "postgres", 5432)


def test_start_waits_for_postgres_before_other_health_checks(monkeypatch, tmp_path):
    stack = recovery_drill.Stack("owned-drill", tmp_path / "source")
    calls = []
    monkeypatch.setattr(
        recovery_drill,
        "compose",
        lambda _stack, *args, **_: (
            calls.append(args) or subprocess.CompletedProcess([], 0, stdout=b"127.0.0.1:45678\n")
        ),
    )
    monkeypatch.setattr(
        recovery_drill, "wait_for", lambda *args, **_: calls.append(("http", args[0]))
    )

    recovery_drill.start(stack, with_nessie=True)

    assert calls[0] == ("up", "-d", "postgres", "minio", "nessie")
    assert calls[1] == ("exec", "-T", "postgres", "pg_isready", "-U", "phlo")
    http_waits = [call for call in calls[2:] if call[0] == "http"]
    assert len(http_waits) == 2
    assert any("/minio/health/ready" in url for _, url in http_waits)
    assert any("/api/v1/config" in url for _, url in http_waits)


def test_cleanup_all_aggregates_both_failures_and_preserves_diagnostics(tmp_path, monkeypatch):
    stacks = tuple(recovery_drill.Stack(name, tmp_path / name) for name in ("source", "target"))
    for stack in stacks:
        stack.compose_file.parent.mkdir(parents=True)
        stack.compose_file.write_text("services: {}\n", encoding="utf-8")
    monkeypatch.setattr(
        recovery_drill,
        "compose",
        lambda stack, *_args, **_kwargs: (_ for _ in ()).throw(
            recovery_drill.RecoveryDrillError(f"cannot clean {stack.project}")
        ),
    )

    error = recovery_drill.cleanup_all(stacks)

    assert error is not None
    assert "source" in str(error) and "target" in str(error)
    assert stacks[0].directory.exists()


def test_setup_failure_still_enters_owned_cleanup(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(
        recovery_drill,
        "prepare_helper",
        lambda _: (_ for _ in ()).throw(recovery_drill.RecoveryDrillError("export failed")),
    )
    monkeypatch.setattr(recovery_drill, "cleanup_all", lambda stacks: calls.append(stacks) or None)

    with pytest.raises(recovery_drill.RecoveryDrillError, match="export failed"):
        recovery_drill.drill(tmp_path)

    assert len(calls) == 1 and [stack.project.split("-")[-2] for stack in calls[0]] == ["recovery"]
    assert not list(tmp_path.glob("recovery-drill-*"))


def test_main_emits_structured_failure_json(monkeypatch, capsys):
    monkeypatch.setattr(
        recovery_drill,
        "drill",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            recovery_drill.RecoveryDrillError("failed safely")
        ),
    )
    monkeypatch.setattr(sys, "argv", ["recovery_drill.py"])

    assert recovery_drill.main() == 1
    assert json.loads(capsys.readouterr().err) == {
        "continuity_drill": True,
        "error": "failed safely",
        "outcome": "failed",
    }

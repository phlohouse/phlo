"""Focused tests for the release artifact golden-path harness.

Loads scripts/release_golden_path.py directly and pins its invariants:
project-scoped compose commands with unique project names, per-OS
virtualenv executable layouts, wheelhouse-based (non-editable) operator
installs, fixture pipelines, and WAP/materialization behavior including
partition preservation and rejection of single-run WAP.
"""

import errno
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import zipfile
from dataclasses import replace
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "release_golden_path", REPO_ROOT / "scripts" / "release_golden_path.py"
)
assert _spec and _spec.loader
release_golden_path = importlib.util.module_from_spec(_spec)
sys.modules["release_golden_path"] = release_golden_path
_spec.loader.exec_module(release_golden_path)


def _offline_python_312_available() -> bool:
    """Report whether uv can resolve the harness's pinned 3.12 interpreter offline."""
    uv = shutil.which("uv")
    if uv is None:
        return False
    found = subprocess.run(
        [uv, "python", "find", "3.12"],
        capture_output=True,
        check=False,
        env={**os.environ, "UV_OFFLINE": "1"},
    )
    return found.returncode == 0


def _config(tmp_path: Path) -> release_golden_path.RunConfig:
    project = tmp_path / "project"
    return release_golden_path.RunConfig(
        repo_root=tmp_path,
        project_dir=project,
        wheelhouse=tmp_path / "wheelhouse",
        operator_env=tmp_path / "operator-env",
        project_name="phlo-qa001-test",
    )


def test_compose_commands_are_project_scoped(tmp_path: Path) -> None:
    config = _config(tmp_path)
    config.compose_file.parent.mkdir(parents=True)
    config.compose_file.write_text("services: {}\n", encoding="utf-8")

    assert release_golden_path.compose_command(config, "up", "--detach") == [
        "docker",
        "compose",
        "-p",
        "phlo-qa001-test",
        "--file",
        str(config.compose_file),
        "up",
        "--detach",
    ]


def test_compose_commands_pass_existing_layers_in_precedence_order(tmp_path: Path) -> None:
    config = _config(tmp_path)
    phlo_dir = config.project_dir / ".phlo"
    phlo_dir.mkdir(parents=True)
    config.compose_file.write_text("services: {}\n", encoding="utf-8")
    (phlo_dir / "overrides").mkdir()
    (phlo_dir / "secrets").mkdir()
    shared_default = phlo_dir / "overrides" / ".env"
    shared_secrets = phlo_dir / "secrets" / ".env"
    host_overlay = phlo_dir / "overrides" / "compose.host.yaml"
    for path in (shared_default, shared_secrets, host_overlay):
        path.write_text("")

    assert release_golden_path.compose_command(config, "up", "--detach") == [
        "docker",
        "compose",
        "-p",
        "phlo-qa001-test",
        "--file",
        str(config.compose_file),
        "--file",
        str(host_overlay),
        "--env-file",
        str(shared_default),
        "--env-file",
        str(shared_secrets),
        "up",
        "--detach",
    ]


def test_env_secrets_path_prefers_the_shared_layout_marker(tmp_path: Path) -> None:
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    (phlo_dir / ".gitignore").write_text("# Phlo shared layout v1\n")

    assert release_golden_path.env_secrets_path(phlo_dir) == phlo_dir / "secrets" / ".env"


def test_env_secrets_path_falls_back_to_the_legacy_layout(tmp_path: Path) -> None:
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()

    assert release_golden_path.env_secrets_path(phlo_dir) == phlo_dir / ".env.local"


def test_project_names_are_unique() -> None:
    first = release_golden_path.project_name()
    second = release_golden_path.project_name()

    assert first.startswith("phlo-qa001-")
    assert second.startswith("phlo-qa001-")
    assert first != second


def test_virtualenv_executables_use_windows_scripts_directory(tmp_path: Path, monkeypatch) -> None:
    config = _config(tmp_path)
    operator_scripts = config.operator_env / "Scripts"
    project_scripts = config.project_env / "Scripts"
    operator_scripts.mkdir(parents=True)
    project_scripts.mkdir(parents=True)
    operator_python = operator_scripts / "python.exe"
    operator_bin = operator_scripts / "phlo.exe"
    project_python = project_scripts / "python.exe"
    for executable in (operator_python, operator_bin, project_python):
        executable.touch()

    monkeypatch.setattr(release_golden_path.os, "name", "nt")

    assert config.operator_python == operator_python
    assert config.operator_bin == operator_bin
    assert config.project_python == project_python


def test_virtualenv_executables_use_unix_bin_directory(tmp_path: Path, monkeypatch) -> None:
    config = _config(tmp_path)
    operator_bin = config.operator_env / "bin" / "phlo"
    project_python = config.project_env / "bin" / "python"
    operator_bin.parent.mkdir(parents=True)
    project_python.parent.mkdir(parents=True)
    operator_bin.touch()
    project_python.touch()

    monkeypatch.setattr(release_golden_path.os, "name", "posix")

    assert config.operator_bin == operator_bin
    assert config.project_python == project_python


def test_operator_install_uses_wheelhouse_and_not_editable_source(
    tmp_path: Path, monkeypatch
) -> None:
    config = _config(tmp_path)
    commands: list[list[str]] = []
    monkeypatch.setattr(release_golden_path, "run", lambda args, **_: commands.append(args))

    release_golden_path.install_operator(config)

    assert any(command[0:3] == ["uv", "pip", "install"] for command in commands)
    local_install = commands[-1]
    assert "--no-index" in local_install
    assert "--no-deps" in local_install
    assert "--reinstall" in local_install
    assert "--find-links" in local_install
    assert str(config.wheelhouse) in local_install
    assert "-e" not in local_install
    assert "." not in local_install
    assert local_install[-5:] == ["phlo", "phlo-api", "phlo-dbt", "phlo-dlt", "phlo-pandera"]
    assert "phlo[core-services]" in commands[-2]
    assert "phlo-api" in commands[-2]
    assert "phlo-dbt" in commands[-2]
    assert commands[-2][commands[-2].index("--constraint") + 1] == str(
        config.wheelhouse / "constraints.txt"
    )


def test_transform_fixture_has_a_raw_events_mart(tmp_path: Path) -> None:
    config = _config(tmp_path)
    config.project_dir.mkdir()

    release_golden_path.write_transform_fixture(config)

    dbt_dir = config.project_dir / "dbt"
    assert "profile: phlo" in (dbt_dir / "dbt_project.yml").read_text(encoding="utf-8")
    assert "name: events" in (dbt_dir / "models" / "sources" / "raw.yml").read_text(
        encoding="utf-8"
    )
    assert "source('raw', 'events')" in (
        dbt_dir / "models" / "marts" / "events_mart.sql"
    ).read_text(encoding="utf-8")
    assert "schema='marts'" in (dbt_dir / "models" / "marts" / "events_mart.sql").read_text(
        encoding="utf-8"
    )


def test_wap_fixture_rejects_one_run_and_preserves_the_happy_path(
    tmp_path: Path, monkeypatch
) -> None:
    config = _config(tmp_path)
    fixture_dir = config.project_dir / "domains" / "csv" / "ingest"
    fixture_dir.mkdir(parents=True)

    release_golden_path.write_wap_fixture(config, "rejected-run")

    fixture = (fixture_dir / "release_wap_check.py").read_text(encoding="utf-8")
    assert '@dg.asset_check(asset="dlt_events")' in fixture
    assert "blocking=True" not in fixture
    assert "run_tags = context.run.tags or {}" in fixture
    assert 'run_tags.get("phlo/run_id") == "rejected-run"' in fixture
    assert "passed=not rejected" in fixture
    assert "intentional_quality_rejection" in fixture

    fake_dagster = ModuleType("dagster")
    fake_dagster.asset_check = lambda **_: lambda check: check
    fake_dagster.AssetCheckResult = lambda **kwargs: kwargs
    monkeypatch.setitem(sys.modules, "dagster", fake_dagster)
    namespace: dict[str, object] = {}
    exec(compile(fixture, str(fixture_dir / "release_wap_check.py"), "exec"), namespace)
    check = namespace["release_golden_path_wap_check"]

    assert callable(check)
    assert check(SimpleNamespace(run=SimpleNamespace(tags={}))) == {
        "passed": True,
        "metadata": {"reason": "happy_path"},
    }
    assert check(SimpleNamespace(run=SimpleNamespace(tags={"phlo/run_id": "rejected-run"}))) == {
        "passed": False,
        "metadata": {"reason": "intentional_quality_rejection"},
    }


def test_report_policy_fixture_relies_on_the_service_token_scope(
    tmp_path: Path,
) -> None:
    config = _config(tmp_path)

    release_golden_path.write_report_policy_fixture(config)

    policy = (config.project_dir / "access" / "policies.yaml").read_text(encoding="utf-8")
    assert "qa001_role: report_reader" in policy
    assert "authentication_source: service_token" in policy
    assert policy.count("action: run.read") == 2
    assert "action: catalog.read" in policy
    assert "action: run.execute" in policy
    assert 'action: "*"' not in policy
    report_policy = policy.split("  - policy_id: release-golden-path-report-read", 1)[1]
    assert "action: run.read" in report_policy
    assert 'id_pattern: "*"' in report_policy
    assert "action: catalog.read" not in report_policy
    assert "action: run.execute" not in report_policy


def test_main_configures_wap_before_launching_the_generated_run(
    tmp_path: Path, monkeypatch
) -> None:
    calls: list[str] = []

    for name in (
        "build_wheelhouse",
        "install_operator",
        "create_project",
        "write_transform_fixture",
        "write_wap_fixture",
        "align_project_name",
        "install_project_dependencies",
        "configure_non_dev_compose",
        "start_stack",
        "materialize_partition",
        "verify_minio_storage",
        "materialize_transform",
        "verify_rows",
        "wait_for_wap_promotion",
        "verify_run_report",
        "verify_promoted_run_evidence_complete",
        "verify_rejected_wap_report",
        "configure_wap",
        "configure_report_token",
    ):
        monkeypatch.setattr(release_golden_path, name, lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        release_golden_path, "enable_api_audit", lambda _config: calls.append("enable_api_audit")
    )
    monkeypatch.setattr(
        release_golden_path,
        "verify_api_access_matrix",
        lambda _config, _run: calls.append("verify_api_access_matrix") or {},
    )

    monkeypatch.setattr(
        release_golden_path,
        "configure_non_dev_compose",
        lambda _config: calls.append("configure_non_dev_compose"),
    )
    monkeypatch.setattr(
        release_golden_path, "configure_wap", lambda _config: calls.append("configure_wap")
    )

    def materialize(_config) -> release_golden_path.WapRun:
        calls.append("materialize_wap")
        return release_golden_path.WapRun("generated", "dagster-run")

    monkeypatch.setattr(release_golden_path, "materialize_wap", materialize)
    monkeypatch.setattr(release_golden_path, "project_name", lambda: "phlo-qa001-test")
    logical_run_ids = iter(("rejected-logical-run", "promoted-logical-run"))
    monkeypatch.setattr(
        release_golden_path.uuid,
        "uuid4",
        lambda: type("Id", (), {"hex": next(logical_run_ids)})(),
    )

    assert (
        release_golden_path.main(
            ["--repo-root", str(tmp_path), "--project-dir", str(tmp_path / "project")]
        )
        == 0
    )
    assert calls == [
        "enable_api_audit",
        "configure_non_dev_compose",
        "configure_wap",
        "materialize_wap",
        "verify_api_access_matrix",
    ]


def test_transform_materialization_preserves_the_partition(tmp_path: Path, monkeypatch) -> None:
    config = _config(tmp_path)
    commands: list[list[str]] = []
    monkeypatch.setattr(release_golden_path, "run", lambda args, **_: commands.append(args))

    release_golden_path.materialize_transform(config)

    assert commands == [
        [
            str(config.operator_bin),
            "run",
            "events_mart",
            "--partition",
            config.partition,
        ]
    ]


def test_service_url_uses_the_project_scoped_dynamic_port(tmp_path: Path, monkeypatch) -> None:
    config = _config(tmp_path)
    commands: list[list[str]] = []

    def fake_run(args, **kwargs):
        commands.append(args)
        assert kwargs["capture_output"] is True
        return release_golden_path.subprocess.CompletedProcess(args, 0, "0.0.0.0:49123\n", "")

    monkeypatch.setattr(release_golden_path, "run", fake_run)

    assert release_golden_path.service_url(config, "dagster", 3000, "/graphql") == (
        "http://127.0.0.1:49123/graphql"
    )
    assert commands == [release_golden_path.compose_command(config, "port", "dagster", "3000")]


def test_wap_materialization_runs_as_dagster_user_in_local_container(
    tmp_path: Path, monkeypatch
) -> None:
    config = _config(tmp_path)
    candidate_layer = config.project_dir / ".phlo" / "compose.candidate.json"
    candidate_layer.parent.mkdir(parents=True)
    candidate_layer.write_text("{}\n", encoding="utf-8")
    config = replace(config, bom={})
    commands: list[tuple[list[str], dict]] = []
    monkeypatch.setattr(
        release_golden_path, "discover_dagster_selector", lambda *_: ("location", "repository")
    )

    def fake_run(args, **kwargs):
        commands.append((args, kwargs))
        if args[-3:] == ["config", "--format", "json"]:
            return release_golden_path.subprocess.CompletedProcess(
                args,
                0,
                '{"services":{"dagster":{"environment":{"PHLO_RUNTIME_UID":"1001","PHLO_RUNTIME_GID":"1234"}}}}',
                "",
            )
        return release_golden_path.subprocess.CompletedProcess(
            args,
            0,
            json.dumps(
                {
                    "schema_version": 1,
                    "status": "submitted",
                    "data": {
                        "logical_run_id": "logical",
                        "run_id": "dagster-1",
                        "branch": "pipeline-run-logical",
                    },
                }
            ),
            "",
        )

    monkeypatch.setattr(release_golden_path, "run", fake_run)
    values = iter(["token"])
    monkeypatch.setattr(
        release_golden_path.uuid, "uuid4", lambda: type("Id", (), {"hex": next(values)})()
    )

    wap_run = release_golden_path.materialize_wap(config)

    assert wap_run == release_golden_path.WapRun("logical", "dagster-1")
    assert commands[0][0] == release_golden_path.compose_command(
        config, "config", "--format", "json"
    )
    assert str(candidate_layer) in commands[0][0]
    args, kwargs = commands[1]
    assert args[-5:] == ["run", "dlt_events", "--partition", config.partition, "--json"]
    assert args[args.index("dagster") + 1 : args.index("dagster") + 3] == ["phlo", "run"]
    assert args[args.index("--workdir") + 1] == "/app"
    assert args[args.index("--user") + 1] == "1001:1234"
    assert args.count("--env") == 3
    assert "PHLO_DAGSTER_ACCESS_TOKEN" in args
    assert "PHLO_LOG_FILE_TEMPLATE" in args
    assert "PHLO_OPERATIONS_JOURNAL_DIR" in args
    assert "--wap" not in args
    assert kwargs["env"]["PHLO_DAGSTER_ACCESS_TOKEN"].startswith("phlo-api:")
    assert kwargs["env"]["PHLO_LOG_FILE_TEMPLATE"] == (
        f"/tmp/phlo-{config.project_name}-{{YMD}}.log"
    )
    assert kwargs["env"]["PHLO_OPERATIONS_JOURNAL_DIR"] == "/app/.phlo/operations-journal"


def test_configure_wap_writes_owned_dagster_endpoint_and_selector(
    tmp_path: Path, monkeypatch
) -> None:
    config = _config(tmp_path)
    config.project_dir.mkdir()
    config.project_dir.joinpath("phlo.yaml").write_text("name: test\n", encoding="utf-8")
    monkeypatch.setattr(release_golden_path, "service_token", lambda *_: "token")
    monkeypatch.setattr(
        release_golden_path, "discover_dagster_selector", lambda *_: ("location", "repository")
    )
    release_golden_path.configure_wap(config)

    assert config.project_dir.joinpath("phlo.yaml").read_text(encoding="utf-8") == (
        "name: test\n\n"
        "default_environment: golden_path\n"
        "environments:\n"
        "  golden_path:\n"
        "    dagster_location: location\n"
        "    nessie_ref: main\n"
        "wap:\n"
        "  enabled: true\n"
        "  job_name: __ASSET_JOB\n"
        "  repository_location_name: location\n"
        "  repository_name: repository\n"
        "  dagster_url: http://127.0.0.1:3000/graphql\n"
    )


def test_wap_wait_requires_success_then_promotion_tag(tmp_path: Path, monkeypatch) -> None:
    config = _config(tmp_path)
    monkeypatch.setattr(
        release_golden_path, "service_url", lambda *_: "http://127.0.0.1:3000/graphql"
    )
    payloads = iter(
        [
            {"data": {"pipelineRunOrError": {"status": "STARTED", "tags": []}}},
            {"data": {"pipelineRunOrError": {"status": "SUCCESS", "tags": []}}},
            {
                "data": {
                    "pipelineRunOrError": {
                        "status": "SUCCESS",
                        "tags": [{"key": "phlo/wap_promoted", "value": "true"}],
                    }
                }
            },
        ]
    )
    monkeypatch.setattr(release_golden_path, "graphql", lambda *_: next(payloads))
    monkeypatch.setattr(release_golden_path, "_sleep", lambda _: None)

    release_golden_path.wait_for_wap_promotion(
        config, release_golden_path.WapRun("logical", "dagster-1")
    )

    monkeypatch.setattr(
        release_golden_path,
        "graphql",
        lambda *_: {"data": {"pipelineRunOrError": {"status": "SUCCESS", "tags": []}}},
    )
    monkeypatch.setattr(release_golden_path, "WAP_PROMOTION_TIMEOUT_SECONDS", 0)
    with pytest.raises(TimeoutError, match="was not promoted"):
        release_golden_path.wait_for_wap_promotion(
            config, release_golden_path.WapRun("logical", "dagster-1")
        )

    monkeypatch.setattr(
        release_golden_path,
        "graphql",
        lambda *_: {"data": {"pipelineRunOrError": {"status": "FAILURE", "tags": []}}},
    )
    with pytest.raises(RuntimeError, match="finished with FAILURE"):
        release_golden_path.wait_for_wap_promotion(
            config, release_golden_path.WapRun("logical", "dagster-1")
        )


def test_report_token_is_scoped_to_the_actual_run_and_rotated(tmp_path: Path, monkeypatch) -> None:
    config = _config(tmp_path)
    config.compose_file.parent.mkdir(parents=True)
    config.compose_file.write_text("services: {}\n", encoding="utf-8")
    env_path = config.project_dir / ".phlo" / ".env.local"
    env_path.write_text("PHLO_PROJECT=test\nPHLO_AUTH_SERVICE_TOKENS={}\n", encoding="utf-8")
    monkeypatch.setattr(release_golden_path, "run", lambda *args, **kwargs: None)

    for run_id, token in (
        ("rejected", config.rejection_report_token),
        ("allowed", config.report_token),
    ):
        release_golden_path.configure_report_token(
            config, release_golden_path.WapRun(run_id, "dagster-id"), token
        )
        environment = release_golden_path.parse_env_values(env_path)
        assert environment["PHLO_PROJECT"] == "test"
        tokens = json.loads(environment["PHLO_AUTH_SERVICE_TOKENS"])
        assert list(tokens) == [token]
        assert tokens[token]["attributes"] == {
            "qa001_role": "report_reader",
            "phlo.run_report_resource_id": f"project_id=phlo-qa001-test|run_id={run_id}|attempt=1",
        }
        assert env_path.read_text().count("PHLO_AUTH_SERVICE_TOKENS=") == 1


def test_run_report_requires_the_wap_logical_run_id(tmp_path: Path, monkeypatch) -> None:
    config = _config(tmp_path)
    monkeypatch.setattr(
        release_golden_path,
        "service_url",
        lambda _config, _service, _port, path: f"http://127.0.0.1:4000{path}",
    )

    class Response(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

    requests = []

    def urlopen(request, **_kwargs):
        requests.append(request)
        if request.full_url.endswith("/runs/logical/attempts/1/report"):
            return Response(json.dumps({"run_id": "logical"}).encode())
        raise release_golden_path.urllib.error.HTTPError(
            request.full_url,
            403,
            "Forbidden",
            {},
            Response(
                json.dumps(
                    {"error": {"code": "forbidden", "message": "run_report_scope_mismatch"}}
                ).encode()
            ),
        )

    monkeypatch.setattr(release_golden_path.urllib.request, "urlopen", urlopen)

    release_golden_path.verify_run_report(
        config, release_golden_path.WapRun("logical", "dagster-1")
    )

    assert requests[0].get_header("Authorization") == f"Bearer {config.report_token}"
    assert requests[1].get_header("Authorization") == f"Bearer {config.report_token}"
    assert "/api/v1/projects/" in requests[0].full_url
    assert "/api/v1/projects/" in requests[1].full_url


def test_rejected_wap_report_waits_for_rejection_projection(tmp_path: Path, monkeypatch) -> None:
    config = _config(tmp_path)
    wap_run = release_golden_path.WapRun("rejected", "dagster-rejected")
    reports = iter(
        (
            {
                "run_id": "rejected",
                "quality": [{"blocking": True, "passed": False}],
                "catalog_changes": [],
            },
            {
                "run_id": "rejected",
                "quality": [{"blocking": True, "passed": False}],
                "catalog_changes": [{"merge_outcome": "rejected_quality"}],
            },
        )
    )
    monkeypatch.setattr(release_golden_path, "wap_service_secret", lambda _: "secret")
    monkeypatch.setattr(release_golden_path, "_sleep", lambda _: None)
    monkeypatch.setattr(release_golden_path, "service_url", lambda *_: "http://dagster/graphql")
    monkeypatch.setattr(release_golden_path, "service_token", lambda *_: "service-token")
    monkeypatch.setattr(
        release_golden_path,
        "graphql",
        lambda *_: {"data": {"pipelineRunOrError": {"tags": []}}},
    )
    fetched: list[int] = []

    def fetch(*_args) -> dict:
        fetched.append(len(fetched) + 1)
        return next(reports)

    monkeypatch.setattr(release_golden_path, "fetch_run_report", fetch)

    release_golden_path.verify_rejected_wap_report(config, wap_run)

    assert len(fetched) == 2, "the handler must wait for the rejection projection"


def test_rejected_wap_report_requires_failed_quality_and_rejection_evidence(
    tmp_path: Path, monkeypatch
) -> None:
    config = _config(tmp_path)
    wap_run = release_golden_path.WapRun("rejected", "dagster-rejected")
    monkeypatch.setattr(
        release_golden_path,
        "fetch_run_report",
        lambda *_: {
            "run_id": "rejected",
            "quality": [{"blocking": True, "passed": False}],
            "catalog_changes": [{"merge_outcome": "rejected_quality"}],
        },
    )
    monkeypatch.setattr(release_golden_path, "service_url", lambda *_: "http://dagster/graphql")
    monkeypatch.setattr(release_golden_path, "service_token", lambda *_: "service-token")
    monkeypatch.setattr(release_golden_path, "wap_service_secret", lambda _: "secret")
    monkeypatch.setattr(
        release_golden_path,
        "graphql",
        lambda *_: {"data": {"pipelineRunOrError": {"tags": []}}},
    )

    release_golden_path.verify_rejected_wap_report(config, wap_run)

    monkeypatch.setattr(release_golden_path, "_sleep", lambda _: None)
    monkeypatch.setattr(release_golden_path, "RUN_REPORT_TIMEOUT_SECONDS", 0)

    def report(**overrides) -> dict:
        payload = {
            "run_id": "rejected",
            "quality": [{"blocking": True, "passed": False}],
            "catalog_changes": [{"merge_outcome": "rejected_quality"}],
        }
        payload.update(overrides)
        return payload

    monkeypatch.setattr(release_golden_path, "fetch_run_report", lambda *_: report(quality=[]))
    with pytest.raises(RuntimeError, match="blocking failed quality result"):
        release_golden_path.verify_rejected_wap_report(config, wap_run)

    monkeypatch.setattr(
        release_golden_path, "fetch_run_report", lambda *_: report(catalog_changes=[])
    )
    with pytest.raises(RuntimeError, match="lacks rejection evidence"):
        release_golden_path.verify_rejected_wap_report(config, wap_run)


def test_rejected_wap_report_rejects_any_promotion(tmp_path: Path, monkeypatch) -> None:
    config = _config(tmp_path)
    wap_run = release_golden_path.WapRun("rejected", "dagster-rejected")
    monkeypatch.setattr(
        release_golden_path,
        "fetch_run_report",
        lambda *_: {
            "run_id": "rejected",
            "quality": [{"blocking": True, "passed": False}],
            "catalog_changes": [{"merge_outcome": "rejected_quality"}],
        },
    )
    monkeypatch.setattr(release_golden_path, "service_url", lambda *_: "http://dagster/graphql")
    monkeypatch.setattr(release_golden_path, "service_token", lambda *_: "service-token")
    monkeypatch.setattr(release_golden_path, "wap_service_secret", lambda _: "secret")
    monkeypatch.setattr(
        release_golden_path,
        "graphql",
        lambda *_: {
            "data": {
                "pipelineRunOrError": {"tags": [{"key": "phlo/wap_promoted", "value": "true"}]}
            }
        },
    )

    try:
        release_golden_path.verify_rejected_wap_report(config, wap_run)
    except RuntimeError as exc:
        assert "was promoted" in str(exc)
    else:
        raise AssertionError("a rejected WAP run must not be promoted")


def test_existing_project_or_sibling_is_rejected_without_touching_it(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(
        release_golden_path, "build_wheelhouse", lambda _: (_ for _ in ()).throw(AssertionError)
    )
    for existing_name in ("project", "wheelhouse", "operator-env"):
        case = tmp_path / existing_name
        project = case / "project"
        existing = project if existing_name == "project" else case / existing_name
        existing.mkdir(parents=True)
        marker = existing / "keep.txt"
        marker.write_text("caller-owned\n", encoding="utf-8")

        assert (
            release_golden_path.main(["--repo-root", str(case), "--project-dir", str(project)]) == 2
        )
        assert marker.read_text(encoding="utf-8") == "caller-owned\n"


def test_verify_rows_requires_the_expected_fixture_count(tmp_path: Path, monkeypatch) -> None:
    config = _config(tmp_path)
    result = release_golden_path.subprocess.CompletedProcess([], 0, stdout='"2"\n', stderr="")
    monkeypatch.setattr(release_golden_path, "run", lambda *args, **kwargs: result)

    release_golden_path.verify_rows(config)

    for output, expected in (
        ("\n", "no row count"),
        ("0\n", "does not match expected 2"),
        ("1\n", "does not match expected 2"),
        ("3\n", "does not match expected 2"),
        ("oops\n", "no row count"),
    ):
        invalid = release_golden_path.subprocess.CompletedProcess([], 0, stdout=output, stderr="")
        monkeypatch.setattr(
            release_golden_path, "run", lambda *args, result=invalid, **kwargs: result
        )
        try:
            release_golden_path.verify_rows(config)
        except RuntimeError as exc:
            assert expected in str(exc)
        else:
            raise AssertionError(f"invalid raw.events result should fail: {output!r}")


def test_minio_storage_check_proves_readiness_and_an_owned_write(
    tmp_path: Path, monkeypatch
) -> None:
    config = _config(tmp_path)
    commands: list[list[str]] = []
    monkeypatch.setattr(release_golden_path, "run", lambda args, **_: commands.append(args))
    monkeypatch.setattr(
        release_golden_path.uuid, "uuid4", lambda: type("Id", (), {"hex": "owned-bucket"})()
    )

    release_golden_path.verify_minio_storage(config)

    assert commands[0][:-1] == release_golden_path.compose_command(
        config, "exec", "--no-TTY", "minio", "/bin/sh", "-c"
    )
    check = commands[0][-1]
    assert "minio/health/ready" in check
    assert "mc mb --ignore-existing local/qa001-evidence-owned-bucket" in check
    assert "mc pipe local/qa001-evidence-owned-bucket/ready" in check
    assert "mc stat local/qa001-evidence-owned-bucket/ready" in check


def test_missing_raw_diagnostics_prints_recent_dagster_run_ids_and_statuses(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    config = _config(tmp_path)
    monkeypatch.setattr(release_golden_path, "service_url", lambda *_: "http://dagster/graphql")
    monkeypatch.setattr(release_golden_path, "service_token", lambda *_: "diagnostic-token")
    monkeypatch.setattr(release_golden_path, "wap_service_secret", lambda _: "secret")
    monkeypatch.setattr(
        release_golden_path,
        "graphql",
        lambda *_: {
            "data": {
                "runsOrError": {
                    "__typename": "Runs",
                    "results": [{"runId": "raw-ingest-run", "status": "FAILURE"}],
                }
            }
        },
    )

    release_golden_path.emit_missing_raw_diagnostics(config)

    output = capsys.readouterr().out
    assert '"runId": "raw-ingest-run"' in output
    assert '"status": "FAILURE"' in output


def test_verify_rows_reports_trino_query_output(tmp_path: Path, monkeypatch) -> None:
    config = _config(tmp_path)
    error = release_golden_path.subprocess.CalledProcessError(
        1,
        ["trino"],
        output="Table 'events_mart' does not exist\n",
    )
    monkeypatch.setattr(
        release_golden_path,
        "run",
        lambda *args, **kwargs: (_ for _ in ()).throw(error),
    )

    try:
        release_golden_path.verify_rows(config, table="raw_marts.events_mart")
    except RuntimeError as exc:
        assert (
            str(exc)
            == "Trino query failed for raw_marts.events_mart: Table 'events_mart' does not exist"
        )
    else:
        raise AssertionError("failed Trino query should report its output")


def test_start_stack_diagnoses_owned_compose_failure_in_order(tmp_path: Path, monkeypatch) -> None:
    config = _config(tmp_path)
    commands: list[list[str]] = []
    startup_error = release_golden_path.subprocess.CalledProcessError(1, ["docker", "compose"])

    def fake_run(args, **kwargs):
        commands.append(args)
        if args[-3:] == ["up", "--detach", "--build"]:
            raise startup_error
        return release_golden_path.subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(release_golden_path, "run", fake_run)

    try:
        release_golden_path.start_stack(config)
    except release_golden_path.subprocess.CalledProcessError as exc:
        assert exc is startup_error
    else:
        raise AssertionError("startup failure should be re-raised")

    assert commands == [
        release_golden_path.compose_command(
            config, "--profile", "api", "up", "--detach", "--build"
        ),
        release_golden_path.compose_command(config, "ps"),
        release_golden_path.compose_command(config, "logs", "--no-color", "--timestamps"),
    ]


def test_start_stack_diagnostics_do_not_mask_startup_failure(tmp_path: Path, monkeypatch) -> None:
    config = _config(tmp_path)
    startup_error = release_golden_path.subprocess.CalledProcessError(1, ["docker", "compose"])

    def fail_commands(args, **kwargs):
        if args[-3:] == ["up", "--detach", "--build"]:
            raise startup_error
        raise RuntimeError("diagnostic failed")

    monkeypatch.setattr(release_golden_path, "run", fail_commands)

    try:
        release_golden_path.start_stack(config)
    except release_golden_path.subprocess.CalledProcessError as exc:
        assert exc is startup_error
    else:
        raise AssertionError("startup failure should be re-raised")


def test_runtime_diagnostics_emit_relevant_service_logs_and_do_not_mask_errors(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    config = _config(tmp_path)
    commands: list[list[str]] = []

    def fake_run(args, **kwargs):
        assert kwargs["capture_output"] is True
        commands.append(args)
        if args[-1] == "nessie":
            raise RuntimeError("private-provider-secret")
        return SimpleNamespace(stdout="private-provider-secret", stderr="private-stderr")

    monkeypatch.setattr(release_golden_path, "run", fake_run)

    release_golden_path.emit_runtime_diagnostics(config)

    assert commands == [
        release_golden_path.compose_command(config, "logs", "--no-color", "--timestamps", service)
        for service in release_golden_path.RUNTIME_DIAGNOSTIC_SERVICES
    ]
    output = capsys.readouterr()
    assert "diagnostics failed for nessie: RuntimeError" in output.err
    assert "private-provider-secret" not in output.err + output.out
    directory = next(tmp_path.glob("phlo-runtime-private-*"))
    logs = list(directory.glob("*.log"))
    assert len(logs) == len(release_golden_path.RUNTIME_DIAGNOSTIC_SERVICES) - 1
    assert all(path.read_text() == "private-provider-secretprivate-stderr" for path in logs)
    if release_golden_path.os.name == "posix":
        assert directory.stat().st_mode & 0o777 == 0o700
        assert all(path.stat().st_mode & 0o777 == 0o600 for path in logs)


def test_align_project_name_binds_cli_lookup_to_owned_compose_project(tmp_path: Path) -> None:
    config = _config(tmp_path)
    config.project_dir.mkdir()
    (config.project_dir / "phlo.yaml").write_text("name: csv-batch\ndescription: demo\n")

    release_golden_path.align_project_name(config)

    assert (config.project_dir / "phlo.yaml").read_text().splitlines()[0] == (
        "name: phlo-qa001-test"
    )


def test_cleanup_only_tears_down_owned_compose_project(tmp_path: Path, monkeypatch) -> None:
    config = _config(tmp_path)
    config.compose_file.parent.mkdir(parents=True)
    config.compose_file.write_text("services: {}\n", encoding="utf-8")
    commands: list[list[str]] = []
    monkeypatch.setattr(release_golden_path, "run", lambda args, **_: commands.append(args))

    expected_down = release_golden_path.compose_command(
        config, "--profile", "api", "down", "--volumes", "--remove-orphans"
    )
    errors = release_golden_path.cleanup(config, owned_paths={config.project_dir})

    assert errors == []
    assert commands == [expected_down]
    assert not config.project_dir.exists()


def test_cleanup_removes_owned_paths_when_compose_down_fails(tmp_path: Path, monkeypatch) -> None:
    config = _config(tmp_path)
    config.compose_file.parent.mkdir(parents=True)
    config.compose_file.write_text("services: {}\n", encoding="utf-8")
    wheelhouse = tmp_path / "wheelhouse"
    operator_env = tmp_path / "operator-env"
    wheelhouse.mkdir()
    operator_env.mkdir()
    monkeypatch.setattr(
        release_golden_path,
        "run",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("down failed")),
    )

    errors = release_golden_path.cleanup(
        config,
        owned_paths={config.project_dir, wheelhouse, operator_env},
    )

    assert [str(error) for error in errors] == ["down failed"]
    assert not config.project_dir.exists()
    assert not wheelhouse.exists()
    assert not operator_env.exists()


@pytest.mark.parametrize(("failures", "succeeds"), [(2, True), (3, False)])
def test_image_pull_is_retried_and_says_why_it_failed(
    monkeypatch, capsys, failures: int, succeeds: bool
) -> None:
    monkeypatch.setattr(release_golden_path, "_sleep", lambda _: None)
    left = [failures]

    def pull() -> None:
        if left[0]:
            left[0] -= 1
            raise subprocess.CalledProcessError(1, "pull", stderr="502 Bad Gateway")

    if succeeds:
        release_golden_path.pull_with_retries(pull)
    else:
        with pytest.raises(subprocess.CalledProcessError):
            release_golden_path.pull_with_retries(pull)
    assert capsys.readouterr().out.count("502 Bad Gateway") == failures


def test_cleanup_outlasts_a_recorder_that_still_writes(tmp_path: Path, monkeypatch) -> None:
    config = _config(tmp_path)
    config.project_dir.mkdir()
    left = [OSError(errno.ENOTEMPTY, "Directory not empty")] * 2

    def remove(path: Path) -> None:
        if left:
            raise left.pop()
        path.rmdir()

    monkeypatch.setattr(release_golden_path.shutil, "rmtree", remove)
    monkeypatch.setattr(release_golden_path, "_sleep", lambda _: None)

    assert release_golden_path.cleanup(config, owned_paths={config.project_dir}) == []
    assert not config.project_dir.exists()


def test_cleanup_uses_docker_for_root_owned_generated_files(tmp_path: Path, monkeypatch) -> None:
    config = _config(tmp_path)
    config.project_dir.mkdir()
    calls = 0
    commands: list[list[str]] = []

    def remove(path: Path) -> None:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise PermissionError("root-owned cache")
        path.rmdir()

    monkeypatch.setattr(release_golden_path.shutil, "rmtree", remove)
    monkeypatch.setattr(release_golden_path, "run", lambda args, **_: commands.append(args))

    errors = release_golden_path.cleanup(config, owned_paths={config.project_dir})

    assert errors == []
    assert commands == [
        [
            "docker",
            "run",
            "--rm",
            "--volume",
            f"{config.project_dir}:/cleanup",
            "alpine:3.25.1",
            "sh",
            "-c",
            release_golden_path._EMPTY_CLEANUP,
        ]
    ]


@pytest.mark.skipif(os.name == "nt", reason="the command runs in a Linux container")
@pytest.mark.parametrize(("failures", "status"), [(0, 0), (2, 0), (5, 1)])
def test_container_cleanup_outlasts_a_recorder_that_still_writes(
    tmp_path: Path, failures: int, status: int
) -> None:
    folder = tmp_path / "cleanup"
    (folder / ".phlo").mkdir(parents=True)
    (folder / "file").touch()
    tools = tmp_path / "tools"
    tools.mkdir()
    tries = tmp_path / "tries"
    (tools / "sleep").write_text("#!/bin/sh\n")
    (tools / "rm").write_text(
        f'#!/bin/sh\necho try >>"{tries}"\n'
        f'[ "$(wc -l <"{tries}")" -gt {failures} ] || exit 1\n'
        'exec /bin/rm "$@"\n'
    )
    for tool in tools.iterdir():
        tool.chmod(0o755)

    result = subprocess.run(
        ["sh", "-c", release_golden_path._EMPTY_CLEANUP.replace("/cleanup", str(folder))],
        env={"PATH": f"{tools}:/usr/bin:/bin"},
        check=False,
    )

    assert result.returncode == status
    assert (list(folder.iterdir()) == []) is (status == 0)


def test_runtime_error_returns_nonzero_without_masking_cleanup_failure(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    project = tmp_path / "project"

    def fail_validation(config: release_golden_path.RunConfig) -> None:
        config.project_dir.mkdir()
        config.compose_file.parent.mkdir()
        config.compose_file.write_text("services: {}\n", encoding="utf-8")
        raise RuntimeError("validation failed")

    monkeypatch.setattr(release_golden_path, "build_wheelhouse", fail_validation)
    monkeypatch.setattr(
        release_golden_path,
        "run",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("down failed")),
    )

    result = release_golden_path.main(["--repo-root", str(tmp_path), "--project-dir", str(project)])

    assert result == 1
    assert not project.exists()
    stderr = capsys.readouterr().err
    assert "release golden path failed: validation failed" in stderr
    assert "release golden path cleanup failed: down failed" in stderr


def test_unexpected_exception_still_cleans_owned_paths(tmp_path: Path, monkeypatch) -> None:
    project = tmp_path / "project"

    def fail_unexpectedly(config: release_golden_path.RunConfig) -> None:
        config.project_dir.mkdir()
        raise ValueError("unexpected validation error")

    monkeypatch.setattr(release_golden_path, "build_wheelhouse", fail_unexpectedly)

    result = release_golden_path.main(["--repo-root", str(tmp_path), "--project-dir", str(project)])

    assert result == 1
    assert not project.exists()


def _dockerfile_lines(path: Path) -> list[str]:
    """Return non-comment instruction lines, continuations kept intact."""
    return [
        line.strip()
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


def test_dagster_build_receives_a_local_wheelhouse_arg() -> None:
    yaml = pytest.importorskip("yaml", reason="service definitions are YAML")
    dagster_pkg = REPO_ROOT / "packages/phlo-dagster/src/phlo_dagster"
    service = yaml.safe_load((dagster_pkg / "service.yaml").read_text(encoding="utf-8"))
    daemon = yaml.safe_load((dagster_pkg / "dagster-daemon.yaml").read_text(encoding="utf-8"))
    dockerfile_lines = _dockerfile_lines(dagster_pkg / "Dockerfile")
    entrypoint = (dagster_pkg / "entrypoint.sh").read_text(encoding="utf-8")
    trino_service = yaml.safe_load(
        (REPO_ROOT / "packages/phlo-trino/src/phlo_trino/service.yaml").read_text(encoding="utf-8")
    )
    api_pkg = REPO_ROOT / "packages/phlo-api/src/phlo_api"
    api_service = yaml.safe_load((api_pkg / "service.yaml").read_text(encoding="utf-8"))
    api_dockerfile_lines = _dockerfile_lines(api_pkg / "Dockerfile")

    # Both Dagster services must pass the local wheelhouse into their build.
    for definition in (service, daemon):
        assert "PHLO_WHEELHOUSE" in definition["build"]["args"]

    # The runtime stage must declare the arg, receive the context-stage
    # wheelhouse copy, and install phlo from it without network access.
    assert any(line.startswith("ARG PHLO_WHEELHOUSE") for line in dockerfile_lines)
    assert any(
        line.startswith("FROM ") and line.endswith("AS phlo-build-context")
        for line in dockerfile_lines
    )
    assert any(
        line.startswith("COPY --from=phlo-build-context ")
        and "/opt/phlo-wheelhouse" in line.split()
        for line in dockerfile_lines
    )
    offline_install = [
        index
        for index, line in enumerate(dockerfile_lines)
        if "uv pip install" in line and "--no-index" in line.split()
    ]
    online_dependency_install = next(
        index
        for index, line in enumerate(dockerfile_lines)
        if "uv pip install" in line and "--prerelease explicit --find-links" in line
    )
    assert offline_install and max(offline_install) > online_dependency_install

    # Trino ships its jvm.config; the API build mirrors the same wheelhouse contract.
    assert any(item.get("dest") == "trino/jvm.config" for item in trino_service.get("files", []))
    assert "PHLO_WHEELHOUSE" in api_service["build"]["args"]
    assert api_service["build"]["dockerfile"] == "phlo-api/Dockerfile"
    assert any(item.get("dest") == "phlo-api/Dockerfile" for item in api_service.get("files", []))
    assert any(line.startswith("COPY --from=phlo-build-context ") for line in api_dockerfile_lines)
    assert any(
        "uv pip install" in line and "--no-index" in line.split() for line in api_dockerfile_lines
    )
    for lines in (dockerfile_lines, api_dockerfile_lines):
        assert any("phlo-url-requirements.txt" in line for line in lines)
        assert any(
            "uv pip install" in line and "--requirement /tmp/phlo-url-requirements.txt" in line
            for line in lines
        )
    assert "--requirement /tmp/phlo-url-requirements.txt -e ." in entrypoint


def test_dagster_stable_version_install_keeps_base_requirements_unconditional() -> None:
    dagster_pkg = REPO_ROOT / "packages/phlo-dagster/src/phlo_dagster"
    dockerfile_lines = _dockerfile_lines(dagster_pkg / "Dockerfile")

    assignment = next(
        index for index, line in enumerate(dockerfile_lines) if "base_requirements+=(" in line
    )
    guarded_append = dockerfile_lines[assignment].rstrip("\\").strip()
    # Prerelease extras are appended only when prerelease requirements exist.
    assert 'if [ -n "$PHLO_PRERELEASE_REQUIREMENTS" ]' in guarded_append
    assert 'base_requirements+=("${prerelease_requirements[@]}")' in guarded_append
    assert guarded_append.endswith("fi;")

    install = next(
        index
        for index, line in enumerate(dockerfile_lines)
        if "uv pip install" in line and '"${base_requirements[@]}"' in line
    )
    # The base install itself runs outside any conditional: stable releases
    # must not depend on prerelease requirements being present.
    assert install > assignment
    assert not dockerfile_lines[install].lstrip().startswith("if ")


def test_configure_non_dev_compose_uses_docker_ephemeral_ports(tmp_path: Path, monkeypatch) -> None:
    config = _config(tmp_path)
    config.project_dir.mkdir()
    config.project_dir.joinpath(".phlo").mkdir()
    config.project_dir.joinpath(".phlo/.env.local").write_text("", encoding="utf-8")
    config.wheelhouse.mkdir()
    config.wheelhouse.joinpath("phlo.whl").write_text("wheel", encoding="utf-8")
    config.repo_root.joinpath("pyproject.toml").write_text(
        "[project]\nversion = '1.2.3'\n", encoding="utf-8"
    )
    monkeypatch.setattr(release_golden_path, "run", lambda *args, **kwargs: None)

    config.project_dir.joinpath("phlo.yaml").write_text("name: test\n", encoding="utf-8")
    release_golden_path.configure_non_dev_compose(config)

    env_local = config.project_dir.joinpath(".phlo/.env.local").read_text()
    assert all(f"{name}=0\n" in env_local for name in release_golden_path.PORT_NAMES)
    assert "PHLO_PROJECT=phlo-qa001-test\n" in env_local
    assert "PHLO_LOG_FILE_TEMPLATE=/tmp/phlo-{YMD}.log\n" in env_local
    assert "PHLO_AUTHENTICATION_PROVIDER=service_token\n" in env_local
    assert "PHLO_AUTH_SERVICE_ENABLED=true\n" in env_local
    assert "PHLO_AUTHORIZATION_BACKEND=default\n" in env_local
    assert "PHLO_AUTHORIZATION_MODE=required\n" in env_local
    token_config = next(
        line for line in env_local.splitlines() if line.startswith("PHLO_AUTH_SERVICE_TOKENS=")
    )
    configured_tokens = json.loads(token_config.split("=", 1)[1])
    assert configured_tokens == {}
    # services init generates the audit key; the harness never writes a second one.
    assert "PHLO_AUDIT_HMAC_KEY=" not in env_local


# ---------------------------------------------------------------------------
# Candidate mode: artifact-bound journey and evidence bundle.
# ---------------------------------------------------------------------------


def _candidate_bom() -> dict[str, object]:
    return {
        "schema": "phlo.release-candidate-bom/v1",
        "release_commit": "e" * 40,
        "release_ref": "v0.14.0",
        "artifacts": [
            {
                "kind": "sdist",
                "name": "phlo",
                "version": "0.14.0",
                "digest": "b" * 64,
                "source": "pypi:phlo/0.14.0",
            },
            {
                "kind": "wheel",
                "name": "phlo",
                "version": "0.14.0",
                "digest": "c" * 64,
                "source": "pypi:phlo/0.14.0",
            },
            {
                "kind": "first-party-image",
                "name": "ghcr.io/phlohouse/phlo-api",
                "version": "0.14.0",
                "digest": "sha256:" + "d" * 64,
                "source": "packages/phlo-api/src/phlo_api/service.yaml",
            },
            {
                "kind": "provider-image",
                "name": "postgres",
                "version": "18.4-alpine3.24",
                "digest": "sha256:" + "1" * 64,
                "source": "packages/phlo-postgres/src/phlo_postgres/service.yaml",
            },
        ],
        "canonical_candidate_digest": "a" * 64,
    }


def _compose_services(config: release_golden_path.RunConfig) -> dict[str, object]:
    """Parse a minimal generated compose file into a Compose-config JSON shape."""
    services: dict[str, object] = {}
    current: str | None = None
    for line in config.compose_file.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped == "services:":
            continue
        if stripped.endswith(":") and not stripped.startswith(("image", "-", '"')):
            current = stripped[:-1]
            services.setdefault(current, {})
        elif stripped.startswith("image:") and current:
            services[current] = {"image": stripped[len("image:") :].strip().strip("'\"")}
    candidate_layer = config.project_dir / ".phlo" / "compose.candidate.json"
    if candidate_layer.is_file():
        services.update(json.loads(candidate_layer.read_text())["services"])
    return {"services": services}


def test_candidate_mode_requires_both_flags(capsys) -> None:
    assert release_golden_path.main(["--repo-root", "x", "--candidate-bom", "bom.json"]) == 2
    assert "requires both" in capsys.readouterr().err


def test_main_candidate_writes_failure_evidence_and_exits_nonzero(
    tmp_path: Path, monkeypatch
) -> None:
    bom = _candidate_bom()
    monkeypatch.setattr(release_golden_path.bom_module, "load_bom", lambda path: bom)
    monkeypatch.setattr(
        release_golden_path,
        "verify_candidate_bom",
        lambda config: ({"canonical_candidate_digest": "a" * 64}, []),
    )

    def explode(config: object) -> object:
        raise RuntimeError("boom")

    monkeypatch.setattr(release_golden_path, "install_operator_from_bom", explode)
    bom_path = tmp_path / "bom.json"
    bom_path.write_text(json.dumps(bom), encoding="utf-8")
    evidence_path = tmp_path / "evidence.json"

    exit_code = release_golden_path.main_candidate(
        SimpleNamespace(
            repo_root=tmp_path,
            candidate_bom=bom_path,
            evidence_output=evidence_path,
            keep_project=False,
            partition="2025-01-15",
        )
    )

    assert exit_code == 1
    bundle = json.loads(evidence_path.read_text(encoding="utf-8"))
    assert bundle["conclusion"] == "failed"
    assert bundle["candidate"]["canonical_candidate_digest"] == "a" * 64
    assert bundle["failure"]["demonstration"] == "operator_installation"
    assert bundle["failure"]["error"] == "RuntimeError: boom"
    statuses = {d["id"]: d["status"] for d in bundle["demonstrations"]}
    assert statuses == {
        "candidate_bom_verification": "passed",
        "operator_installation": "failed",
    }
    # The staged BOM directory is owned by staging, never by the run.
    assert (tmp_path / "bom.json").exists()


def test_pin_candidate_images_rewrites_first_party_and_keeps_pinned_providers(
    tmp_path: Path, monkeypatch
) -> None:
    config = _config(tmp_path)
    config.__dict__.update(bom=_candidate_bom())
    config.bom["artifacts"].append(
        {
            "kind": "provider-image",
            "name": "ghcr.io/phlohouse/phlo-minio",
            "version": "0.29.1",
            "digest": "sha256:" + "2" * 64,
            "source": "packages/phlo-minio/src/phlo_minio/service.yaml",
        }
    )
    config.compose_file.parent.mkdir(parents=True, exist_ok=True)
    config.compose_file.write_text(
        "services:\n"
        "  phlo-api:\n"
        "    image: ghcr.io/phlohouse/phlo-api:0.14.0\n"
        "  minio:\n"
        "    image: ghcr.io/phlohouse/phlo-minio:0.29.1\n"
        "  postgres:\n"
        "    image: postgres:18.4-alpine3.24@sha256:" + "1" * 64 + "\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        release_golden_path, "compose_config_json", lambda cfg: _compose_services(cfg)
    )

    result, pinned = release_golden_path.pin_candidate_images(config)

    rewritten = (config.project_dir / ".phlo" / "compose.candidate.json").read_text()
    assert "ghcr.io/phlohouse/phlo-api@sha256:" + "d" * 64 in rewritten
    assert "ghcr.io/phlohouse/phlo-api:0.14.0" not in rewritten
    assert "postgres:18.4-alpine3.24@sha256:" + "1" * 64 in rewritten
    assert result["digest_pinned_images"] == [
        "ghcr.io/phlohouse/phlo-api@sha256:" + "d" * 64,
        "ghcr.io/phlohouse/phlo-minio@sha256:" + "2" * 64,
        "postgres:18.4-alpine3.24@sha256:" + "1" * 64,
    ]
    assert (
        next(entry for entry in pinned if entry["service"] == "minio")["kind"] == "provider-image"
    )
    assert {entry["kind"] for entry in pinned} == {
        release_golden_path.bom_module.KIND_FIRST_PARTY_IMAGE,
        release_golden_path.bom_module.KIND_PROVIDER_IMAGE,
    }


def test_pin_candidate_images_accepts_first_party_reference_pinned_to_bom_digest(
    tmp_path: Path, monkeypatch
) -> None:
    config = _config(tmp_path)
    config.__dict__.update(bom=_candidate_bom())
    config.compose_file.parent.mkdir(parents=True, exist_ok=True)
    pinned_api = "ghcr.io/phlohouse/phlo-api@sha256:" + "d" * 64
    config.compose_file.write_text(
        "services:\n"
        "  phlo-api:\n"
        "    image: ghcr.io/phlohouse/phlo-api:0.14.0\n"
        "  phlo-api-preview-init:\n"
        f"    image: {pinned_api}\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        release_golden_path, "compose_config_json", lambda cfg: _compose_services(cfg)
    )

    _, pinned = release_golden_path.pin_candidate_images(config)

    candidate_layer = json.loads(
        (config.project_dir / ".phlo" / "compose.candidate.json").read_text()
    )
    assert candidate_layer["services"]["phlo-api-preview-init"] == {"image": pinned_api}
    assert {entry["service"] for entry in pinned} == {"phlo-api", "phlo-api-preview-init"}


def test_candidate_pins_duplicate_and_interpolated_services_after_all_layers(
    tmp_path: Path, monkeypatch
) -> None:
    config = _config(tmp_path)
    config.__dict__.update(bom=_candidate_bom())
    config.compose_file.parent.mkdir(parents=True)
    provider = "postgres:18.4-alpine3.24@sha256:" + "1" * 64
    original = (
        "services:\n"
        "  api:\n    image: ghcr.io/phlohouse/phlo-api:0.14.0\n"
        "  api-worker:\n    image: ghcr.io/phlohouse/phlo-api:0.14.0\n"
        f"  postgres:\n    image: ${{POSTGRES_IMAGE:-{provider}}}\n"
        f"  setup:\n    image: ${{POSTGRES_IMAGE:-{provider}}}\n"
    )
    config.compose_file.write_text(original)
    local_layer = config.project_dir / ".phlo" / "compose.local.yaml"
    local_layer.write_text("services:\n  api:\n    image: ghcr.io/phlohouse/phlo-api:0.14.0\n")

    def normalized(cfg):
        result = _compose_services(cfg)
        for service in result["services"].values():
            image = service["image"]
            if image.startswith("${POSTGRES_IMAGE:-"):
                service["image"] = image[len("${POSTGRES_IMAGE:-") : -1]
        return result

    monkeypatch.setattr(release_golden_path, "compose_config_json", normalized)
    _, pinned = release_golden_path.pin_candidate_images(config)
    expected = {
        "api": {"image": "ghcr.io/phlohouse/phlo-api@sha256:" + "d" * 64},
        "api-worker": {"image": "ghcr.io/phlohouse/phlo-api@sha256:" + "d" * 64},
        "postgres": {"image": provider},
        "setup": {"image": provider},
    }
    candidate_layer = config.project_dir / ".phlo" / "compose.candidate.json"
    assert json.loads(candidate_layer.read_text()) == {"services": expected}
    assert config.compose_file.read_text() == original
    assert {entry["service"] for entry in pinned} == set(expected)
    cmd = release_golden_path.compose_command(config, "up", "--no-build")
    assert cmd.index(str(local_layer)) < cmd.index(str(candidate_layer))
    assert cmd[-2:] == ["up", "--no-build"]


@pytest.mark.parametrize(
    ("compose_yaml", "expected_error"),
    [
        (
            "services:\n  trino:\n    image: trinodb/trino:latest\n",
            "not pinned in the candidate BOM",
        ),
        (
            "services:\n  phlo-api:\n    image: ghcr.io/phlohouse/phlo-api:9.9.9\n",
            "does not match the BOM version",
        ),
        (
            "services:\n  init:\n    image: ghcr.io/phlohouse/phlo-api@sha256:" + "e" * 64 + "\n",
            "does not match the BOM digest",
        ),
    ],
    ids=["unpinned-image", "version-mismatch", "digest-mismatch"],
)
def test_pin_candidate_images_rejects_non_candidate_images(
    tmp_path: Path, monkeypatch, compose_yaml: str, expected_error: str
) -> None:
    config = _config(tmp_path)
    config.__dict__.update(bom=_candidate_bom())
    config.compose_file.parent.mkdir(parents=True, exist_ok=True)
    config.compose_file.write_text(compose_yaml, encoding="utf-8")
    monkeypatch.setattr(
        release_golden_path, "compose_config_json", lambda cfg: _compose_services(cfg)
    )

    with pytest.raises(release_golden_path.CandidateError, match=expected_error):
        release_golden_path.pin_candidate_images(config)


def test_hashed_requirements_pin_every_bom_wheel_with_its_digest(tmp_path: Path) -> None:
    config = _config(tmp_path)
    config.__dict__.update(bom=_candidate_bom())
    destination = tmp_path / "requirements.txt"

    path = release_golden_path.write_hashed_requirements(config, destination)

    lines = path.read_text(encoding="utf-8").strip().splitlines()
    assert lines == [
        "phlo==0.14.0 --hash=sha256:" + "c" * 64,
    ]
    assert path == destination


def test_operator_installs_the_core_and_its_dependencies_not_every_published_plugin(
    tmp_path: Path,
) -> None:
    """Every package is published; the golden path still proves a core-only operator."""
    config = _config(tmp_path)
    distributions = tmp_path / "distributions"
    distributions.mkdir()
    requires = {"phlo-api": ["phlo-lineage>=0.1", "phlo-sling; extra == 'sling'"]}
    artifacts = []
    for name in ("phlo", "phlo-api", "phlo-lineage", "phlo-sling", "phlo-kafka"):
        normalized = name.replace("-", "_")
        wheel = distributions / f"{normalized}-1.0.0-py3-none-any.whl"
        lines = [f"Name: {name}", "Version: 1.0.0"]
        lines += [f"Requires-Dist: {requirement}" for requirement in requires.get(name, [])]
        with zipfile.ZipFile(wheel, "w") as archive:
            archive.writestr(f"{normalized}-1.0.0.dist-info/METADATA", "\n".join(lines) + "\n")
        artifacts.append(
            {
                "kind": "wheel",
                "name": name,
                "version": "1.0.0",
                "digest": release_golden_path.bom_module.file_sha256(wheel),
            }
        )
    config.__dict__.update(bom={"artifacts": artifacts}, staging_dir=tmp_path)

    names = [artifact["name"] for artifact in release_golden_path.operator_wheels(config)]

    # The core's unconditional dependency comes along; the extra-only
    # phlo-sling and the optional phlo-kafka are published, not installed.
    assert names == ["phlo", "phlo-api", "phlo-lineage"]


def test_operator_scopes_come_from_the_candidate_support_manifest(tmp_path: Path) -> None:
    """A candidate built from another commit is judged by its own pinned scopes."""
    config = _config(tmp_path)
    artifacts = [
        {"kind": "wheel", "name": name, "version": "1.0.0", "digest": f"sha256:{index}"}
        for index, name in enumerate(("phlo", "phlo-kafka"))
    ]
    pinned = {
        "packages": [
            {"name": "phlo", "scope": "blessed_core"},
            {"name": "phlo-kafka", "scope": "blessed_core"},
        ]
    }
    config.__dict__.update(
        bom={"artifacts": artifacts, "support_manifest": json.dumps(pinned)}, staging_dir=None
    )

    names = [artifact["name"] for artifact in release_golden_path.operator_wheels(config)]

    assert names == ["phlo", "phlo-kafka"]


def test_verify_installed_versions_requires_exact_bom_versions(tmp_path: Path, monkeypatch) -> None:
    config = _config(tmp_path)
    config.__dict__.update(bom=_candidate_bom())
    monkeypatch.setattr(
        release_golden_path,
        "run",
        lambda args, **_: SimpleNamespace(stdout="phlo==0.14.0\nnumpy==1.0.0\n", stderr=""),
    )
    assert release_golden_path.verify_installed_versions(config) == {"phlo": "0.14.0"}

    def mismatched(args, **_):
        return SimpleNamespace(stdout="phlo==0.13.0\n", stderr="")

    monkeypatch.setattr(release_golden_path, "run", mismatched)
    with pytest.raises(release_golden_path.CandidateError, match="do not match the BOM"):
        release_golden_path.verify_installed_versions(config)


@pytest.mark.skipif(
    not _offline_python_312_available(),
    reason="the harness pins Python 3.12 and this test installs offline",
)
def test_candidate_installs_each_package_at_its_bom_version(tmp_path: Path, monkeypatch) -> None:
    config = _config(tmp_path)
    config.__dict__.update(wheelhouse=tmp_path / "distributions")
    config.project_dir.mkdir()
    config.wheelhouse.mkdir()
    versions = {
        "phlo": "0.14.0",
        "phlo-api": "0.15.2",
        "phlo-iceberg": "0.13.7",
        "phlo-dbt": "0.17.0",
        "phlo-dlt": "0.11.0",
        "phlo-pandera": "0.16.1",
        "phlo-dagster": "0.12.3",
    }
    artifacts = [{"kind": "source", "name": "phlohouse/phlo", "version": "0.14.0"}]
    for name, version in [*versions.items(), ("release-test-dependency", "1.2.3")]:
        normalized = name.replace("-", "_")
        info = f"{normalized}-{version}.dist-info"
        wheel = config.wheelhouse / f"{normalized}-{version}-py3-none-any.whl"
        with zipfile.ZipFile(wheel, "w") as archive:
            archive.writestr(
                f"{info}/METADATA",
                f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n"
                + (
                    "Requires-Dist: release-test-dependency==1.2.3\n"
                    if name == "phlo-dagster"
                    else ""
                ),
            )
            archive.writestr(
                f"{info}/WHEEL",
                "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
            )
            archive.writestr(f"{info}/RECORD", "")
        if name in versions:
            artifacts.append(
                {
                    "kind": "wheel",
                    "name": name,
                    "version": version,
                    "digest": release_golden_path.bom_module.file_sha256(wheel),
                }
            )
    config.__dict__.update(bom={"artifacts": artifacts}, staging_dir=tmp_path)
    monkeypatch.setenv("UV_OFFLINE", "1")
    monkeypatch.setenv("UV_CACHE_DIR", str(tmp_path / "uv-cache"))

    result, _ = release_golden_path.install_operator_from_bom(config)
    assert result["installed_versions"] == versions
    release_golden_path.run(
        ["uv", "pip", "check", "--python", str(config.operator_python)], cwd=tmp_path
    )
    release_golden_path.install_project_dependencies_from_bom(config)
    installed = release_golden_path.run(
        ["uv", "pip", "freeze", "--python", str(config.project_python)],
        cwd=config.project_dir,
        capture_output=True,
    ).stdout.splitlines()
    assert set(installed) == {"phlo-dbt==0.17.0", "phlo-dlt==0.11.0", "phlo-pandera==0.16.1"}


def test_negative_security_requires_an_authorization_denial(tmp_path: Path, monkeypatch) -> None:
    config = _config(tmp_path)
    monkeypatch.setattr(release_golden_path, "ops_environment", lambda cfg, **_: {})

    def allowed(args, **_):
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(release_golden_path.subprocess, "run", allowed)
    with pytest.raises(release_golden_path.CandidateError, match="was allowed"):
        release_golden_path.negative_security(config)

    def wrong_reason(args, **_):
        return SimpleNamespace(returncode=1, stdout="", stderr="FileNotFoundError")

    monkeypatch.setattr(release_golden_path.subprocess, "run", wrong_reason)
    with pytest.raises(release_golden_path.CandidateError, match="wrong reason"):
        release_golden_path.negative_security(config)

    def denied(args, **_):
        return SimpleNamespace(
            returncode=1,
            stdout="",
            stderr="Error: Authorization denied for 'operations.maintenance.apply'",
        )

    monkeypatch.setattr(release_golden_path.subprocess, "run", denied)
    result = release_golden_path.negative_security(config)
    assert result["denial"] == "authorization_denied"


def test_quality_gate_fixture_reads_an_owned_directive_file(tmp_path: Path, monkeypatch) -> None:
    config = _config(tmp_path)
    fixture_dir = config.project_dir / "domains" / "csv" / "ingest"
    fixture_dir.mkdir(parents=True, exist_ok=True)
    directive_path = tmp_path / "quality_gate.json"
    monkeypatch.setattr(
        release_golden_path, "QUALITY_DIRECTIVE_CONTAINER_PATH", str(directive_path)
    )

    release_golden_path.write_quality_gate_fixture(config)

    fixture = (fixture_dir / "release_wap_check.py").read_text(encoding="utf-8")
    assert repr(str(directive_path)) in fixture

    fake_dagster = ModuleType("dagster")
    fake_dagster.asset_check = lambda **_: lambda check: check
    fake_dagster.AssetCheckResult = lambda **kwargs: kwargs
    monkeypatch.setitem(sys.modules, "dagster", fake_dagster)
    namespace: dict[str, object] = {}
    exec(compile(fixture, str(fixture_dir / "release_wap_check.py"), "exec"), namespace)
    check = namespace["release_golden_path_wap_check"]

    assert check(SimpleNamespace()) == {"passed": True, "metadata": {"reason": "happy_path"}}
    directive_path.write_text(json.dumps({"reject_next_run": True}), encoding="utf-8")
    assert check(SimpleNamespace()) == {
        "passed": False,
        "metadata": {"reason": "intentional_quality_rejection"},
    }


def test_quality_gate_fixture_escapes_windows_directive_paths(tmp_path, monkeypatch) -> None:
    """A Windows directive path must not become a unicode escape in generated code."""
    config = _config(tmp_path)
    fixture_dir = config.project_dir / "domains" / "csv" / "ingest"
    fixture_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(
        release_golden_path,
        "QUALITY_DIRECTIVE_CONTAINER_PATH",
        r"C:\Users\runneradmin\AppData\Local\Temp\quality_gate.json",
    )

    release_golden_path.write_quality_gate_fixture(config)

    fixture = (fixture_dir / "release_wap_check.py").read_text(encoding="utf-8")
    compile(fixture, "release_wap_check.py", "exec")


def test_operations_policy_grants_the_operator_service_account(tmp_path: Path) -> None:
    config = _config(tmp_path)
    config.compose_file.parent.mkdir(parents=True, exist_ok=True)
    authorization_dir = config.project_dir / "access"
    authorization_dir.mkdir(parents=True)
    (authorization_dir / "policies.yaml").write_text("policies: []\n", encoding="utf-8")

    release_golden_path.write_operations_policy(config)

    policy = (authorization_dir / "policies.yaml").read_text(encoding="utf-8")
    roles = (authorization_dir / "roles.yaml").read_text(encoding="utf-8")
    assert f"{release_golden_path.OPERATOR_SERVICE_ACCOUNT}:\n      - operators" in roles, (
        "the operator service account must be bound to the operators role"
    )

    block = policy.split("- policy_id: release-golden-path-operations", 1)[1]
    assert "    effect: allow" in block
    assert "      roles:\n        - operators" in block
    assert "    action: operations.*" in block
    assert '      type: "*"' in block
    assert '      id_pattern: "*"' in block

    backup = policy.split("- policy_id: release-golden-path-lakehouse-backup", 1)[1]
    assert "    action: lakehouse.*" in backup
    assert "      type: lakehouse" in backup


def test_ops_environment_resolves_dynamic_ports_and_journal_dir(
    tmp_path: Path, monkeypatch
) -> None:
    config = _config(tmp_path)
    config.compose_file.parent.mkdir(parents=True, exist_ok=True)
    env_local = config.project_dir / ".phlo" / ".env.local"
    env_local.parent.mkdir(parents=True, exist_ok=True)
    env_local.write_text(
        "MINIO_ROOT_USER=minio\nMINIO_ROOT_PASSWORD=derived-secret\n", encoding="utf-8"
    )
    monkeypatch.setattr(
        release_golden_path,
        "compose_service_port",
        lambda cfg, service, port: {"nessie": "31999"}.get(service, "31000"),
    )
    monkeypatch.delenv("PHLO_SERVICE_ACCOUNT", raising=False)

    environment = release_golden_path.ops_environment(config)

    assert environment["NESSIE_PORT"] == "31999"
    assert environment["POSTGRES_PORT"] == "31000"
    assert environment["ICEBERG_S3_ENDPOINT"] == "http://127.0.0.1:31000"
    assert environment["PHLO_OPERATIONS_JOURNAL_DIR"] == str(
        config.project_dir / ".phlo" / "operations-journal"
    )
    assert environment["ICEBERG_S3_ACCESS_KEY"] == "minio"
    assert environment["ICEBERG_S3_SECRET_KEY"] == "derived-secret"
    assert "PHLO_SERVICE_ACCOUNT" not in environment

    authorized = release_golden_path.ops_environment(config, authorized=True)
    assert authorized["PHLO_SERVICE_ACCOUNT"] == release_golden_path.OPERATOR_SERVICE_ACCOUNT


def test_production_preflight_reads_report_from_cli_envelope(tmp_path, monkeypatch):
    """Release qualification must inspect readiness data inside the CLI result."""
    report = {
        "passed": True,
        "environment": "production",
        "checks": [{"id": "storage", "state": "pass"}],
    }
    # This standalone harness also runs without phlo installed on Windows.
    envelope = {
        "schema_version": 1,
        "status": "success",
        "exit_code": 0,
        "errors": [],
        "data": report,
    }
    calls: list[list[str]] = []

    def fake_run(argv, **_kwargs):
        calls.append(list(argv))
        return SimpleNamespace(returncode=0, stdout=json.dumps(envelope), stderr="")

    monkeypatch.setattr(release_golden_path.subprocess, "run", fake_run)
    monkeypatch.setattr(release_golden_path, "preflight_environment", lambda config: {})
    report["stage"] = "runtime_attestation"
    assert release_golden_path.production_preflight(_config(tmp_path)) == {
        "environment": "production",
        "stage": "runtime_attestation",
        "checks": [{"id": "storage", "state": "pass"}],
    }
    # Qualification needs live evidence from the running stack, not only the static stage.
    assert calls[-1][-4:] == ["preflight", "--production", "--live", "--json"]
    envelope["status"] = "error"
    with pytest.raises(release_golden_path.CandidateError, match="production preflight failed"):
        release_golden_path.production_preflight(_config(tmp_path))


@pytest.mark.parametrize("host_layer", [True, False])
def test_preflight_environment_allows_only_the_generated_host_layer(
    tmp_path, monkeypatch, host_layer: bool
):
    config = _config(tmp_path)
    overrides = config.project_dir / ".phlo" / "overrides"
    overrides.mkdir(parents=True)
    if host_layer:
        (overrides / "compose.host.yaml").write_text("services: {}\n", encoding="utf-8")
    monkeypatch.setattr(
        release_golden_path, "ops_environment", lambda config, authorized: {"A": "1"}
    )
    environment = release_golden_path.preflight_environment(config)
    assert environment.get("PHLO_ALLOW_PRODUCTION_COMPOSE_LAYERS") == (
        "true" if host_layer else None
    )


@pytest.mark.parametrize(
    ("requested", "expected"), [("auto", "artifact"), ("production", "production")]
)
def test_production_qualification_runs_the_preflight_for_an_alpha_candidate(
    tmp_path, monkeypatch, requested: str, expected: str
):
    monkeypatch.setattr(release_golden_path.bom_module, "load_bom", lambda path: {})
    monkeypatch.setattr(
        release_golden_path.bom_module, "qualification_profile", lambda bom: "artifact"
    )
    journey = release_golden_path._CandidateJourney(
        _config(tmp_path), {}, tmp_path / "bom.json", qualification=requested
    )
    assert journey.qualification() == expected
    ids = [step[0] for step in journey.steps()]
    assert ("production_preflight" in ids) is (expected == "production")
    assert "negative_security" in ids


def test_qualification_flag_defaults_to_the_manifest():
    args = release_golden_path.parse_args([])
    assert args.qualification == "auto"
    assert release_golden_path.parse_args(["--qualification", "production"]).qualification == (
        "production"
    )


def test_observatory_acceptance_is_required_in_both_qualification_profiles():
    for profile in ("artifact", "deployment"):
        required = dict(release_golden_path.release_evidence.required_demonstrations(profile))
        assert "observatory_fresh_install" in required
        assert "observatory_retained_upgrade" in required


def test_observatory_acceptance_requires_previous_bom_before_running(tmp_path, monkeypatch):
    """Synthetic contract check, not installed-consumer acceptance."""
    import release_observatory_acceptance as observatory

    monkeypatch.setattr(observatory.shutil, "which", lambda name: name)
    with pytest.raises(release_golden_path.CandidateError, match="previous candidate BOM"):
        observatory.run_upgrade(_config(tmp_path), previous_bom=None, artifacts=tmp_path)


@pytest.mark.parametrize("repeat", [False, True])
def test_observatory_history_contract_rejects_duplicate_pages(monkeypatch, repeat):
    """Synthetic pages prove validator behavior, never real Nessie pagination."""
    import release_observatory_acceptance as observatory

    pages = iter(
        [
            {"items": [{"hash": str(i)} for i in range(100)], "next_cursor": "second"},
            {
                "items": [{"hash": str(i)} for i in range(0 if repeat else 100, 200)],
                "next_cursor": "third",
            },
            {"items": [{"hash": str(i)} for i in range(200, 251)], "next_cursor": None},
            {
                "status": "compared",
                "ahead": 0,
                "behind": 0,
                "source_hash": "pinned",
                "target_hash": "pinned",
            },
            {"items": [], "truncated": False},
        ]
    )
    monkeypatch.setattr(observatory, "request", lambda url: next(pages))
    binding = {"env": "analytics", "nessie_ref": "release"}
    if repeat:
        with pytest.raises(release_golden_path.CandidateError, match="repeated a commit"):
            observatory.verify_history("http://synthetic.invalid", binding)
    else:
        assert observatory.verify_history("http://synthetic.invalid", binding) == {
            "commits": 251,
            "cursor_advancements": 2,
            "self_compare": "pinned",
        }


def test_shared_compose_network_ignores_internal_networks() -> None:
    document = {
        "networks": {
            "dagster-code": {"name": "proj_dagster-code", "internal": True},
            "default": {"name": "proj_default"},
        }
    }

    assert release_golden_path.shared_compose_network(document) == "proj_default"


@pytest.mark.parametrize(
    "networks",
    [
        {},
        {"dagster-code": {"name": "proj_dagster-code", "internal": True}},
        {"default": {"name": "proj_default"}, "other": {"name": "proj_other"}},
    ],
)
def test_shared_compose_network_requires_exactly_one_shared_network(networks) -> None:
    with pytest.raises(release_golden_path.CandidateError, match="one explicit shared"):
        release_golden_path.shared_compose_network({"networks": networks})


def test_wipe_and_restore_runs_restore_while_the_stack_is_down(tmp_path: Path, monkeypatch) -> None:
    config = _config(tmp_path)
    secrets = config.project_dir / ".phlo" / "secrets"
    secrets.mkdir(parents=True)
    (secrets / ".env").write_text("POSTGRES_PASSWORD=one\n", encoding="utf-8")
    config.compose_file.write_text("services: {}\n", encoding="utf-8")
    commands: list[list[str]] = []

    def fake_run(argv, **_kwargs):
        commands.append(list(argv))
        stdout = "trino\nphlo-api\n" if "ps" in argv else ""
        return subprocess.CompletedProcess(argv, 0, stdout=stdout, stderr="")

    def fake_phlo(_config, *args, environment):
        assert environment["PHLO_SERVICE_ACCOUNT"] == release_golden_path.OPERATOR_SERVICE_ACCOUNT
        assert not secrets.exists(), "restore must run after the secrets were removed"
        secrets.mkdir()
        (secrets / ".env").write_text("POSTGRES_PASSWORD=one\n", encoding="utf-8")
        return {"backup_id": args[1]}

    def no_ports(*_args, **_kwargs):
        raise AssertionError("restore must not look up ports of the stopped stack")

    monkeypatch.setattr(release_golden_path, "run", fake_run)
    monkeypatch.setattr(release_golden_path, "run_phlo_json", fake_phlo)
    monkeypatch.setattr(release_golden_path, "compose_service_port", no_ports)

    result = release_golden_path.wipe_and_restore(config, "20261202T000000Z-abcdef")

    assert result["backup_id"] == "20261202T000000Z-abcdef"
    assert "ps" in commands[0] and "running" in commands[0]
    assert "down" in commands[1] and "--volumes" in commands[1]
    # Only the services that were running are awaited, so a one-shot setup
    # service that exits with status 0 does not fail `up --wait`.
    assert "up" in commands[-1] and "--wait" in commands[-1]
    assert commands[-1][-2:] == ["phlo-api", "trino"]
    assert result["services"] == ["phlo-api", "trino"]


def test_wipe_and_restore_refuses_when_nothing_was_running(tmp_path: Path, monkeypatch) -> None:
    config = _config(tmp_path)
    commands: list[list[str]] = []

    def fake_run(argv, **_kwargs):
        commands.append(list(argv))
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    monkeypatch.setattr(release_golden_path, "run", fake_run)

    with pytest.raises(release_golden_path.CandidateError, match="no services were running"):
        release_golden_path.wipe_and_restore(config, "20261202T000000Z-abcdef")
    assert len(commands) == 1, "nothing may be wiped when the stack state is unknown"


def test_api_audit_is_turned_on_with_one_phlo_yaml_line(tmp_path: Path) -> None:
    config = _config(tmp_path)
    config.project_dir.mkdir()
    config.project_dir.joinpath("phlo.yaml").write_text("name: demo\n", encoding="utf-8")
    release_golden_path.enable_api_audit(config)
    assert config.project_dir.joinpath("phlo.yaml").read_text() == (
        "name: demo\napi:\n  audit: true\n"
    )
    with pytest.raises(RuntimeError, match="already has an api section"):
        release_golden_path.enable_api_audit(config)


@pytest.mark.parametrize(
    ("outputs", "expected", "queries"),
    [(["f"], 0, 1), (["t", "3"], 3, 2)],
    ids=["no-audit-table-yet", "counted"],
)
def test_audited_denials_counts_zero_before_the_first_sealed_record(
    tmp_path: Path, monkeypatch, outputs: list[str], expected: int, queries: int
) -> None:
    config = _config(tmp_path)
    replies = iter(outputs)
    seen: list[str] = []

    def fake_run(command, **_kwargs):
        seen.append(command[-1])
        return subprocess.CompletedProcess(command, 0, stdout=next(replies) + "\n", stderr="")

    monkeypatch.setattr(release_golden_path, "run", fake_run)
    assert release_golden_path.audited_denials(config, "someone") == expected
    assert len(seen) == queries
    assert "to_regclass('compliance_audit_log')" in seen[0]


@pytest.mark.parametrize(
    ("responses", "denials", "error"),
    [
        (
            [
                (401, None),
                (403, {"error": {"code": "forbidden", "message": "access_denied"}}),
                (503, {"detail": {"error": "run_evidence_unavailable"}}),
            ],
            [0, 1],
            None,
        ),
        ([(200, {}), (403, {}), (503, {})], [0, 1], "401"),
        (
            [
                (401, None),
                (403, {"error": {"code": "forbidden", "message": "access_denied"}}),
                (503, {}),
            ],
            [0, 0],
            "audit log",
        ),
        (
            [
                (401, None),
                (403, {"error": {"code": "forbidden", "message": "access_denied"}}),
                (200, {}),
            ],
            [0, 1],
            "503",
        ),
    ],
    ids=["matrix", "anonymous-allowed", "denial-not-audited", "no-503"],
)
def test_api_access_matrix_requires_each_response(
    tmp_path: Path, monkeypatch, responses, denials, error
) -> None:
    config = _config(tmp_path)
    commands: list[list[str]] = []
    answers = iter(responses)
    counts = iter(denials)
    monkeypatch.setattr(release_golden_path, "configure_report_token", lambda *a, **k: None)
    monkeypatch.setattr(release_golden_path, "fetch_run_report", lambda *a, **k: {})
    monkeypatch.setattr(release_golden_path, "service_url", lambda *a: "http://api/report")
    monkeypatch.setattr(release_golden_path, "api_response", lambda *a: next(answers))
    monkeypatch.setattr(release_golden_path, "audited_denials", lambda *a: next(counts))
    monkeypatch.setattr(release_golden_path, "run", lambda args, **_: commands.append(args))
    run = release_golden_path.WapRun("logical", "dagster")
    if error is None:
        result = release_golden_path.verify_api_access_matrix(config, run)
        assert result == {
            "anonymous": 401,
            "insufficient_grant": 403,
            "denial_audited": True,
            "backend_unavailable": 503,
            "backend_unavailable_code": "run_evidence_unavailable",
            "recovered": True,
        }
        assert "stop" in commands[0] and "postgres" in commands[0]
        assert "up" in commands[1] and "postgres" in commands[1]
    else:
        with pytest.raises(release_golden_path.CandidateError, match=error):
            release_golden_path.verify_api_access_matrix(config, run)


def test_promoted_run_evidence_must_reconcile_complete(tmp_path: Path, monkeypatch) -> None:
    config = _config(tmp_path)
    run = release_golden_path.WapRun("promoted-run", "dagster-run")
    answers = iter(("incomplete", "complete"))
    monkeypatch.setattr(release_golden_path, "_sleep", lambda _seconds: None)
    monkeypatch.setattr(
        release_golden_path,
        "fetch_run_report",
        lambda *_a: {"lifecycle": {"run": {"evidence_completeness": next(answers)}}},
    )

    release_golden_path.verify_promoted_run_evidence_complete(config, run)


def test_incomplete_promoted_run_names_the_missing_evidence(tmp_path: Path, monkeypatch) -> None:
    config = _config(tmp_path)
    run = release_golden_path.WapRun("promoted-run", "dagster-run")
    reports = config.project_dir / ".phlo" / "wap-reports"
    reports.mkdir(parents=True)
    (reports / "promoted-run.json").write_text(
        json.dumps({"missing_evidence": ["stage:publish/nessie"], "evidence_profile": {}}),
        encoding="utf-8",
    )
    monkeypatch.setattr(release_golden_path, "RUN_REPORT_TIMEOUT_SECONDS", 0)
    monkeypatch.setattr(
        release_golden_path,
        "fetch_run_report",
        lambda *_a: {"lifecycle": {"run": {"evidence_completeness": "incomplete"}}},
    )

    with pytest.raises(RuntimeError, match="stage:publish/nessie"):
        release_golden_path.verify_promoted_run_evidence_complete(config, run)

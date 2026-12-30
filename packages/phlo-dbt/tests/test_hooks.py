"""Tests phlo-dbt CLI hooks.

Pins the Dagster container lookup contract (legacy names, daemon exclusion)
and that compile_dbt runs against the discovered nested project path, leaving
the container's dbt profile alone.
"""

from __future__ import annotations

import shlex
from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest

from phlo_dbt import hooks

if TYPE_CHECKING:
    from pathlib import Path


def test_find_orchestrator_container_uses_core_service_lookup(monkeypatch) -> None:
    captured: dict[str, object] = {}
    monkeypatch.setattr(
        "phlo.orchestrators.selection.get_active_orchestrator",
        lambda: SimpleNamespace(exec_service_name=lambda: "dagster"),
    )

    def _fake_find_service_container(**kwargs):
        captured.update(kwargs)
        return "demo-dagster-1"

    monkeypatch.setattr("phlo_dbt.hooks.find_service_container", _fake_find_service_container)

    assert hooks._find_orchestrator_container("demo") == "demo-dagster-1"
    assert captured["project_name"] == "demo"
    assert captured["service_name"] == "dagster"
    assert captured["legacy_names"] == ("demo-dagster-webserver-1",)
    assert captured["exclude_substrings"] == ("daemon",)


def test_airflow_projects_compile_in_the_scheduler(monkeypatch) -> None:
    captured: dict[str, object] = {}
    monkeypatch.setattr(
        "phlo.orchestrators.selection.get_active_orchestrator",
        lambda: SimpleNamespace(exec_service_name=lambda: "airflow-scheduler"),
    )
    monkeypatch.setattr(
        "phlo_dbt.hooks.find_service_container",
        lambda **kwargs: captured.update(kwargs) or "demo-airflow-scheduler-1",
    )
    assert hooks._find_orchestrator_container("demo") == "demo-airflow-scheduler-1"
    assert captured["service_name"] == "airflow-scheduler"


def test_no_orchestrator_container_skips_compile(monkeypatch) -> None:
    monkeypatch.setattr(
        "phlo.orchestrators.selection.get_active_orchestrator",
        lambda: SimpleNamespace(exec_service_name=lambda: None),
    )
    assert hooks._find_orchestrator_container("demo") is None


def _compile_commands(tmp_path: Path, monkeypatch, packages: str | None) -> list[list[str]]:
    """Run compile_dbt against a nested project and return the commands it ran."""
    dbt_project = tmp_path / "domains" / "client_exports" / "transform" / "dbt"
    profiles_dir = tmp_path / ".phlo" / "dbt-profiles"
    dbt_project.mkdir(parents=True)
    (dbt_project / "dbt_project.yml").write_text("name: client_exports\n")
    if packages is not None:
        (dbt_project / "packages.yml").write_text(packages)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(hooks, "get_project_name", lambda: "demo")
    monkeypatch.setattr(
        hooks, "_find_orchestrator_container", lambda _project_name: "demo-dagster-1"
    )
    monkeypatch.setattr(
        hooks,
        "get_settings",
        lambda: SimpleNamespace(
            dbt_project_path=dbt_project,
            dbt_project_paths=[dbt_project],
            dbt_profiles_path=profiles_dir,
            dbt_profiles_path_for=lambda _p: profiles_dir,
        ),
    )
    commands: list[list[str]] = []
    monkeypatch.setattr(
        hooks,
        "run_command",
        lambda command, **_kwargs: (
            commands.append(command) or SimpleNamespace(returncode=0, stderr="")
        ),
    )

    assert hooks.compile_dbt() == 0
    # The container's profile is left alone: the host would write its own
    # published port into it.
    assert not (profiles_dir / "profiles.yml").exists()
    return commands


def _parsed_remote_command(command_token: str) -> tuple[str, list[str]]:
    """Split the composed 'cd <dir> && dbt <argv>' payload."""
    change_dir, _, dbt_invocation = command_token.partition("&&")
    argv = shlex.split(dbt_invocation)
    if argv[:3] == ["python", "-m", "phlo_dbt.exec_env"]:
        argv = argv[argv.index("--") + 1 :]
    return change_dir.removeprefix("cd ").strip(), argv


def test_compile_dbt_uses_discovered_nested_project_path(tmp_path: Path, monkeypatch) -> None:
    commands = _compile_commands(
        tmp_path, monkeypatch, "packages:\n  - package: dbt-labs/dbt_utils\n"
    )

    workdir, deps_argv = _parsed_remote_command(commands[0][-1])
    assert workdir == "/app/domains/client_exports/transform/dbt"
    assert deps_argv[:2] == ["dbt", "deps"]
    assert deps_argv[deps_argv.index("--profiles-dir") + 1] == "/app/.phlo/dbt-profiles"

    compile_workdir, compile_argv = _parsed_remote_command(commands[1][-1])
    assert compile_workdir == workdir
    # compile resolves the profile, so it runs with the variables the profile refers to.
    assert shlex.split(commands[1][-1].partition("&&")[2])[:5] == [
        "python",
        "-m",
        "phlo_dbt.exec_env",
        "--project-dir",
        workdir,
    ]
    assert compile_argv[:2] == ["dbt", "compile"]
    assert compile_argv[compile_argv.index("--profiles-dir") + 1] == ("/app/.phlo/dbt-profiles")


@pytest.mark.parametrize("packages", [None, "", "packages: []\n"])
def test_a_project_without_packages_only_compiles(
    tmp_path: Path, monkeypatch, packages: str | None
) -> None:
    commands = _compile_commands(tmp_path, monkeypatch, packages)

    assert [_parsed_remote_command(command[-1])[1][:2] for command in commands] == [
        ["dbt", "compile"]
    ]


def test_compiling_restarts_no_container(tmp_path: Path, monkeypatch) -> None:
    """Dagster's code server holds the definitions; a restart only delays start."""
    commands = _compile_commands(tmp_path, monkeypatch, "packages:\n  - git: https://x\n")

    assert all(command[:2] == ["docker", "exec"] for command in commands)


def test_an_unreadable_packages_file_still_runs_deps(tmp_path: Path) -> None:
    (tmp_path / "packages.yml").write_text("packages: [\n")

    assert hooks.declares_packages(tmp_path)


def test_a_packages_file_that_is_not_utf8_still_runs_deps(tmp_path: Path) -> None:
    (tmp_path / "packages.yml").write_bytes(b"packages:\n  - package: \xff\xfe\n")

    assert hooks.declares_packages(tmp_path)


def test_dependencies_yml_projects_count_as_packages(tmp_path: Path) -> None:
    (tmp_path / "dependencies.yml").write_text("projects:\n  - name: upstream\n")

    assert hooks.declares_packages(tmp_path)

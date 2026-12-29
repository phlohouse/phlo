"""Verify `phlo dev` exports project and pipeline environment variables to
the spawned Dagster subprocess."""

from __future__ import annotations

from subprocess import CompletedProcess

import pytest
from click.testing import CliRunner
from phlo.exceptions import PhloConfigError

from phlo_dagster.cli_dev import dev
from phlo_dagster.framework.discovery import discover_user_pipelines


def test_phlo_dev_loads_project_env_for_dagster_subprocess(monkeypatch, tmp_path) -> None:
    (tmp_path / "pyproject.toml").write_text("[project]\nname = 'demo'\nversion = '0.1.0'\n")
    (tmp_path / "phlo.yaml").write_text(
        "env:\n  CLIENT_EXPORTS_KE_QC_OUTPUT_DIR: data/client_exports/ke_qc\n"
    )
    domains_dir = tmp_path / "domains"
    domains_dir.mkdir()
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("CLIENT_EXPORTS_KE_QC_OUTPUT_DIR", raising=False)

    captured_env: dict[str, str | None] = {}

    def fake_run(cmd: list[str], check: bool, env: dict[str, str]) -> CompletedProcess[str]:
        captured_env.update(
            {
                key: env.get(key)
                for key in (
                    "PHLO_DOMAINS_PATH",
                    "DOMAINS_PATH",
                    "PHLO_PROJECT_PATH",
                    "CLIENT_EXPORTS_KE_QC_OUTPUT_DIR",
                )
            }
        )
        return CompletedProcess(cmd, 0)

    monkeypatch.setattr("phlo_dagster.cli_dev.subprocess.run", fake_run)

    result = CliRunner().invoke(dev, ["--domains-path", "domains"])

    assert result.exit_code == 0
    assert captured_env == {
        "PHLO_DOMAINS_PATH": "domains",
        "DOMAINS_PATH": "domains",
        "PHLO_PROJECT_PATH": str(tmp_path),
        "CLIENT_EXPORTS_KE_QC_OUTPUT_DIR": "data/client_exports/ke_qc",
    }


def test_phlo_dev_does_not_mutate_parent_environment(monkeypatch, tmp_path) -> None:
    (tmp_path / "pyproject.toml").write_text("[project]\nname = 'demo'\nversion = '0.1.0'\n")
    (tmp_path / "domains").mkdir()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PHLO_PROJECT_PATH", "/previous/project")
    monkeypatch.setenv("PHLO_DOMAINS_PATH", "previous_pipelines")

    def fake_run(cmd: list[str], check: bool, env: dict[str, str]) -> CompletedProcess[str]:
        assert env["PHLO_PROJECT_PATH"] == str(tmp_path)
        assert env["PHLO_DOMAINS_PATH"] == "domains"
        return CompletedProcess(cmd, 0)

    monkeypatch.setattr("phlo_dagster.cli_dev.subprocess.run", fake_run)

    result = CliRunner().invoke(dev, [])

    assert result.exit_code == 0
    assert __import__("os").environ["PHLO_PROJECT_PATH"] == "/previous/project"
    assert __import__("os").environ["PHLO_DOMAINS_PATH"] == "previous_pipelines"


def test_phlo_dev_keeps_runs_in_the_project_unless_a_home_is_set(monkeypatch, tmp_path) -> None:
    (tmp_path / "pyproject.toml").write_text("[project]\nname = 'demo'\nversion = '0.1.0'\n")
    (tmp_path / "domains").mkdir()
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PHLO_RUN_JOURNAL", raising=False)
    homes: list[str] = []
    journals: list[str] = []

    def fake_run(cmd: list[str], check: bool, env: dict[str, str]) -> CompletedProcess[str]:
        homes.append(env["DAGSTER_HOME"])
        journals.append(env["PHLO_RUN_JOURNAL"])
        return CompletedProcess(cmd, 0)

    monkeypatch.setattr("phlo_dagster.cli_dev.subprocess.run", fake_run)

    monkeypatch.delenv("DAGSTER_HOME", raising=False)
    CliRunner().invoke(dev, [], catch_exceptions=False)
    monkeypatch.setenv("DAGSTER_HOME", "/chosen/home")
    CliRunner().invoke(dev, [], catch_exceptions=False)

    kept = tmp_path / ".phlo" / "state" / "dagster"
    assert homes == [str(kept), "/chosen/home"]
    assert kept.is_dir()
    assert journals == ["true", "true"]


def test_phlo_dev_refuses_a_project_whose_code_is_in_the_old_folder(monkeypatch, tmp_path) -> None:
    (tmp_path / "pyproject.toml").write_text("[project]\nname = 'demo'\nversion = '0.1.0'\n")
    (tmp_path / "workflows").mkdir()
    (tmp_path / "workflows" / "load.py").write_text("import phlo\n")
    monkeypatch.chdir(tmp_path)

    result = CliRunner().invoke(dev, [])

    assert isinstance(result.exception, PhloConfigError)
    assert "phlo migrate domains" in str(result.exception)
    assert not (tmp_path / "domains").exists()


def test_the_code_server_refuses_it_too(tmp_path) -> None:
    (tmp_path / "workflows").mkdir()
    (tmp_path / "workflows" / "load.py").write_text("import phlo\n")

    with pytest.raises(PhloConfigError, match="phlo migrate domains"):
        discover_user_pipelines(tmp_path / "domains")

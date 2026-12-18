"""dbt started through exec in a container gets the variables its profile refers to."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from phlo_dbt import exec_env


def test_the_wrapper_resolves_the_profile_then_execs_the_command(monkeypatch) -> None:
    calls: list[tuple[str, object]] = []

    def prepare(*, project_dir: Path | None, target: str | None) -> None:
        calls.append(("prepare", (project_dir, target)))
        os.environ["PHLO_DUCKDB_ATTACH_LAKE_PATH"] = "ducklake:postgres:password=x"

    monkeypatch.setattr(exec_env, "prepare_profile_env", prepare)
    monkeypatch.setattr(exec_env.os, "execvp", lambda file, argv: calls.append((file, argv)))
    monkeypatch.delenv("PHLO_DUCKDB_ATTACH_LAKE_PATH", raising=False)

    exec_env.main(["--project-dir", "/app/dbt", "--target", "dev", "--", "dbt", "compile"])

    assert calls == [
        ("prepare", (Path("/app/dbt"), "dev")),
        ("dbt", ["dbt", "compile"]),
    ]
    assert os.environ["PHLO_DUCKDB_ATTACH_LAKE_PATH"] == "ducklake:postgres:password=x"
    monkeypatch.delenv("PHLO_DUCKDB_ATTACH_LAKE_PATH")


def test_exec_command_round_trips_through_main(monkeypatch) -> None:
    seen: list[list[str]] = []
    monkeypatch.setattr(exec_env, "prepare_profile_env", lambda **_: None)
    monkeypatch.setattr(exec_env.os, "execvp", lambda file, argv: seen.append(argv))

    command = exec_env.exec_command(["dbt", "run", "--select", "a"], project_dir="/app/dbt")
    assert command[:3] == ["python", "-m", "phlo_dbt.exec_env"]
    exec_env.main(command[3:])

    assert seen == [["dbt", "run", "--select", "a"]]


def test_a_missing_command_is_refused() -> None:
    with pytest.raises(SystemExit):
        exec_env.main(["--target", "dev", "--"])

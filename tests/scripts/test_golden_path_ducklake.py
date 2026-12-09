"""Tests for the DuckLake stack mode of the golden path script.

The live run needs Docker and a browser, so these cover its pure parts:
argument handling, the packages installed for ``phlo[ducklake]``, the
generated workflow files and the result normalisation.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts"))


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, REPO_ROOT / "scripts" / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


run_golden_path = _load("run_golden_path")
ducklake = _load("golden_path_ducklake")


def test_stack_defaults_to_lakehouse() -> None:
    assert run_golden_path.parse_args([]).stack == "lakehouse"


def test_ducklake_stack_names_its_own_default_project() -> None:
    run = run_golden_path._new_run(run_golden_path.parse_args(["--stack", "ducklake"]))

    assert run.project_name == "phlo-golden-path-ducklake"


@pytest.mark.parametrize("flag", ["--test-all", "--test-api"])
def test_ducklake_stack_refuses_lakehouse_service_tests(flag: str) -> None:
    with pytest.raises(SystemExit):
        run_golden_path.parse_args(["--stack", "ducklake", flag])


def test_stack_extra_packages_follow_the_ducklake_extra() -> None:
    specs = ducklake.stack_extra_packages(REPO_ROOT)
    names = {Path(spec.split("[")[0]).name for spec in specs}

    assert {"phlo-ducklake", "phlo-duckdb", "phlo-dbt", "phlo-dlt", "phlo-api"} <= names
    assert not {"phlo-trino", "phlo-nessie", "phlo-minio", "phlo-iceberg"} & names
    assert f"{REPO_ROOT / 'packages' / 'phlo-duckdb'}[dbt]" in specs


def test_stack_extra_packages_refuses_a_package_outside_the_workspace(tmp_path: Path) -> None:
    (tmp_path / "packages").mkdir()
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "phlo"\n[project.optional-dependencies]\nducklake = ["phlo-gone>=1"]\n',
        encoding="utf-8",
    )

    with pytest.raises(ducklake.DuckLakeGoldenPathFailure, match="phlo-gone"):
        ducklake.stack_extra_packages(tmp_path)


def test_workflow_files_add_a_dbt_mart_and_quality_rules(tmp_path: Path) -> None:
    ducklake._write_workflow_files(tmp_path)

    dbt = tmp_path / "workflows" / "transforms" / "dbt"
    assert "profile: phlo" in (dbt / "dbt_project.yml").read_text()
    assert (
        "source('raw', 'events')" in (dbt / "models" / "marts" / "events_summary.sql").read_text()
    )
    assert "data_tests: [not_null, unique]" in (dbt / "models" / "marts" / "schema.yml").read_text()
    rules = (tmp_path / "workflows" / "quality" / "events.py").read_text()
    assert 'asset_key="dlt_events"' in rules
    compile(rules, "events.py", "exec")


def test_normalise_compares_integer_columns_as_integers() -> None:
    rows = [{"name": "alpha", "events": "1", "total_value": "10"}]

    assert ducklake._normalise(rows) == [{"name": "alpha", "events": 1, "total_value": 10}]

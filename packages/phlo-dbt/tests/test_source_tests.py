"""The dbt tests of sources run as checks of the asset that loads the source."""

from __future__ import annotations

import json
import logging
import subprocess
from pathlib import Path
from typing import Any

import pytest
from phlo.capabilities.registry import CapabilityRegistry
from phlo.capabilities.specs import AssetCheckSpec, AssetSpec

from phlo_dbt.asset_checks import dbt_asset_check_index
from phlo_dbt.source_tests import source_test_checks
from phlo_dbt.transformer import DbtTransformer
from phlo_dbt.translator import DbtSpecTranslator


def _test(name: str, kind: str, parents: list[str], **more: Any) -> dict[str, Any]:
    model = "{{ get_where_subquery(source('raw', 'events')) }}"
    return {
        "name": name,
        "resource_type": "test",
        "test_metadata": {"name": kind, "kwargs": {"model": model}},
        "depends_on": {"nodes": parents},
        **more,
    }


def _source(name: str) -> dict[str, Any]:
    return {"resource_type": "source", "source_name": "raw", "schema": "raw", "name": name}


EVENTS, USERS, REPORT = "source.shop.raw.events", "source.shop.raw.users", "model.shop.report"
MANIFEST: dict[str, Any] = {
    "sources": {EVENTS: _source("events"), USERS: _source("users")},
    "nodes": {
        REPORT: {
            "name": "report",
            "resource_type": "model",
            "schema": "marts",
            "depends_on": {"nodes": [EVENTS]},
        },
        "test.shop.id": _test("id_not_null", "not_null", [EVENTS]),
        "test.shop.kind": _test("kind_known", "accepted_values", [EVENTS]),
        "test.shop.soft": _test("soft_unique", "unique", [EVENTS], tags=["warn"]),
        "test.shop.user": _test("user_known", "relationships", [USERS, EVENTS]),
        "test.shop.both": _test("both", "relationships", [EVENTS, REPORT]),
    },
}


def _checks(tmp_path: Path) -> list[AssetCheckSpec]:
    translator = DbtSpecTranslator()
    return source_test_checks(MANIFEST, translator, project_dir=tmp_path, profiles_dir=tmp_path)


def test_tests_of_a_source_are_checks_of_its_table_with_the_severity_of_other_tests(
    tmp_path: Path,
) -> None:
    checks = {check.name.rsplit("__", 1)[-1]: check for check in _checks(tmp_path)}

    assert {name: check.blocking for name, check in checks.items()} == {
        "id_not_null": True,
        "kind_known": False,
        "soft_unique": False,
        "user_known": True,
    }
    assert {check.table for check in checks.values()} == {"raw.events"}
    # The model still runs the test that reads it, and no test of a source.
    _, names = dbt_asset_check_index(MANIFEST, translator=DbtSpecTranslator())
    assert names == {"report": ("both",)}


@pytest.mark.parametrize("loaded", [True, False])
def test_the_check_runs_with_the_loader_or_else_with_a_model_that_reads_the_source(
    tmp_path: Path, loaded: bool
) -> None:
    registry = CapabilityRegistry()
    registry.register("asset", AssetSpec(key="report", group=None, description=None))
    if loaded:
        metadata = {"phlo/relation": "raw.events"}
        registry.register(
            "asset", AssetSpec(key="load", group=None, description=None, metadata=metadata)
        )
    registry.register("check", _checks(tmp_path)[0])

    assert registry.list("check")[0].asset_key == ("load" if loaded else "report")


class _Runtime:
    run_id = "run1"
    partition_key = "2026-01-02"
    tags: dict[str, str] = {}
    logger = logging.getLogger(__name__)


def _dbt(tmp_path: Path, monkeypatch, results: list[dict[str, Any]]) -> list[list[str]]:
    """Stand in for dbt, which leaves ``results``, and return the calls it gets."""
    calls: list[list[str]] = []

    def run(self: DbtTransformer, args: list[str]) -> subprocess.CompletedProcess:
        calls.append(args)
        folder = Path(args[args.index("--target-path") + 1])
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "run_results.json").write_text(json.dumps({"results": results}))
        (folder / "manifest.json").write_text(json.dumps(MANIFEST))
        return subprocess.CompletedProcess(args, 1, stdout="Database Error: no such table")

    monkeypatch.setattr(DbtTransformer, "_run_command", run)
    monkeypatch.setattr(DbtTransformer, "_profiles_for", lambda self, ref, folder: tmp_path)
    monkeypatch.setattr("phlo_dbt.transformer.resolve_dbt_executable", lambda: "dbt")
    monkeypatch.setattr("phlo_dbt.transformer.ensure_source_routing", lambda *a, **k: None)
    monkeypatch.setattr("phlo_dbt.source_tests.resolve_dbt_target_name", lambda runtime: "dev")
    return calls


def test_the_check_runs_that_one_test_for_the_day_of_the_run(tmp_path: Path, monkeypatch) -> None:
    result = {"unique_id": "test.shop.id", "status": "fail", "failures": 3}
    calls = _dbt(tmp_path, monkeypatch, [result])
    check = _checks(tmp_path)[0]
    assert check.fn is not None

    outcome = check.fn(_Runtime())  # type: ignore[arg-type]

    assert (outcome.passed, outcome.severity) == (False, "error")
    assert outcome.check_name == check.name
    assert outcome.metadata["partition_key"] == "2026-01-02"
    args = calls[0]
    assert args[args.index("--select") + 1] == "id_not_null"
    assert '"partition_date_str": "2026-01-02"' in args[args.index("--vars") + 1]


def test_a_test_that_dbt_did_not_run_is_not_a_pass(tmp_path: Path, monkeypatch) -> None:
    _dbt(tmp_path, monkeypatch, [])
    check = _checks(tmp_path)[0]
    assert check.fn is not None

    with pytest.raises(RuntimeError, match="did not run the test id_not_null.*no such table"):
        check.fn(_Runtime())  # type: ignore[arg-type]

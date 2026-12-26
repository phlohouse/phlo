"""Prove full refresh removes stale data without changing incremental defaults."""

import json
import shutil
import subprocess
from types import SimpleNamespace

import pytest
from phlo.logging import get_logger

from phlo_dbt.assets import _run_dbt_model
from phlo_dbt.grouped import run_dbt_group
from phlo_dbt.translator import DbtSpecTranslator


def test_dbt_asset_full_refresh_replaces_disposable_incremental_table(tmp_path):
    duckdb = pytest.importorskip("duckdb")
    pytest.importorskip("dbt.adapters.duckdb")
    dbt = shutil.which("dbt")
    if dbt is None:
        # reason: This disposable integration test requires the optional dbt CLI.
        pytest.skip("dbt CLI is not installed")
    (tmp_path / "models").mkdir()
    (tmp_path / "seeds").mkdir()
    (tmp_path / "profiles").mkdir()
    database = tmp_path / "disposable.duckdb"
    (tmp_path / "dbt_project.yml").write_text(
        "name: refresh_test\nprofile: refresh_test\nversion: '1.0'\nconfig-version: 2\n"
    )
    (tmp_path / "profiles" / "profiles.yml").write_text(
        f"refresh_test:\n  target: dev\n  outputs:\n    dev:\n      type: duckdb\n      path: {database}\n      threads: 1\n"
    )
    (tmp_path / "models" / "orders.sql").write_text(
        "{{ config(materialized='incremental', unique_key='id') }}\nselect * from {{ ref('source_orders') }}\n"
    )
    source = tmp_path / "seeds" / "source_orders.csv"
    source.write_text("id,value\n1,11\n2,29\n")
    runtime = SimpleNamespace(
        partition_key=None,
        tags={},
        logger=get_logger("full-refresh-test"),
        run_id=None,
        resources={},
    )

    def seed():
        result = subprocess.run(
            [dbt, "seed", "--full-refresh", "--profiles-dir", str(tmp_path / "profiles")],
            cwd=tmp_path,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, result.stdout + result.stderr

    def run():
        result = _run_dbt_model(
            model_name="orders",
            asset_key="orders",
            project_dir=tmp_path,
            profiles_dir=tmp_path / "profiles",
            runtime=runtime,
            manifest=json.loads((tmp_path / "target" / "manifest.json").read_text()),
            translator=DbtSpecTranslator(),
            test_names=(),
        )
        materialization = result[-1]
        assert materialization.status == "success"
        assert materialization.metadata["transform_status"] == "success"
        assert materialization.metadata["transform_counts"]["failed"] == 0

    def rows():
        with duckdb.connect(str(database)) as connection:
            return connection.execute("select id, value from orders order by id").fetchall()

    seed()
    run()
    assert rows() == [(1, 11), (2, 29)]
    source.write_text("id,value\n2,31\n3,47\n")
    seed()
    runtime.tags = {"phlo/full_refresh_asset": "another_asset"}
    run()
    assert rows() == [(1, 11), (2, 31), (3, 47)]
    runtime.tags = {"phlo/full_refresh_asset": "orders"}
    run()
    assert rows() == [(2, 31), (3, 47)]


def test_a_group_rebuilds_one_asset_in_full_between_what_it_reads_and_the_rest(
    monkeypatch, tmp_path
):
    """Every orchestrator that groups its steps depends on this, also for a single model."""
    builds = []

    class Transformer:
        def __init__(self, **_kwargs):
            self.build_run_results = None

        def run_transform(self, *, partition_key, parameters):
            chosen = parameters["select"]
            builds.append((sorted(chosen), parameters["full_refresh"]))
            status = "error" if "broken" in chosen else "success"
            self.build_run_results = {
                "results": [{"unique_id": f"model.p.{name}", "status": status} for name in chosen]
            }
            failed = status == "error"
            return SimpleNamespace(
                status="failure" if failed else "success", error="it broke" if failed else None
            )

    monkeypatch.setattr("phlo_dbt.grouped.DbtTransformer", Transformer)
    monkeypatch.setattr("phlo_dbt.grouped.resolve_dbt_target_name", lambda _runtime: "dev")
    reads = {"stg": [], "mid": ["stg"], "orders": ["mid"], "late": ["orders"], "broken": []}
    nodes = {
        f"model.p.{name}": {
            "resource_type": "model",
            "name": name,
            "depends_on": {"nodes": [f"model.p.{parent}" for parent in parents]},
        }
        for name, parents in reads.items()
    }

    def build(*selected, refreshed=None):
        builds.clear()
        return run_dbt_group(
            SimpleNamespace(
                partition_key=None,
                tags={"phlo/full_refresh_asset": refreshed} if refreshed else {},
                logger=get_logger("full-refresh-test"),
                run_id="run",
                resources={},
            ),
            frozenset(selected),
            project_dir=tmp_path,
            profiles_dir=tmp_path,
            manifest={"nodes": nodes},
            asset_keys={uid: node["name"] for uid, node in nodes.items()},
            tests={},
            translator=DbtSpecTranslator(),
        )

    build("orders", refreshed="orders")
    assert builds == [(["orders"], True)]

    # stg is read through mid, which this run leaves alone.
    result = build("stg", "orders", "late", refreshed="orders")
    assert builds == [(["stg"], False), (["orders"], True), (["late"], False)]
    assert (set(result.outcomes), result.error) == ({"stg", "orders", "late"}, None)

    build("stg", "orders", refreshed="late")
    assert builds == [(["orders", "stg"], False)]

    result = build("broken", "late", refreshed="broken")
    assert builds == [(["late"], False), (["broken"], True)]
    assert (set(result.outcomes), result.error) == ({"late", "broken"}, "it broke")

    build("stg", "orders", "late", refreshed="stg,orders")
    assert builds == [(["orders", "stg"], True), (["late"], False)]

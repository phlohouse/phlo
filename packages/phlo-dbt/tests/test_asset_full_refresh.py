"""Prove full refresh removes stale data without changing incremental defaults."""

import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from phlo.logging import get_logger

from phlo_dbt.assets import _run_dbt_model
from phlo_dbt.grouped import run_dbt_group
from phlo_dbt.translator import DbtSpecTranslator


@pytest.mark.integration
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


@st.composite
def _dag_scenario(draw):
    """Generate a random acyclic model graph, selected subset, and full-refresh subset."""
    count = draw(st.integers(min_value=2, max_value=6))
    names = [f"m{i}" for i in range(count)]
    parents: dict[str, list[str]] = {}
    for idx, name in enumerate(names):
        possible = names[:idx]
        parents[name] = draw(st.lists(st.sampled_from(possible), unique=True)) if possible else []
    selected = draw(st.sets(st.sampled_from(names), min_size=1))
    refreshed = draw(st.sets(st.sampled_from(names)))
    return parents, selected, refreshed


@settings(max_examples=40, deadline=None)
@given(scenario=_dag_scenario())
def test_group_full_refresh_preserves_dag_order_and_refresh_flags(
    scenario: tuple[dict[str, list[str]], set[str], set[str]],
) -> None:
    parents, selected, refreshed = scenario
    builds: list[tuple[list[str], bool]] = []

    class Transformer:
        def __init__(self, **_kwargs):
            self.build_run_results = None

        def run_transform(self, *, partition_key, parameters):
            chosen = list(parameters["select"])
            builds.append((chosen, bool(parameters["full_refresh"])))
            self.build_run_results = {
                "results": [
                    {"unique_id": f"model.p.{name}", "status": "success"} for name in chosen
                ]
            }
            return SimpleNamespace(status="success", error=None)

    nodes = {
        f"model.p.{name}": {
            "resource_type": "model",
            "name": name,
            "depends_on": {"nodes": [f"model.p.{parent}" for parent in deps]},
        }
        for name, deps in parents.items()
    }
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("phlo_dbt.grouped.DbtTransformer", Transformer)
        mp.setattr("phlo_dbt.grouped.resolve_dbt_target_name", lambda _runtime: "dev")
        result = run_dbt_group(
            SimpleNamespace(
                partition_key=None,
                tags={"phlo/full_refresh_asset": ",".join(sorted(refreshed))} if refreshed else {},
                logger=get_logger("full-refresh-prop"),
                run_id="run",
                resources={},
            ),
            frozenset(selected),
            project_dir=Path("/nonexistent"),
            profiles_dir=Path("/nonexistent"),
            manifest={"nodes": nodes},
            asset_keys={uid: node["name"] for uid, node in nodes.items()},
            tests={},
            translator=DbtSpecTranslator(),
        )

    assert result.error is None
    built_order: list[str] = []
    batch_of: dict[str, int] = {}
    refreshed_flag: dict[str, bool] = {}
    for batch_idx, (chosen, is_refresh) in enumerate(builds):
        for name in chosen:
            built_order.append(name)
            batch_of[name] = batch_idx
            refreshed_flag[name] = is_refresh
    # Every selected model runs exactly once with the exact requested refresh flag.
    assert sorted(built_order) == sorted(selected)
    assert refreshed_flag == {name: name in refreshed for name in selected}

    # Reachable selected ancestors must never run in a later batch than their descendants.
    def ancestors(node: str) -> set[str]:
        seen: set[str] = set()
        stack = list(parents[node])
        while stack:
            cur = stack.pop()
            if cur not in seen:
                seen.add(cur)
                stack.extend(parents[cur])
        return seen

    for node in selected:
        for ancestor in ancestors(node) & selected:
            assert batch_of[ancestor] <= batch_of[node]

"""Prove dbt seeds are unpartitioned and reload only when they change."""

from __future__ import annotations

import json
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest
from phlo.logging import get_logger

from phlo_dbt.asset_checks import dbt_asset_check_index
from phlo_dbt.assets import _run_dbt_model
from phlo_dbt.grouped import run_dbt_group
from phlo_dbt.seeds import (
    SEED_LOADS_FILE,
    loaded_seeds,
    record_seed_loads,
    seed_fingerprint,
    seed_record_key,
    unchanged_seeds,
)
from phlo_dbt.translator import DbtSpecTranslator

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture(autouse=True)
def query_engine(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """The query engine these seeds are looked up in: none, unless a test sets ``found``."""
    engine = SimpleNamespace(found=None)
    monkeypatch.setattr("phlo_dbt.seeds.resolve_capability", lambda *_a, **_k: engine.found)
    return engine


def _seed(checksum: str = "abc", **config: object) -> dict[str, object]:
    return {
        "resource_type": "seed",
        "name": "countries",
        "checksum": {"name": "sha256", "checksum": checksum},
        "config": config,
        "relation_name": '"db"."main"."countries"',
    }


def test_seed_is_unchanged_only_for_the_recorded_target_and_fingerprint(tmp_path: Path) -> None:
    nodes = {"seed.p.countries": _seed()}
    assert unchanged_seeds(tmp_path, "dev", nodes) == set()

    record_seed_loads(tmp_path, "dev", nodes, {"seed.p.countries"})

    assert unchanged_seeds(tmp_path, "dev", nodes) == {"seed.p.countries"}
    assert unchanged_seeds(tmp_path, "prod", nodes) == set()
    assert unchanged_seeds(tmp_path, "dev", {"seed.p.countries": _seed("def")}) == set()
    assert (
        unchanged_seeds(tmp_path, "dev", {"seed.p.countries": _seed(quote_columns=True)}) == set()
    )


def test_a_seed_whose_table_is_gone_is_loaded_again(
    tmp_path: Path, query_engine: SimpleNamespace
) -> None:
    nodes = {"seed.p.countries": _seed()}
    record_seed_loads(tmp_path, "dev", nodes, {"seed.p.countries"})
    asked: list[str] = []
    query_engine.found = SimpleNamespace(provider=SimpleNamespace(execute=asked.append))
    assert unchanged_seeds(tmp_path, "dev", nodes) == {"seed.p.countries"}

    def no_table(sql: str) -> None:
        raise RuntimeError("Table does not exist")

    query_engine.found.provider.execute = no_table

    assert asked == ['SELECT 1 FROM "db"."main"."countries" WHERE 1 = 0']
    assert unchanged_seeds(tmp_path, "dev", nodes) == set()


def test_concurrent_seed_runs_keep_every_record(tmp_path: Path) -> None:
    nodes = {f"seed.p.s{index}": _seed(f"c{index}") for index in range(40)}

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda uid: record_seed_loads(tmp_path, "dev", nodes, {uid}), nodes))

    assert unchanged_seeds(tmp_path, "dev", nodes) == set(nodes)


def test_models_and_seeds_without_a_checksum_are_never_unchanged(tmp_path: Path) -> None:
    model = {**_seed(), "resource_type": "model"}
    bare = {**_seed(), "checksum": {}}
    nodes = {"model.p.m": model, "seed.p.bare": bare}
    record_seed_loads(tmp_path, "dev", nodes, nodes)

    assert seed_fingerprint(bare) is None
    assert not (tmp_path / SEED_LOADS_FILE).exists()
    assert unchanged_seeds(tmp_path, "dev", nodes) == set()


def test_an_unreadable_record_reloads_every_seed(tmp_path: Path) -> None:
    path = tmp_path / SEED_LOADS_FILE
    path.parent.mkdir(parents=True)
    path.write_text("{not json", encoding="utf-8")

    assert unchanged_seeds(tmp_path, "dev", {"seed.p.countries": _seed()}) == set()


def test_only_seeds_dbt_loaded_successfully_count_as_loaded() -> None:
    results = {
        "results": [
            {"unique_id": "seed.p.ok", "status": "success"},
            {"unique_id": "seed.p.bad", "status": "error"},
            {"unique_id": "model.p.m", "status": "success"},
        ]
    }
    assert loaded_seeds(results) == {"seed.p.ok"}
    assert loaded_seeds(None) == set()


@pytest.fixture
def seed_project(tmp_path: Path):
    duckdb = pytest.importorskip("duckdb")
    pytest.importorskip("dbt.adapters.duckdb")
    dbt = shutil.which("dbt")
    if dbt is None:
        # reason: This disposable integration test requires the optional dbt CLI.
        pytest.skip("dbt CLI is not installed")
    (tmp_path / "seeds").mkdir()
    (tmp_path / "profiles").mkdir()
    database = tmp_path / "disposable.duckdb"
    (tmp_path / "dbt_project.yml").write_text(
        "name: seed_test\nprofile: seed_test\nversion: '1.0'\nconfig-version: 2\n"
    )
    (tmp_path / "profiles" / "profiles.yml").write_text(
        "seed_test:\n  target: dev\n  outputs:\n    dev:\n      type: duckdb\n"
        f"      path: {database}\n      threads: 1\n"
    )
    (tmp_path / "seeds" / "schema.yml").write_text(
        "version: 2\nseeds:\n  - name: countries\n    columns:\n      - name: code\n"
        "        data_tests: [not_null]\n"
    )
    source = tmp_path / "seeds" / "countries.csv"
    source.write_text("code,name\nGB,United Kingdom\nFR,France\n")

    def parse() -> dict:
        result = subprocess.run(
            [dbt, "parse", "--profiles-dir", str(tmp_path / "profiles")],
            cwd=tmp_path,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        return json.loads((tmp_path / "target" / "manifest.json").read_text())

    def rows() -> list[tuple]:
        with duckdb.connect(str(database)) as connection:
            return connection.execute("select code from countries order by code").fetchall()

    def drop_row() -> None:
        # Changes the table behind dbt's back: only a reload brings the row back.
        with duckdb.connect(str(database)) as connection:
            connection.execute("delete from countries where code = 'FR'")

    runtime = SimpleNamespace(
        partition_key=None,
        tags={},
        logger=get_logger("seed-test"),
        run_id=None,
        resources={},
    )
    return SimpleNamespace(
        path=tmp_path, source=source, parse=parse, rows=rows, drop_row=drop_row, runtime=runtime
    )


def _run_single(project, manifest: dict) -> list:
    translator = DbtSpecTranslator()
    _, tests = dbt_asset_check_index(manifest, translator=translator)
    return _run_dbt_model(
        model_name="countries",
        asset_key="countries",
        project_dir=project.path,
        profiles_dir=project.path / "profiles",
        runtime=project.runtime,
        manifest=manifest,
        translator=translator,
        test_names=tests.get("countries", ()),
        unique_id="seed.seed_test.countries",
    )


@pytest.mark.integration
def test_single_seed_run_reloads_only_on_change_or_full_refresh(seed_project) -> None:
    manifest = seed_project.parse()
    first = _run_single(seed_project, manifest)
    assert first[-1].metadata["dbt_status"] == "success"
    assert seed_project.rows() == [("FR",), ("GB",)]

    seed_project.drop_row()
    second = _run_single(seed_project, manifest)
    assert second[-1].status == "success"
    assert second[-1].metadata["dbt_status"] == "unchanged"
    # The seed's tests still ran against the existing table.
    assert [check.passed for check in second if hasattr(check, "passed")] == [True]
    assert seed_project.rows() == [("GB",)]

    seed_project.runtime.tags = {"phlo/full_refresh_asset": "countries"}
    _run_single(seed_project, manifest)
    assert seed_project.rows() == [("FR",), ("GB",)]

    seed_project.runtime.tags = {}
    seed_project.drop_row()
    seed_project.source.write_text("code,name\nGB,United Kingdom\nFR,France\nDE,Germany\n")
    changed = _run_single(seed_project, seed_project.parse())
    assert changed[-1].metadata["dbt_status"] == "success"
    assert seed_project.rows() == [("DE",), ("FR",), ("GB",)]


@pytest.mark.integration
def test_grouped_run_skips_unchanged_seeds(seed_project) -> None:
    manifest = seed_project.parse()
    translator = DbtSpecTranslator()
    _, tests = dbt_asset_check_index(manifest, translator=translator)
    asset_keys = {"seed.seed_test.countries": "countries"}

    def run():
        return run_dbt_group(
            seed_project.runtime,
            frozenset({"countries"}),
            project_dir=seed_project.path,
            profiles_dir=seed_project.path / "profiles",
            manifest=manifest,
            asset_keys=asset_keys,
            tests=tests,
            translator=translator,
        )

    assert run().outcomes["countries"][-1].metadata["dbt_status"] == "success"
    seed_project.drop_row()
    again = run()
    assert again.error is None
    assert again.outcomes["countries"][-1].metadata["dbt_status"] == "unchanged"
    assert seed_project.rows() == [("GB",)]


def _write_manifest(
    project_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    nodes: dict[str, dict[str, object]],
) -> None:
    (project_dir / "dbt_project.yml").write_text("name: seed_test\n", encoding="utf-8")
    target = project_dir / "target"
    target.mkdir(parents=True, exist_ok=True)
    (target / "manifest.json").write_text(json.dumps({"nodes": nodes}), encoding="utf-8")
    monkeypatch.setattr("phlo_dbt.assets.ensure_compiled", lambda *_a, **_k: True)


def test_seeds_are_unpartitioned_and_models_stay_daily(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from phlo_dbt.assets import _build_project_asset_specs

    _write_manifest(
        tmp_path,
        monkeypatch,
        {
            "seed.seed_test.countries": {
                "resource_type": "seed",
                "name": "countries",
                "depends_on": {"nodes": []},
                "tags": [],
                "config": {},
            },
            "model.seed_test.orders": {
                "resource_type": "model",
                "name": "orders",
                "depends_on": {"nodes": ["seed.seed_test.countries"]},
                "tags": [],
                "config": {},
            },
        },
    )

    specs, _ = _build_project_asset_specs(
        project_path=tmp_path, project_name="seed_test", key_prefix=None
    )

    by_key = {spec.key: spec for spec in specs}
    assert by_key["countries"].partitions is None
    assert by_key["orders"].partitions is not None
    assert by_key["orders"].partitions.kind == "daily"
    assert "countries" in by_key["orders"].deps


@pytest.mark.parametrize(
    ("ref", "key"),
    [(None, "dev"), ("main", "dev"), ("qa", "dev@qa"), ("pipeline-run-abc", None)],
)
def test_seed_loads_are_recorded_per_ref_and_never_on_a_run_s_own_branch(ref, key) -> None:
    runtime = SimpleNamespace(tags={"phlo/ref": ref} if ref else {}, resources={})
    assert seed_record_key(runtime, "dev") == key


def test_a_wap_run_always_loads_its_seeds(tmp_path: Path) -> None:
    # A seed loaded by an earlier run that was never published exists only
    # on that run's branch; the next run must load it on its own.
    nodes = {"seed.p.countries": _seed()}
    record_seed_loads(tmp_path, None, nodes, {"seed.p.countries"})
    assert not (tmp_path / SEED_LOADS_FILE).exists()
    assert unchanged_seeds(tmp_path, None, nodes) == set()


def test_a_model_waits_for_the_seed_that_its_relationship_test_reads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from phlo_dbt.assets import _build_project_asset_specs

    _write_manifest(
        tmp_path,
        monkeypatch,
        {
            "seed.seed_test.countries": {
                "resource_type": "seed",
                "name": "countries",
                "depends_on": {"nodes": []},
                "tags": [],
                "config": {},
            },
            "model.seed_test.orders": {
                "resource_type": "model",
                "name": "orders",
                "depends_on": {"nodes": []},
                "tags": [],
                "config": {},
            },
            "test.seed_test.relationships_orders_code__code__ref_countries_": {
                "resource_type": "test",
                "name": "relationships_orders_code__code__ref_countries_",
                "attached_node": "model.seed_test.orders",
                "depends_on": {"nodes": ["model.seed_test.orders", "seed.seed_test.countries"]},
                "test_metadata": {"name": "relationships"},
            },
        },
    )

    specs, _ = _build_project_asset_specs(
        project_path=tmp_path, project_name="seed_test", key_prefix=None
    )

    assert {spec.key: spec.deps for spec in specs} == {"countries": [], "orders": ["countries"]}

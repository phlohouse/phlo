"""Policies come from asset metadata and phlo.yaml; conflicts are refused."""

from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest

from phlo.exceptions import PhloConfigError
from phlo.retention import RetentionPolicy, retention_metadata
from phlo.retention.collect import (
    TablePolicy,
    merge_policies,
    policies_from_assets,
    policies_from_project,
)
from phlo.retention.static import retention_declared

if TYPE_CHECKING:
    from pathlib import Path

POLICY = RetentionPolicy("ts", timedelta(days=30))


def test_assets_without_retention_contribute_nothing() -> None:
    assert policies_from_assets([SimpleNamespace(key="a", metadata={"table_name": "x"})]) == []


def test_assets_with_retention_yield_one_policy_per_landed_table() -> None:
    asset = SimpleNamespace(
        key="grp.events", metadata=retention_metadata(POLICY, ["raw.a", "raw.b"])
    )
    found = policies_from_assets([asset])
    assert [(p.table, p.policy, p.asset_key) for p in found] == [
        ("raw.a", POLICY, "grp.events"),
        ("raw.b", POLICY, "grp.events"),
    ]


def test_conflicting_policies_for_one_table_are_refused() -> None:
    other = RetentionPolicy("ts", timedelta(days=5))
    with pytest.raises(PhloConfigError, match="two different retention policies"):
        merge_policies([TablePolicy("raw.a", POLICY, "x")], [TablePolicy("raw.a", other, "y")])


def test_identical_duplicates_collapse() -> None:
    merged = merge_policies(
        [TablePolicy("raw.a", POLICY, "x")], [TablePolicy("raw.a", POLICY, "y")]
    )
    assert len(merged) == 1


def test_same_table_name_in_two_stores_is_two_policies() -> None:
    lake = RetentionPolicy("ts", timedelta(days=30), store="lake")
    serving = RetentionPolicy("ts", timedelta(days=5), store="serving")
    merged = merge_policies([TablePolicy("raw.a", lake, "x")], [TablePolicy("raw.a", serving, "y")])
    assert [item.policy.store for item in merged] == ["lake", "serving"]


def test_phlo_yaml_store_names_the_table_store(tmp_path: Path) -> None:
    _project(
        tmp_path,
        "name: demo\nretention:\n  marts.daily:\n    column: day\n    keep: 30d\n    store: clickhouse\n",
    )
    [item] = policies_from_project(tmp_path)
    assert item.policy.store == "clickhouse"


def _project(root: Path, text: str) -> None:
    (root / "phlo.yaml").write_text(text)


def test_phlo_yaml_retention_for_tables_phlo_did_not_create(tmp_path: Path) -> None:
    _project(
        tmp_path,
        "name: demo\nretention:\n  legacy.events:\n    column: created_at\n    keep: 90d\n    snapshots: 14d\n",
    )
    [item] = policies_from_project(tmp_path)
    assert item.table == "legacy.events"
    assert item.policy == RetentionPolicy("created_at", timedelta(days=90), timedelta(days=14))
    assert item.source == "phlo.yaml"


def test_phlo_yaml_without_retention_is_empty(tmp_path: Path) -> None:
    _project(tmp_path, "name: demo\n")
    assert policies_from_project(tmp_path) == []


def test_invalid_phlo_yaml_policy_fails_when_the_project_loads(tmp_path: Path) -> None:
    from phlo.config.project import ProjectConfigError

    _project(tmp_path, "retention:\n  raw.t:\n    column: ts\n    keep: soon\n")
    with pytest.raises(ProjectConfigError):
        policies_from_project(tmp_path)


def test_static_detection_reads_source_without_importing_it(tmp_path: Path) -> None:
    pipelines = tmp_path / "domains"
    pipelines.mkdir()
    (pipelines / "a.py").write_text("@ingest(table_name='t')\ndef f(): ...\n")
    assert retention_declared(tmp_path, {}) is False
    (pipelines / "b.py").write_text("@ingest(retention=None)\ndef g(): ...\n")
    assert retention_declared(tmp_path, {}) is False
    (pipelines / "c.py").write_text(
        "@ingest(retention={'column': 'ts', 'keep': '1d'})\ndef h(): ...\n"
    )
    assert retention_declared(tmp_path, {}) is True


def test_static_detection_sees_phlo_yaml_and_dbt_meta(tmp_path: Path) -> None:
    assert retention_declared(tmp_path, {"retention": {"raw.t": {}}}) is True
    models = tmp_path / "domains" / "dbt"
    models.mkdir(parents=True)
    (models / "schema.yml").write_text(
        "models:\n  - name: m\n    meta:\n      phlo/retention: {}\n"
    )
    assert retention_declared(tmp_path, {}) is True

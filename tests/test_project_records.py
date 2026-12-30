"""A project without containers keeps phlo's own records in its folder."""

from __future__ import annotations

import shutil
from typing import TYPE_CHECKING

import pytest

from phlo.capabilities.settings import SettingsScope
from phlo.capabilities.specs import FieldSpec, NormalizedSchema
from phlo.data_product_state import (
    DataProductStoreResolutionError,
    resolve_data_product_state_store,
)
from phlo.project_records import RECORDS, FileSettingsStore, ProjectRecordsUnavailable
from phlo.schema_registry import FileSchemaRegistry, SchemaRegistry, project_schema_registry

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture
def puddle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name in (
        "PHLO_DATA_PRODUCT_STATE_STORE",
        "PHLO_REGISTRY_DB_URL",
        "PHLO_LINEAGE_DB_URL",
        "DAGSTER_PG_DB_CONNECTION_STRING",
    ):
        monkeypatch.delenv(name, raising=False)
    root = tmp_path / "puddle"
    root.mkdir()
    (root / "phlo.yaml").write_text("name: puddle\ninfrastructure:\n  container_backend: none\n")
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(root))
    return root


def test_a_failed_change_leaves_the_record_as_it_was(puddle: Path) -> None:
    store = FileSettingsStore(puddle)
    store.put(SettingsScope.GLOBAL, "a", {"n": 1})
    store.put(SettingsScope.GLOBAL, "b", {"n": 2})

    def fail(_current: object) -> dict[str, object]:
        raise ValueError("no")

    with pytest.raises(ValueError, match="no"):
        store.mutate(SettingsScope.GLOBAL, "a", fail)

    records = [store.get(SettingsScope.GLOBAL, name) for name in ("a", "b", "c")]
    assert [record.settings if record else None for record in records] == [{"n": 1}, {"n": 2}, None]
    assert (puddle / RECORDS).stat().st_mode & 0o777 == 0o600


def test_a_damaged_records_file_is_reported_and_kept(puddle: Path) -> None:
    file = puddle / RECORDS
    file.parent.mkdir(parents=True)
    file.write_bytes(b"not a database, and long enough to be read as one" * 40)

    with pytest.raises(ProjectRecordsUnavailable, match="records.sqlite"):
        FileSettingsStore(puddle).get(SettingsScope.GLOBAL, "a")
    assert file.read_bytes().startswith(b"not a database")


def test_data_product_states_are_in_the_folder_and_move_with_it(puddle: Path) -> None:
    resolve_data_product_state_store(puddle).write_review_config(config={"owner": "sales"})
    moved = puddle.with_name("moved")
    shutil.move(puddle, moved)

    assert resolve_data_product_state_store(moved).review_config() == {"owner": "sales"}


def test_a_state_store_the_project_names_is_used_instead(puddle: Path) -> None:
    with (puddle / "phlo.yaml").open("a") as file:
        file.write("capabilities:\n  defaults:\n    data_product_state_store: elsewhere\n")

    with pytest.raises(DataProductStoreResolutionError):
        resolve_data_product_state_store(puddle)


def test_schema_snapshots_are_kept_once_per_schema(puddle: Path) -> None:
    registry = project_schema_registry(puddle)
    assert isinstance(registry, FileSchemaRegistry)
    first = NormalizedSchema(fields=[FieldSpec("id", "int32")])
    second = NormalizedSchema(fields=[FieldSpec("id", "int64")])
    registry.snapshot_schema("raw.orders", first)
    registry.snapshot_schema("raw.orders", second, source="contract")
    latest = registry.snapshot_schema("raw.orders", first)
    registry.snapshot_schema("raw.other", second)

    snapshots = registry.get_latest_snapshots("raw.orders", limit=5)

    assert [snapshot.source for snapshot in snapshots] == ["materialization", "contract"]
    assert snapshots[0].snapshot_id == latest


def test_a_registry_database_in_the_settings_is_used_instead(
    puddle: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PHLO_REGISTRY_DB_URL", "postgresql://elsewhere/db")

    assert isinstance(project_schema_registry(puddle), SchemaRegistry)

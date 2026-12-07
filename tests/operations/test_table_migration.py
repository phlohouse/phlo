"""Copying tables between table stores: row checks, failures and the CLI.

Fake stores cover the engine's rules; a real DuckLake lake and a SQLite-backed
Iceberg catalogue cover a full move in both directions when both are installed.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from click.testing import CliRunner

from phlo.capabilities import TableExport, TableTransferStore
from phlo.exceptions import PhloConfigError
from phlo.operations import table_migration
from phlo.operations.table_migration import migrate_tables


class FakeStore:
    """A table store holding Arrow tables in memory."""

    def __init__(self, tables: dict[str, pa.Table] | None = None) -> None:
        self.tables = dict(tables or {})
        self.partitions: dict[str, tuple[tuple[str, str], ...]] = {}
        self.lose_rows = 0

    def list_table_names(self, *, override_ref: str | None = None) -> list[str]:
        return sorted(self.tables)

    def count_rows(self, *, table_name: str, override_ref: str | None = None) -> int:
        return self.tables[table_name].num_rows if table_name in self.tables else 0

    def export_table(
        self, *, table_name: str, directory: Path, override_ref: str | None = None
    ) -> TableExport:
        table = self.tables[table_name]
        path = directory / "part-00000.parquet"
        pq.write_table(table, path)
        return TableExport(
            table_name=table_name,
            schema=table.schema,
            files=(path,),
            rows=table.num_rows,
            partition_spec=self.partitions.get(table_name, ()),
        )

    def import_table(
        self, *, export: TableExport, replace: bool = False, override_ref: str | None = None
    ) -> dict[str, int]:
        if self.tables.get(export.table_name) is not None and not replace:
            raise PhloConfigError(message=f"Table {export.table_name} already has rows")
        data = pa.concat_tables(pq.read_table(path) for path in export.files)
        self.tables[export.table_name] = data.slice(0, data.num_rows - self.lose_rows)
        self.partitions[export.table_name] = export.partition_spec
        return {"rows_inserted": data.num_rows, "rows_deleted": 0}


def _rows(count: int) -> pa.Table:
    return pa.table({"id": list(range(count)), "name": [f"n{i}" for i in range(count)]})


def test_fake_store_meets_the_protocol() -> None:
    assert isinstance(FakeStore(), TableTransferStore)


def test_copies_every_table_with_partitioning() -> None:
    source = FakeStore({"raw.a": _rows(3), "raw.b": _rows(0)})
    source.partitions["raw.a"] = (("id", "identity"),)
    target = FakeStore()

    report = migrate_tables(source, target, source_name="lake", target_name="berg")

    assert report.ok
    assert [(t.table_name, t.state, t.target_rows) for t in report.tables] == [
        ("raw.a", "copied", 3),
        ("raw.b", "copied", 0),
    ]
    assert target.partitions["raw.a"] == (("id", "identity"),)
    assert source.tables["raw.a"].num_rows == 3  # the source is never changed


def test_dry_run_counts_without_copying() -> None:
    target = FakeStore()
    report = migrate_tables(
        FakeStore({"raw.a": _rows(2)}), target, source_name="a", target_name="b", dry_run=True
    )
    assert [(t.state, t.source_rows) for t in report.tables] == [("planned", 2)]
    assert target.tables == {}


def test_a_row_mismatch_fails_that_table_and_others_still_run() -> None:
    source = FakeStore({"raw.a": _rows(3), "raw.b": _rows(2)})
    target = FakeStore()
    target.lose_rows = 1

    report = migrate_tables(source, target, source_name="a", target_name="b")

    assert not report.ok
    assert [t.state for t in report.tables] == ["failed", "failed"]
    assert "target has 2 rows, the source 3" in report.tables[0].message


def test_existing_target_rows_need_replace() -> None:
    source = FakeStore({"raw.a": _rows(3)})
    target = FakeStore({"raw.a": _rows(1)})

    refused = migrate_tables(source, target, source_name="a", target_name="b")
    assert refused.tables[0].state == "failed"
    assert "already has rows" in refused.tables[0].message

    replaced = migrate_tables(source, target, source_name="a", target_name="b", replace=True)
    assert replaced.ok and target.tables["raw.a"].num_rows == 3


def test_unknown_tables_and_same_store_are_refused() -> None:
    source = FakeStore({"raw.a": _rows(1)})
    with pytest.raises(PhloConfigError, match="raw.nope"):
        migrate_tables(source, FakeStore(), source_name="a", target_name="b", tables=["raw.nope"])
    with pytest.raises(PhloConfigError, match="same"):
        migrate_tables(source, FakeStore(), source_name="a", target_name="a")


def test_cli_copies_and_reports_json(monkeypatch: pytest.MonkeyPatch) -> None:
    from phlo.cli.main import cli

    stores = {"lake": FakeStore({"raw.a": _rows(4)}), "berg": FakeStore()}
    monkeypatch.setattr(table_migration, "resolve_transfer_store", stores.__getitem__)
    monkeypatch.setattr(table_migration, "selected_table_store_name", lambda: "berg")

    result = CliRunner().invoke(cli, ["migrate", "tables", "--from", "lake", "--json"])

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)["data"]
    assert payload["ok"] and payload["target"] == "berg"
    assert payload["tables"][0]["target_rows"] == 4
    assert stores["berg"].tables["raw.a"].num_rows == 4


def test_cli_exits_nonzero_when_a_table_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    from phlo.cli.main import cli

    target = FakeStore({"raw.a": _rows(1)})
    stores = {"lake": FakeStore({"raw.a": _rows(4)}), "berg": target}
    monkeypatch.setattr(table_migration, "resolve_transfer_store", stores.__getitem__)

    result = CliRunner().invoke(cli, ["migrate", "tables", "--from", "lake", "--to", "berg"])

    assert result.exit_code == 1
    assert "raw.a: FAILED" in result.output
    assert "already has rows" in result.output


# -- Real stores ----------------------------------------------------------------


def _lake(root: Path) -> Any:
    from phlo_ducklake.resource import DuckLakeResource
    from phlo_ducklake.settings import DuckLakeSettings

    root.mkdir(parents=True, exist_ok=True)
    settings = DuckLakeSettings(_project_root=root)
    settings._lake_root = root
    # Reuse one extension download across tests and runs.
    settings.ducklake_extension_directory = str(Path.home() / ".duckdb" / "extensions")
    return DuckLakeResource(settings)


@pytest.fixture
def ducklake(tmp_path: Path) -> Any:
    pytest.importorskip("phlo_ducklake")
    return _lake(tmp_path / "lake")


@pytest.fixture
def iceberg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    pytest.importorskip("phlo_iceberg")
    from phlo_iceberg.resource import IcebergResource
    from pyiceberg.catalog.sql import SqlCatalog

    warehouse = tmp_path / "warehouse"
    warehouse.mkdir()
    catalog = SqlCatalog(
        "migrate", uri=f"sqlite:///{tmp_path / 'iceberg.db'}", warehouse=warehouse.as_uri()
    )
    for module in ("tables", "resource", "catalog"):
        monkeypatch.setattr(f"phlo_iceberg.{module}.get_catalog", lambda ref: catalog)
    yield IcebergResource(ref="main")
    catalog.engine.dispose()


def _events(tmp_path: Path) -> Path:
    from datetime import UTC, datetime

    schema = pa.schema(
        [
            pa.field("event_id", pa.int64(), nullable=False),
            pa.field("kind", pa.string()),
            pa.field("amount", pa.float64()),
            pa.field("at", pa.timestamp("us", tz="UTC"), nullable=False),
        ]
    )
    path = tmp_path / "events.parquet"
    pq.write_table(
        pa.Table.from_pylist(
            [
                {
                    "event_id": i,
                    "kind": "a" if i % 2 else None,
                    "amount": i * 1.5,
                    "at": datetime(2026, 1, 1 + i % 3, tzinfo=UTC),
                }
                for i in range(25)
            ],
            schema=schema,
        ),
        path,
    )
    return path


def test_ducklake_to_iceberg_and_back(ducklake: Any, iceberg: Any, tmp_path: Path) -> None:
    path = _events(tmp_path)
    schema = pq.read_schema(path)
    ducklake.ensure_table(table_name="raw.events", schema=schema, partition_spec=[("at", "day")])
    ducklake.append_parquet(table_name="raw.events", data_path=str(path))

    there = migrate_tables(ducklake, iceberg, source_name="ducklake", target_name="iceberg")

    assert there.ok, there.to_dict()
    assert there.tables[0].target_rows == 25
    table = iceberg.get_catalog().load_table("raw.events")
    assert [str(field.transform) for field in table.spec().fields] == ["day"]
    assert table.schema().find_field("event_id").required
    assert not table.schema().find_field("kind").required

    ducklake_two = _lake(tmp_path / "lake2")
    back = migrate_tables(iceberg, ducklake_two, source_name="iceberg", target_name="ducklake")

    assert back.ok, back.to_dict()
    with ducklake_two.connect(read_only=True) as conn:
        total, nulls = conn.execute(
            f"SELECT sum(amount), count(*) FILTER (WHERE kind IS NULL) "
            f"FROM {ducklake_two.catalog_name}.raw.events"
        ).fetchone()
    assert total == sum(i * 1.5 for i in range(25))
    assert nulls == 13  # even ids


def test_iceberg_replace_overwrites_existing_rows(
    ducklake: Any, iceberg: Any, tmp_path: Path
) -> None:
    path = _events(tmp_path)
    ducklake.ensure_table(table_name="raw.events", schema=pq.read_schema(path))
    ducklake.append_parquet(table_name="raw.events", data_path=str(path))
    assert migrate_tables(ducklake, iceberg, source_name="d", target_name="i").ok

    again = migrate_tables(ducklake, iceberg, source_name="d", target_name="i")
    assert again.tables[0].state == "failed"

    replaced = migrate_tables(ducklake, iceberg, source_name="d", target_name="i", replace=True)
    assert replaced.ok and replaced.tables[0].target_rows == 25


def test_an_empty_ducklake_table_empties_iceberg_on_replace(
    ducklake: Any, iceberg: Any, tmp_path: Path
) -> None:
    path = _events(tmp_path)
    ducklake.ensure_table(table_name="raw.events", schema=pq.read_schema(path))
    ducklake.append_parquet(table_name="raw.events", data_path=str(path))
    assert migrate_tables(ducklake, iceberg, source_name="d", target_name="i").ok

    with ducklake.connect() as conn:
        conn.execute(f"DELETE FROM {ducklake.catalog_name}.raw.events")
    emptied = migrate_tables(ducklake, iceberg, source_name="d", target_name="i", replace=True)

    assert emptied.ok, emptied.to_dict()
    assert emptied.tables[0].target_rows == 0

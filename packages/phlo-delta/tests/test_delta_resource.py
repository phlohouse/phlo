"""Unit tests for DeltaResource table-store interface compatibility.

Delta Lake supports only identity partition transforms and no refs, so
the resource must translate identity specs to partition columns, accept
override_ref="main" for interface parity, and fail fast with
PhloConfigError on anything else.
"""

from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pyarrow as pa
import pytest
from deltalake import write_deltalake
from phlo.capabilities.interfaces import (
    ArrowSchemaTableStore,
    TableStateObserver,
    TableTransferStore,
)
from phlo.exceptions import PhloConfigError

from phlo_delta.resource import DeltaResource


def test_delta_resource_support_is_main_ref_identity_partitioned() -> None:
    support = DeltaResource().support

    assert support.supports_refs is False
    assert support.partition_transforms == frozenset({"identity"})
    assert support.supports_snapshots is True
    assert support.supports_compaction is True
    assert support.supports_vacuum is True


def test_delta_resource_ensure_table_maps_identity_partition_spec() -> None:
    """DeltaResource should translate identity partition specs into Delta columns."""
    resource = DeltaResource()
    schema = pa.schema([pa.field("partition_date", pa.string())])
    mock_table = MagicMock()

    with patch("phlo_delta.resource.ensure_table", return_value=mock_table) as mock_ensure_table:
        result = resource.ensure_table(
            table_name="raw.pokemon_species",
            schema=schema,
            partition_spec=[("partition_date", "identity")],
            override_ref="main",
        )

    mock_ensure_table.assert_called_once_with(
        table_name="raw.pokemon_species",
        schema=schema,
        partition_columns=["partition_date"],
    )
    assert result == mock_table


def test_delta_resource_ensure_table_rejects_transform_partition_spec() -> None:
    """DeltaResource should fail fast on non-identity partition transforms."""
    resource = DeltaResource()
    schema = pa.schema([pa.field("event_time", pa.timestamp("us"))])

    with pytest.raises(PhloConfigError, match="only supports identity partition transforms"):
        resource.ensure_table(
            table_name="raw.events",
            schema=schema,
            partition_spec=[("event_time", "day")],
        )


def test_delta_resource_append_parquet_allows_main_override_ref() -> None:
    """DeltaResource should accept the default main ref for interface compatibility."""
    resource = DeltaResource()

    with patch(
        "phlo_delta.resource.append_to_table", return_value={"rows_inserted": 3, "rows_deleted": 0}
    ) as mock_append:
        result = resource.append_parquet(
            table_name="raw.pokemon_species",
            data_path="/tmp/pokemon.parquet",
            override_ref="main",
        )

    mock_append.assert_called_once_with(
        table_name="raw.pokemon_species",
        data_path="/tmp/pokemon.parquet",
    )
    assert result == {"rows_inserted": 3, "rows_deleted": 0}


def test_delta_resource_merge_parquet_rejects_non_main_override_ref() -> None:
    """DeltaResource should reject branch-like override refs it cannot honor."""
    resource = DeltaResource()

    with pytest.raises(PhloConfigError, match="does not support refs; got override_ref='dev'"):
        resource.merge_parquet(
            table_name="raw.pokemon_species",
            data_path="/tmp/pokemon.parquet",
            unique_key="pokemon_id",
            override_ref="dev",
        )


@pytest.fixture(autouse=True)
def announcements(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Record what the resource tells the query engine, with a clean slate.

    Applies to every test here, so none reaches for whichever query engine
    happens to be installed alongside.
    """
    announce = MagicMock(return_value=True)
    monkeypatch.setattr("phlo_delta.resource.announce_file_table", announce)
    monkeypatch.setattr("phlo_delta.resource._ANNOUNCED", set())
    return announce


def test_delta_resource_announces_a_new_table_to_the_query_engine(
    announcements: MagicMock,
) -> None:
    resource = DeltaResource()
    schema = pa.schema([pa.field("id", pa.int64())])

    with patch("phlo_delta.resource.ensure_table", return_value=MagicMock()):
        resource.ensure_table(table_name="raw.events", schema=schema)

    announcements.assert_called_once_with(
        table_format="delta",
        table_name="raw.events",
        location=resource.table_uri("raw.events"),
    )


def test_delta_resource_announces_each_table_once_per_process(
    announcements: MagicMock,
) -> None:
    resource = DeltaResource()
    schema = pa.schema([pa.field("id", pa.int64())])

    with patch("phlo_delta.resource.ensure_table", return_value=MagicMock()):
        resource.ensure_table(table_name="raw.events", schema=schema)
        resource.ensure_table(table_name="raw.events", schema=schema)
        resource.ensure_table(table_name="raw.orders", schema=schema)

    assert [call.kwargs["table_name"] for call in announcements.call_args_list] == [
        "raw.events",
        "raw.orders",
    ]


def test_delta_resource_retries_an_announcement_that_failed(
    announcements: MagicMock,
) -> None:
    resource = DeltaResource()
    schema = pa.schema([pa.field("id", pa.int64())])
    announcements.side_effect = [RuntimeError("engine unavailable"), True]

    with patch("phlo_delta.resource.ensure_table", return_value=MagicMock()):
        with pytest.raises(RuntimeError, match="engine unavailable"):
            resource.ensure_table(table_name="raw.events", schema=schema)
        resource.ensure_table(table_name="raw.events", schema=schema)

    assert announcements.call_count == 2


def test_delta_resource_asks_again_when_no_engine_took_the_table(
    announcements: MagicMock,
) -> None:
    resource = DeltaResource()
    schema = pa.schema([pa.field("id", pa.int64())])
    announcements.side_effect = [False, True, True]

    with patch("phlo_delta.resource.ensure_table", return_value=MagicMock()):
        resource.ensure_table(table_name="raw.events", schema=schema)
        resource.ensure_table(table_name="raw.events", schema=schema)
        resource.ensure_table(table_name="raw.events", schema=schema)

    assert announcements.call_count == 2


def test_delta_resource_announces_the_same_name_at_another_location(
    announcements: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    resource = DeltaResource()
    schema = pa.schema([pa.field("id", pa.int64())])

    with patch("phlo_delta.resource.ensure_table", return_value=MagicMock()):
        resource.ensure_table(table_name="raw.events", schema=schema)
        monkeypatch.setattr(
            DeltaResource, "table_uri", lambda self, name: f"s3://other-lake/{name}"
        )
        resource.ensure_table(table_name="raw.events", schema=schema)

    assert [call.kwargs["location"] for call in announcements.call_args_list][1] == (
        "s3://other-lake/raw.events"
    )
    assert announcements.call_count == 2


def test_delta_resource_observes_present_and_absent_tables(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "phlo_delta.tables._resolve_table_uri", lambda name: str(tmp_path / name.replace(".", "/"))
    )
    monkeypatch.setattr(
        "phlo_delta.resource.get_settings",
        lambda: SimpleNamespace(get_storage_options=dict),
    )
    resource = DeltaResource()
    assert isinstance(resource, TableStateObserver)
    assert resource.observe_table_state(table_name="raw.events").state == "absent"

    write_deltalake(str(tmp_path / "raw" / "events"), pa.table({"id": [1]}))
    observed = resource.observe_table_state(table_name="raw.events", override_ref="main")
    assert (observed.state, observed.revision) == ("present", "0")
    assert observed.schema_hash


def test_delta_resource_creates_tables_from_an_arrow_schema() -> None:
    schema = pa.schema([("id", pa.string())])

    assert isinstance(DeltaResource(), ArrowSchemaTableStore)
    assert DeltaResource().schema_from_arrow(schema) is schema


def test_the_tables_are_the_folders_with_a_delta_log(tmp_path: Path, monkeypatch) -> None:
    warehouse = tmp_path / "delta"
    settings = SimpleNamespace(delta_warehouse_path=str(warehouse), get_storage_options=dict)
    monkeypatch.setattr("phlo_delta.resource.get_settings", lambda: settings)
    monkeypatch.setattr("phlo_delta.tables.get_settings", lambda: settings)
    resource = DeltaResource()
    assert resource.list_table_names() == []

    rows = pa.table({"day": ["a"], "id": pa.array([1], pa.int64())})
    write_deltalake(str(warehouse / "raw" / "orders"), rows, partition_by=["day"])
    (warehouse / "raw" / "not_a_table").mkdir()

    assert resource.list_table_names() == ["raw.orders"]
    details = resource.describe_table(table_name="raw.orders")
    assert [(column.name, column.type) for column in details.columns] == [
        ("day", "string"),
        ("id", "long"),
    ]
    assert details.partitioning == (("day", "identity"),)
    assert details.snapshot_id == 0


def test_a_table_goes_to_files_and_comes_back_as_it_was(tmp_path: Path, monkeypatch) -> None:
    warehouse = tmp_path / "delta"
    settings = SimpleNamespace(delta_warehouse_path=str(warehouse), get_storage_options=dict)
    monkeypatch.setattr("phlo_delta.resource.get_settings", lambda: settings)
    monkeypatch.setattr("phlo_delta.tables.get_settings", lambda: settings)
    announced: list[str] = []
    monkeypatch.setattr(DeltaResource, "_announce", lambda _self, name: announced.append(name))
    resource = DeltaResource()
    assert isinstance(resource, TableTransferStore)
    uri = str(warehouse / "raw" / "orders")
    price = pa.array([Decimal("1.10"), None], pa.decimal128(10, 2))
    write_deltalake(uri, pa.table({"day": ["a", None], "price": price}), partition_by=["day"])

    export = resource.export_table(table_name="raw.orders", directory=tmp_path / "files")
    write_deltalake(
        uri,
        pa.table({"other": [1, 2, 3]}),
        mode="overwrite",
        schema_mode="overwrite",
        partition_by=[],
    )
    with pytest.raises(PhloConfigError, match="already has 3 rows"):
        resource.import_table(export=export)
    done = resource.import_table(export=export, replace=True)

    assert done == {"rows_inserted": 2, "rows_deleted": 3} and announced == ["raw.orders"]
    back = resource.get_table("raw.orders")
    assert back.to_pyarrow_dataset().to_table().sort_by("day").to_pydict() == {
        "day": ["a", None],
        "price": price.to_pylist(),
    }
    assert (back.metadata().partition_columns, back.version()) == (["day"], 2)
    # An empty table is a table too, and replacing with it empties the one there.
    write_deltalake(
        uri,
        pa.table({"id": pa.array([], pa.int64())}),
        mode="overwrite",
        schema_mode="overwrite",
        partition_by=[],
    )
    empty = resource.export_table(table_name="raw.orders", directory=tmp_path / "empty")
    assert (empty.rows, len(empty.files)) == (0, 1)


@pytest.mark.parametrize(
    ("path", "endpoint", "inside"),
    [
        ("s3://lake/delta", "http://localhost:9000", True),
        ("s3://mine/delta", "https://s3.eu-west-2.amazonaws.com", False),
        ("s3://mine/delta", None, False),
        ("abfss://lake@acme.dfs.core.windows.net/x", None, False),
        (".phlo/delta", None, True),
        ("/srv/delta", None, False),
    ],
)
def test_a_warehouse_elsewhere_is_in_no_backup(
    path: str, endpoint: str | None, inside: bool, monkeypatch
) -> None:
    settings = SimpleNamespace(delta_warehouse_path=path, delta_s3_endpoint=endpoint)
    monkeypatch.setattr("phlo_delta.resource.get_settings", lambda: settings)
    assert DeltaResource().outside_backup() == (None if inside else path)

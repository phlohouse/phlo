"""DUCKLAKE_METADATA_SCHEMA: DuckLake's own tables in their own catalogue schema."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, cast

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from phlo.exceptions import PhloConfigError

from phlo_ducklake import connection
from phlo_ducklake.connection import attach_options_sql, lake_attachment
from phlo_ducklake.resource import DuckLakeResource

if TYPE_CHECKING:
    from pathlib import Path

    from phlo_ducklake.settings import DuckLakeSettings

NOW = datetime(2026, 12, 1, tzinfo=UTC)
SCHEMA = pa.schema(
    [pa.field("id", pa.int64(), nullable=False), pa.field("ts", pa.timestamp("us", tz="UTC"))]
)


@pytest.fixture
def schema_store(lake_settings: DuckLakeSettings) -> DuckLakeResource:
    lake_settings.ducklake_catalog = "duckdb:catalog.duckdb"
    lake_settings.ducklake_metadata_schema = "dl_meta"
    return DuckLakeResource(lake_settings)


def test_unset_keeps_the_default_schema(lake_settings: DuckLakeSettings) -> None:
    assert "metadata_schema" not in lake_attachment(lake_settings).options
    assert lake_settings.metadata_database() == '"__ducklake_metadata_lake"'


def test_attachment_names_the_schema(schema_store: DuckLakeResource) -> None:
    attachment = lake_attachment(schema_store.settings)
    assert attachment.options["metadata_schema"] == "dl_meta"
    assert "METADATA_SCHEMA 'dl_meta'" in attach_options_sql(attachment.options)
    assert schema_store.settings.metadata_database() == '"__ducklake_metadata_lake"."dl_meta"'


def test_postgres_alone_is_the_projects_own_database(
    lake_settings: DuckLakeSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name, value in {
        "POSTGRES_HOST": "127.0.0.1",
        "POSTGRES_PORT": "6543",
        "POSTGRES_USER": "me",
        "POSTGRES_PASSWORD": "p@ss word",
        "POSTGRES_DB": "shop",
    }.items():
        monkeypatch.setenv(name, value)
    lake_settings.ducklake_catalog = "postgres"
    # libpq reads %20 as a space, but + as a plus sign.
    location = "postgresql://me:p%40ss%20word@127.0.0.1:6543/shop"
    assert lake_settings.catalog() == ("postgres", location)
    assert lake_settings.attach_path() == f"ducklake:postgres:{location}"
    assert lake_settings.catalog_has_password()
    # Beside phlo's own tables, so out of their schemas unless told otherwise.
    assert lake_settings.metadata_schema() == "ducklake"
    lake_settings.ducklake_metadata_schema = "dl_meta"
    assert lake_settings.metadata_schema() == "dl_meta"


def test_sqlite_catalogue_refuses_a_schema(lake_settings: DuckLakeSettings) -> None:
    lake_settings.ducklake_metadata_schema = "dl_meta"
    with pytest.raises(PhloConfigError, match="SQLite"):
        lake_attachment(lake_settings)


def test_lake_works_with_its_tables_in_the_schema(
    schema_store: DuckLakeResource, tmp_path: Path
) -> None:
    """Writes, history, partitions and revisions all read DuckLake's tables from the schema."""
    schema_store.ensure_table(
        table_name="raw.events", schema=SCHEMA, partition_spec=[("ts", "day")]
    )
    batch = tmp_path / "a.parquet"
    pq.write_table(pa.table({"id": [1, 2], "ts": [NOW, NOW]}), batch)
    schema_store.merge_parquet(table_name="raw.events", data_path=batch, unique_key="id")

    with schema_store.connect(read_only=True) as conn:
        tables = conn.execute(
            'SELECT count(*) FROM "__ducklake_metadata_lake"."dl_meta".ducklake_table'
        ).fetchall()
        assert tables == [(1,)]
        with pytest.raises(Exception, match="ducklake_table"):
            conn.execute('SELECT 1 FROM "__ducklake_metadata_lake".main.ducklake_table')

    assert schema_store.observe_table_state(table_name="raw.events").state == "present"
    assert len(schema_store.list_snapshots(table_name="raw.events")) == 2
    table = schema_store.get_catalog().load_table("raw.events")
    assert [f.name for f in table.schema().fields] == ["id", "ts"]
    exported = schema_store.export_table(table_name="raw.events", directory=tmp_path / "out")
    assert exported.partition_spec == (("ts", "day"),)


@pytest.mark.parametrize(
    ("catalog", "secret"),
    [
        ("postgres:host=db dbname=lake user=lake password=hunter2", True),
        ("postgres:postgresql://lake:hunter2@db:5432/lake", True),
        ("postgres:host=db dbname=lake user=lake", False),
        ("postgres:postgresql://lake@db:5432/lake", False),
        ("sqlite:catalog.sqlite", False),
    ],
)
def test_a_catalogue_password_marks_the_attach_path_secret(
    lake_settings: DuckLakeSettings, catalog: str, secret: bool
) -> None:
    lake_settings.ducklake_catalog = catalog
    assert lake_attachment(lake_settings).path_is_secret is secret


@pytest.mark.parametrize(
    "catalogue",
    [
        "postgres:postgresql://lake:hunter2@127.0.0.1:1/lake",
        "postgres:host=127.0.0.1 port=1 dbname=lake user=lake password=hunter2",
    ],
)
def test_a_catalogue_that_does_not_answer_does_not_show_its_password(
    lake_settings: DuckLakeSettings, monkeypatch: pytest.MonkeyPatch, catalogue: str
) -> None:
    class Refused:
        def execute(self, statement: str) -> None:
            raise duckdb.IOException(f"Unable to connect: {statement}")

    monkeypatch.setattr(connection, "load_extensions", lambda *_args: None)
    lake_settings.ducklake_catalog = catalogue
    with pytest.raises(duckdb.IOException, match="127.0.0.1") as caught:
        connection.attach(
            cast("duckdb.DuckDBPyConnection", Refused()), lake_attachment(lake_settings)
        )
    assert "hunter2" not in str(caught.value)

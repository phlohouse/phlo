"""Postgres table export destination against a real Postgres server."""

from __future__ import annotations

import datetime
from typing import TYPE_CHECKING

import psycopg2
import pyarrow as pa
import pyarrow.csv as pa_csv
import pyarrow.parquet as pq
import pytest
from phlo.capabilities.export_destinations import (
    DeliveryFile,
    ExportDelivery,
    ExportDeliveryError,
    ExportTarget,
)
from testcontainers.community.postgres import PostgresContainer

from phlo_postgres.export_destination import PostgresTableDestination

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

pytestmark = pytest.mark.integration

PASSWORD = "test"


@pytest.fixture(scope="module")
def server() -> Iterator[str]:
    # In memory: these tests wait on short timeouts, which a slow disk would use up.
    with PostgresContainer("postgres:18-alpine", password=PASSWORD).with_tmpfs_mount(
        "/var/lib/postgresql"
    ) as postgres:
        yield postgres.get_connection_url(driver=None)


@pytest.fixture
def dsn(server: str, request: pytest.FixtureRequest) -> str:
    """A fresh database per test on the shared server."""
    name = "t_" + request.node.name.lower().replace("[", "_").replace("]", "")[:50]
    admin = psycopg2.connect(server)
    admin.autocommit = True
    with admin.cursor() as cursor:
        cursor.execute(f'DROP DATABASE IF EXISTS "{name}"')
        cursor.execute(f'CREATE DATABASE "{name}"')
    admin.close()
    return server.rsplit("/", 1)[0] + "/" + name


def _target(dsn: str, **options: object) -> ExportTarget:
    # The URL carries no password: it comes from the password setting.
    user_host, database = dsn.split("://", 1)[1].rsplit("/", 1)
    user = user_host.split(":", 1)[0]
    host = user_host.split("@", 1)[1]
    return ExportTarget(
        "warehouse",
        f"postgres://{user}@{host}/{database}",
        options={"password": PASSWORD, **options},
    )


def _delivery(tmp_path: Path, run_id: str, tables: dict[str, pa.Table]) -> ExportDelivery:
    files = []
    for name, table in tables.items():
        if name.endswith("_csv"):
            path = tmp_path / f"{run_id}-{name}.csv"
            pa_csv.write_csv(table, path)
        else:
            path = tmp_path / f"{run_id}-{name}.parquet"
            pq.write_table(table, path)
        files.append(DeliveryFile(name, f"{name}{path.suffix}", path, path.stat().st_size, "x"))
    notes = tmp_path / f"{run_id}-notes.json"
    notes.write_text("{}")
    files.append(DeliveryFile("notes", "notes.json", notes, 2, "x"))
    manifest = {"run_id": run_id, "files": [item.path for item in files]}
    return ExportDelivery("survey", run_id, run_id, tuple(files), manifest)


def _rows(dsn: str, query: str) -> list[tuple]:
    with psycopg2.connect(dsn) as connection, connection.cursor() as cursor:
        cursor.execute(query)
        return cursor.fetchall()


STARS = pa.table(
    {
        "id": pa.array([1, 2, 3], pa.int64()),
        "name": pa.array(["", None, 'say "hi"'], pa.string()),
        "blob": pa.array([b"\x00\x01", None, b"z"], pa.binary()),
        "tags": pa.array([["a"], None, []], pa.list_(pa.string())),
        "band": pa.array(["u", "g", "u"]).dictionary_encode(),
        "seen": pa.array([datetime.date(2026, 1, 1)] * 3, pa.date32()),
    }
)


def test_probe_logs_in_and_refuses_a_wrong_password(dsn: str) -> None:
    destination = PostgresTableDestination()
    assert destination.probe(_target(dsn)).startswith("logged in as test; PostgreSQL 18")
    with pytest.raises(ExportDeliveryError, match="cannot connect") as caught:
        destination.probe(_target(dsn, password="wrong"))
    assert "wrong" not in str(caught.value)


def test_deliver_loads_tables_once_then_replaces_and_appends(dsn: str, tmp_path: Path) -> None:
    destination = PostgresTableDestination()
    target = _target(dsn, schema="client", tables={"survey.stars": "reporting.stars"})
    first = _delivery(tmp_path, "r1", {"stars": STARS, "counts_csv": pa.table({"n": [1, 2]})})

    receipt = destination.deliver(target, first)
    assert receipt.items == ("reporting.stars (3 rows)", "client.survey_counts_csv (2 rows)")
    assert receipt.skipped == ("notes",)
    assert _rows(dsn, "SELECT id, name, encode(blob, 'hex'), tags, band FROM reporting.stars") == [
        (1, "", "0001", '["a"]', "u"),
        (2, None, None, None, "g"),
        (3, 'say "hi"', "7a", "[]", "u"),
    ]

    again = destination.deliver(target, first)
    assert again.already_delivered
    assert again.items == ("reporting.stars", "client.survey_counts_csv")

    # Same columns: rows are swapped and the table (with its grants and views) kept.
    with psycopg2.connect(dsn) as connection, connection.cursor() as cursor:
        cursor.execute("CREATE VIEW reporting.star_names AS SELECT name FROM reporting.stars")
    second = _delivery(
        tmp_path, "r2", {"stars": STARS.slice(0, 1), "counts_csv": pa.table({"n": [5]})}
    )
    destination.deliver(target, second)
    assert _rows(dsn, "SELECT count(*) FROM reporting.star_names") == [(1,)]

    # New columns: the table is rebuilt.
    third = _delivery(tmp_path, "r3", {"stars": STARS, "counts_csv": pa.table({"m": ["x"]})})
    destination.deliver(target, third)
    assert _rows(dsn, "SELECT m FROM client.survey_counts_csv") == [("x",)]

    appending = _target(dsn, schema="client", mode="append")
    destination.deliver(
        appending, _delivery(tmp_path, "r4", {"counts_csv": pa.table({"m": ["y"]})})
    )
    assert _rows(dsn, "SELECT m FROM client.survey_counts_csv ORDER BY m") == [("x",), ("y",)]
    assert _rows(dsn, "SELECT run_id FROM client.phlo_export_deliveries ORDER BY run_id") == [
        ("r1",),
        ("r2",),
        ("r3",),
        ("r4",),
    ]


def test_a_failed_load_changes_nothing(dsn: str, tmp_path: Path) -> None:
    with psycopg2.connect(dsn) as connection, connection.cursor() as cursor:
        cursor.execute("CREATE VIEW public.survey_stars AS SELECT 1 AS id")
    destination = PostgresTableDestination()
    with pytest.raises(ExportDeliveryError, match="load failed"):
        destination.deliver(_target(dsn), _delivery(tmp_path, "r1", {"stars": STARS}))
    assert _rows(dsn, "SELECT to_regclass('public.phlo_export_deliveries')") == [(None,)]


def test_the_record_of_deliveries_can_stay_away_from_the_tables(dsn: str, tmp_path: Path) -> None:
    target = _target(dsn, schema="marts", ledger_schema="phlo")
    PostgresTableDestination().deliver(target, _delivery(tmp_path, "r1", {"stars": STARS}))

    tables = "SELECT schemaname, tablename FROM pg_tables WHERE schemaname IN ('marts', 'phlo')"
    assert sorted(_rows(dsn, tables)) == [
        ("marts", "survey_stars"),
        ("phlo", "phlo_export_deliveries"),
    ]


def test_probe_checks_the_schema_of_the_record_too(dsn: str) -> None:
    with psycopg2.connect(dsn) as connection, connection.cursor() as cursor:
        cursor.execute(
            "DROP ROLE IF EXISTS loader; CREATE ROLE loader LOGIN PASSWORD 'test';"
            "CREATE SCHEMA marts; CREATE SCHEMA phlo; GRANT CREATE, USAGE ON SCHEMA marts TO loader;"
        )
    loader = _target(dsn.replace("://test:", "://loader:"), schema="marts")
    PostgresTableDestination().probe(loader)
    with pytest.raises(ExportDeliveryError, match="cannot create tables in schema phlo"):
        PostgresTableDestination().probe(
            _target(dsn.replace("://test:", "://loader:"), schema="marts", ledger_schema="phlo")
        )

"""One live round trip for every warehouse: read with Sling and dlt, deliver an export back.

Each warehouse package's live test describes its warehouse as a
:class:`WarehouseCase` and subclasses :class:`WarehouseRoundTrip`, which then
proves in a fresh lakehouse, with the warehouse named once under
``connections:`` in ``phlo.yaml`` and its credential kept as a project secret:

- ``phlo connections list`` and ``phlo connections test`` see the connection;
- a ``@phlo.ingest.sling`` asset copies a warehouse table into the lakehouse;
- a ``@phlo.ingest.dlt`` asset reads the same table through
  ``phlo.connections.sqlalchemy_engine``;
- an ``@phlo.export`` delivers its outputs into warehouse tables, and
  delivering the same run again changes nothing;
- ``phlo sling run`` copies a table from one schema of the warehouse to
  another through the named connection (in the Dagster container, since the
  emulated warehouse answers only on the stack's network).

Warehouse SQL runs inside the Dagster container, through the same
connection, so the test needs no driver on the host.
"""

from __future__ import annotations

import json
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, ClassVar

from phlo_testing.live import LiveProject, live_project
from phlo_testing.warehouse_emulators import warehouse_emulators

if TYPE_CHECKING:
    from collections.abc import Generator, Mapping, Sequence

CONNECTION = "warehouse"
DESTINATION = "client_warehouse"
#: The warehouse's tables the test reads, and the schema exports land in.
SOURCE_SCHEMA = "shop"
EXPORT_SCHEMA = "client"
ORDERS = [(1, "ada", 12.5), (2, "grace", 7.25), (3, "linus", 30.0)]


@dataclass(frozen=True)
class WarehouseCase:
    """How one warehouse is named in ``phlo.yaml`` and spoken to in SQL."""

    kind: str
    package: str
    connection: Mapping[str, Any]
    secrets: Mapping[str, str]
    #: SQL type names for an integer, a string and a float column.
    types: tuple[str, str, str]
    #: Statements run before the source table is created (schemas, databases).
    prepare: Sequence[str] = ()
    #: How the warehouse returns unquoted identifiers (Snowflake folds to upper case).
    upper_identifiers: bool = False
    bigquery_datasets: Sequence[str] = field(default_factory=tuple)


SLING_ASSET = f'''"""Copy the warehouse's orders into the lakehouse."""

import phlo


@phlo.ingest.sling(
    stream_name="{SOURCE_SCHEMA}.orders",
    table_name="warehouse_orders",
    source_conn="{CONNECTION}",
    group="warehouse",
    mode="full-refresh",
    primary_key="id",
)
def warehouse_orders(context):
    return None
'''

DLT_ASSET = f'''"""Read the warehouse's orders with dlt through the named connection."""

import pandera.pandas as pa
import phlo
from dlt.sources.sql_database import sql_table
from phlo.connections import sqlalchemy_engine


class OrderSchema(pa.DataFrameModel):
    """One order, as the warehouse holds it."""

    id: int
    customer: str
    amount: float


@phlo.ingest.dlt(
    table_name="warehouse_orders_dlt",
    unique_key="id",
    group="warehouse",
    validation_schema=OrderSchema,
    partitioned=False,
)
def warehouse_orders_dlt():
    return sql_table(
        credentials=sqlalchemy_engine("{CONNECTION}"),
        schema="{SOURCE_SCHEMA}",
        table="orders",
        backend="pyarrow",
        # The validation schema owns column types; reflected ones would turn
        # Snowflake's integers (NUMBER(38,0)) into decimals.
        reflection_level="minimal",
    )
'''

EXPORT_ASSET = f'''"""Monthly orders summary delivered into the client's warehouse."""

import phlo
from phlo.exports import ExportContext


@phlo.export(
    name="monthly_orders",
    destination=".phlo/exports",
    outputs={{"summary": "summary.parquet", "lines": "lines.csv"}},
    deliver_to=["{DESTINATION}"],
)
def monthly_orders(context: ExportContext) -> None:
    """Totals per customer, and the order lines as CSV."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    pq.write_table(
        pa.table({{"customer": ["ada", "grace"], "total": [12.5, 7.25]}}),
        context.staging_dir / "summary.parquet",
    )
    (context.staging_dir / "lines.csv").write_text(
        "order_id,customer\\n1,ada\\n2,grace\\n3,linus\\n", encoding="utf-8"
    )
'''

QUERY_SCRIPT = """
import json, sys
from sqlalchemy import text
from phlo.connections import sqlalchemy_engine

with sqlalchemy_engine(sys.argv[1]).begin() as connection:
    rows = []
    for statement in json.loads(sys.argv[2]):
        result = connection.execute(text(statement))
        rows = [list(row) for row in result] if result.returns_rows else []
print(json.dumps(rows, default=str))
"""


def warehouse_sql(project: LiveProject, *statements: str) -> list[list[Any]]:
    """Run statements in the warehouse from the Dagster container; return the last one's rows."""
    result = project.exec(
        "dagster",
        "python",
        "-c",
        QUERY_SCRIPT,
        CONNECTION,
        json.dumps(list(statements)),
        timeout=300,
    )
    return json.loads(result.stdout.strip().splitlines()[-1])


@contextmanager
def warehouse_project(case: WarehouseCase) -> Generator[LiveProject]:
    """A started TLS project with the warehouse emulator, its connection and seeded orders."""

    def configure(config: dict[str, Any]) -> None:
        config["connections"] = {CONNECTION: dict(case.connection)}
        config["exports"] = {
            "destinations": {
                DESTINATION: {
                    "to": f"connection://{CONNECTION}/{EXPORT_SCHEMA}",
                    "tables": {"lines": f"{EXPORT_SCHEMA}.order_lines"},
                }
            }
        }

    with live_project(
        f"warehouse-{case.kind}",
        dev=True,
        init_args=["--tls"],
        configure=configure,
        packages=[case.package, "phlo-sling"],
    ) as project:
        for name, value in case.secrets.items():
            project.phlo("secrets", "set", name, "--stdin", stdin=f"{value}\n")
        project.write("domains/warehouse_orders/ingest/warehouse_orders.py", SLING_ASSET)
        project.write("domains/warehouse_orders_dlt/ingest/warehouse_orders_dlt.py", DLT_ASSET)
        project.write("domains/shared/exports/monthly_orders.py", EXPORT_ASSET)
        project.start(ready_timeout=900)
        with warehouse_emulators(project, [case.kind], bigquery_datasets=case.bigquery_datasets):
            integer, string, number = case.types
            values = ", ".join(f"({i}, '{name}', {amount})" for i, name, amount in ORDERS)
            warehouse_sql(
                project,
                *case.prepare,
                f"CREATE TABLE {SOURCE_SCHEMA}.orders "
                f"(id {integer}, customer {string}, amount {number})",
                f"INSERT INTO {SOURCE_SCHEMA}.orders (id, customer, amount) VALUES {values}",
            )
            yield project


def _lakehouse(project: LiveProject, sql: str) -> list[str]:
    result = project.phlo("trino", "--", "--execute", sql, timeout=300)
    return [line.strip().strip('"') for line in result.stdout.strip().splitlines()]


class WarehouseRoundTrip:
    """The round trip; a subclass sets :attr:`case` and supplies a ``project`` fixture."""

    case: ClassVar[WarehouseCase]

    def _name(self, identifier: str) -> str:
        return identifier.upper() if self.case.upper_identifiers else identifier

    def test_connection_is_listed_and_reachable(self, project: LiveProject) -> None:
        listing = project.phlo_json("connections", "list")
        rows = {row["name"]: row for row in listing["connections"]}
        assert rows[CONNECTION]["type"] == self.case.kind
        assert "reachable" in project.phlo("connections", "test", CONNECTION).stdout
        assert "reachable" in project.phlo("exports", "test", DESTINATION).stdout

    def test_sling_copies_the_table_into_the_lakehouse(self, project: LiveProject) -> None:
        project.phlo("run", "--select", "sling_warehouse_orders", timeout=900)
        assert _lakehouse(
            project, "select customer from iceberg.raw.warehouse_orders order by id"
        ) == [name for _, name, _ in ORDERS]

    def test_dlt_reads_the_table_through_the_connection(self, project: LiveProject) -> None:
        project.phlo("run", "--select", "dlt_warehouse_orders_dlt", timeout=900)
        cents = _lakehouse(
            project,
            "select cast(sum(amount) * 100 as bigint) from iceberg.raw.warehouse_orders_dlt",
        )
        assert cents == [str(round(sum(amount for *_, amount in ORDERS) * 100))]

    def test_export_lands_in_warehouse_tables(self, project: LiveProject) -> None:
        project.phlo("run", "--select", "monthly_orders", timeout=900)
        summary = self._name("monthly_orders_summary")
        assert warehouse_sql(
            project, f"SELECT customer, total FROM {EXPORT_SCHEMA}.{summary} ORDER BY customer"
        ) == [["ada", 12.5], ["grace", 7.25]]
        lines = warehouse_sql(project, f"SELECT COUNT(*) FROM {EXPORT_SCHEMA}.order_lines")
        assert lines == [[3]]

    def test_delivering_the_run_again_changes_nothing(self, project: LiveProject) -> None:
        project.phlo("run", "--select", "monthly_orders", timeout=900)
        result = project.phlo_json("exports", "deliver", "monthly_orders")
        assert [row["destination"] for row in result["deliveries"]] == [DESTINATION]
        lines = warehouse_sql(project, f"SELECT COUNT(*) FROM {EXPORT_SCHEMA}.order_lines")
        assert lines == [[3]]

    def test_sling_run_copies_within_the_warehouse(self, project: LiveProject) -> None:
        # The warehouse answers only on the stack's network, so this runs
        # where pipelines run.
        result = project.exec(
            "dagster",
            "phlo",
            "sling",
            "run",
            "--source",
            CONNECTION,
            "--stream",
            f"{SOURCE_SCHEMA}.orders",
            "--target",
            CONNECTION,
            "--object",
            f"{EXPORT_SCHEMA}.orders_copy",
            "--mode",
            "full-refresh",
            timeout=600,
        )
        assert "execution succeeded" in result.stdout + result.stderr
        copied = self._name("orders_copy")
        assert warehouse_sql(project, f"SELECT COUNT(*) FROM {EXPORT_SCHEMA}.{copied}") == [[3]]


__all__ = [
    "CONNECTION",
    "DESTINATION",
    "EXPORT_SCHEMA",
    "ORDERS",
    "SOURCE_SCHEMA",
    "WarehouseCase",
    "WarehouseRoundTrip",
    "warehouse_project",
    "warehouse_sql",
]

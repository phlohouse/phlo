"""``postgresql://`` export destination: load an export's CSV and Parquet outputs into tables.

URL: ``postgresql://user@host:5432/database`` (libpq query keys such as
``?sslmode=require`` pass through). Settings (values may be ``${NAME}``
project secrets):

* ``password``: the login's password (or put ``${NAME}`` in the URL).
* ``schema``: where the tables go; default ``public``. Created when missing.
* ``ledger_schema``: where Phlo's own table of deliveries goes; default the
  same schema. The project's own database keeps it away from the served tables.
* ``tables``: rename outputs, ``{<output>: <table or schema.table>}``; by
  default each CSV or Parquet output loads into ``<export>_<output>``.
* ``mode``: ``replace`` (default) swaps each table's rows for the run's;
  ``append`` adds the run's rows.

One transaction loads every table and records the run in
``phlo_export_deliveries``, so a receiver sees all of a run or none
of it, and delivering the same run again changes nothing.
"""

from __future__ import annotations

import hashlib
import io
import json
from typing import Any
from urllib.parse import urlsplit

from phlo.capabilities.export_destinations import (
    DeliveryReceipt,
    ExportDelivery,
    ExportDeliveryError,
    ExportTarget,
    check_table_options,
    json_nested_columns,
    read_arrow,
    split_table,
    table_loads,
)

_SETTINGS = ("password", "schema", "ledger_schema")
_LEDGER = "phlo_export_deliveries"
_TIMEOUT_SECONDS = 30


def _postgres_type(data_type: Any) -> str:
    import pyarrow as pa

    types = pa.types
    if types.is_dictionary(data_type):
        return _postgres_type(data_type.value_type)
    simple = [
        (types.is_boolean, "boolean"),
        (types.is_int8, "smallint"),
        (types.is_int16, "smallint"),
        (types.is_uint8, "smallint"),
        (types.is_int32, "integer"),
        (types.is_uint16, "integer"),
        (types.is_int64, "bigint"),
        (types.is_uint32, "bigint"),
        (types.is_uint64, "numeric(20, 0)"),
        (types.is_float16, "real"),
        (types.is_float32, "real"),
        (types.is_float64, "double precision"),
        (types.is_date, "date"),
        (types.is_time, "time"),
        (types.is_binary, "bytea"),
        (types.is_large_binary, "bytea"),
        (types.is_fixed_size_binary, "bytea"),
    ]
    for check, name in simple:
        if check(data_type):
            return name
    if types.is_timestamp(data_type):
        return "timestamptz" if data_type.tz else "timestamp"
    if types.is_decimal(data_type):
        return f"numeric({data_type.precision}, {data_type.scale})"
    return "text"


def _copy_ready(table: Any) -> Any:
    """Columns as text the COPY CSV reader takes: bytea as \\x hex, durations as text."""
    import pyarrow as pa

    table = json_nested_columns(table)
    for index, column_field in enumerate(table.schema):
        data_type = column_field.type
        if pa.types.is_dictionary(data_type):
            table = table.set_column(
                index, column_field.name, table.column(index).cast(data_type.value_type)
            )
            data_type = data_type.value_type
        if (
            pa.types.is_binary(data_type)
            or pa.types.is_large_binary(data_type)
            or pa.types.is_fixed_size_binary(data_type)
        ):
            values = [
                None if value is None else "\\x" + value.hex()
                for value in table.column(index).to_pylist()
            ]
            table = table.set_column(index, column_field.name, pa.array(values, pa.string()))
        elif pa.types.is_duration(data_type) or pa.types.is_null(data_type):
            table = table.set_column(
                index, column_field.name, table.column(index).cast(pa.string())
            )
    return table


def _csv_bytes(table: Any) -> bytes:
    import pyarrow.csv as pa_csv

    buffer = io.BytesIO()
    # Quote every value and leave nulls bare: COPY reads a bare empty field as
    # NULL and a quoted one as an empty string.
    pa_csv.write_csv(
        table, buffer, pa_csv.WriteOptions(include_header=False, quoting_style="all_valid")
    )
    return buffer.getvalue()


def _connect(target: ExportTarget) -> Any:
    import psycopg2

    password = target.options.get("password")
    try:
        return psycopg2.connect(
            _dsn(target.url),
            password=password or None,
            connect_timeout=_TIMEOUT_SECONDS,
            application_name="phlo-export",
        )
    except psycopg2.Error as exc:
        raise ExportDeliveryError(f"cannot connect ({_first_line(exc)})") from None


def _dsn(url: str) -> str:
    return "postgresql" + url[url.index(":") :] if url.lower().startswith("postgres:") else url


def _first_line(exc: Exception) -> str:
    text = str(getattr(exc, "pgerror", None) or exc).strip().splitlines()
    return text[0] if text else type(exc).__name__


def _schema(target: ExportTarget) -> str:
    return str(target.options.get("schema") or "public")


def _ledger_schema(target: ExportTarget) -> str:
    return str(target.options.get("ledger_schema") or _schema(target))


_REGCLASS = "to_regclass(quote_ident(%s) || '.' || quote_ident(%s))"


def _columns(cursor: Any, schema: str, table: str) -> list[tuple[str, str]]:
    cursor.execute(
        "SELECT a.attname, format_type(a.atttypid, a.atttypmod) FROM pg_attribute a"
        f" WHERE a.attrelid = {_REGCLASS} AND a.attnum > 0 AND NOT a.attisdropped"
        " ORDER BY a.attnum",
        (schema, table),
    )
    return [tuple(row) for row in cursor.fetchall()]


def _load(cursor: Any, schema: str, table: str, data: Any, mode: str) -> int:
    from psycopg2 import sql

    staging = f"{table[:40]}__phlo_{hashlib.sha256(table.encode()).hexdigest()[:8]}"
    columns = sql.SQL(", ").join(
        sql.SQL("{} {}").format(sql.Identifier(item.name), sql.SQL(_postgres_type(item.type)))
        for item in data.schema
    )
    target = sql.Identifier(schema, table)
    staged = sql.Identifier(schema, staging)
    cursor.execute(sql.SQL("DROP TABLE IF EXISTS {}").format(staged))
    cursor.execute(sql.SQL("CREATE TABLE {} ({})").format(staged, columns))
    cursor.copy_expert(
        sql.SQL("COPY {} FROM STDIN WITH (FORMAT csv)").format(staged).as_string(cursor),
        io.BytesIO(_csv_bytes(_copy_ready(data))),
    )
    cursor.execute(f"SELECT {_REGCLASS}", (schema, table))
    exists = cursor.fetchone()[0] is not None
    if exists and (
        mode == "append" or _columns(cursor, schema, table) == _columns(cursor, schema, staging)
    ):
        # Keep the table (its grants and the views on it) and swap or add rows.
        if mode == "replace":
            cursor.execute(sql.SQL("DELETE FROM {}").format(target))
        names = sql.SQL(", ").join(sql.Identifier(item.name) for item in data.schema)
        cursor.execute(
            sql.SQL("INSERT INTO {} ({}) SELECT {} FROM {}").format(target, names, names, staged)
        )
        cursor.execute(sql.SQL("DROP TABLE {}").format(staged))
    else:
        cursor.execute(sql.SQL("DROP TABLE IF EXISTS {}").format(target))
        cursor.execute(sql.SQL("ALTER TABLE {} RENAME TO {}").format(staged, sql.Identifier(table)))
    return data.num_rows


class PostgresTableDestination:
    """Loads export outputs into tables of a Postgres database named by a URL."""

    loads_tables = True

    def match(self, url: str) -> int:
        return 10 if url.lower().startswith(("postgresql://", "postgres://")) else 0

    def check(self, target: ExportTarget) -> None:
        check_table_options(target, _SETTINGS)
        parts = urlsplit(target.url)
        if not parts.hostname or parts.path.strip("/") == "":
            raise ValueError("the URL must be postgresql://user@host[:port]/database")
        for setting in ("schema", "ledger_schema"):
            schema = target.options.get(setting)
            if schema is not None and (not isinstance(schema, str) or not schema):
                raise ValueError(f"{setting} must be a schema name")

    def probe(self, target: ExportTarget) -> str:
        connection = _connect(target)
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT current_user, version()")
                user, version = cursor.fetchone()
                # An existing schema needs its own privilege; a missing one is created.
                cursor.execute(
                    "SELECT name FROM unnest(%s) AS wanted(name)"
                    " LEFT JOIN pg_namespace ON nspname = name"
                    " WHERE NOT CASE WHEN nspname IS NULL"
                    " THEN has_database_privilege(current_database(), 'CREATE')"
                    " ELSE has_schema_privilege(oid, 'CREATE') END",
                    ([_schema(target), _ledger_schema(target)],),
                )
                refused = cursor.fetchone()
        finally:
            connection.rollback()
            connection.close()
        if refused:
            raise ExportDeliveryError(f"{user} cannot create tables in schema {refused[0]}")
        return f"logged in as {user}; {version.split(',')[0]}"

    def deliver(self, target: ExportTarget, delivery: ExportDelivery) -> DeliveryReceipt:
        import psycopg2
        from psycopg2 import sql

        mode = check_table_options(target, _SETTINGS)
        loads, skipped = table_loads(target, delivery)
        default_schema = _schema(target)
        checksum = hashlib.sha256(delivery.manifest_bytes()).hexdigest()
        connection = _connect(target)
        try:
            with connection, connection.cursor() as cursor:
                ledger_schema = _ledger_schema(target)
                for schema in dict.fromkeys((default_schema, ledger_schema)):
                    cursor.execute(
                        sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(sql.Identifier(schema))
                    )
                ledger = sql.Identifier(ledger_schema, _LEDGER)
                cursor.execute(
                    sql.SQL(
                        "CREATE TABLE IF NOT EXISTS {} (export_name text NOT NULL, run_id text NOT NULL,"
                        " manifest_sha256 text NOT NULL, tables jsonb NOT NULL,"
                        " delivered_at timestamptz NOT NULL DEFAULT now(),"
                        " PRIMARY KEY (export_name, run_id))"
                    ).format(ledger)
                )
                # One delivery of an export at a time; others wait for this one.
                cursor.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                    (f"phlo-export:{default_schema}:{delivery.export}",),
                )
                cursor.execute(
                    sql.SQL(
                        "SELECT manifest_sha256 FROM {} WHERE export_name = %s AND run_id = %s"
                    ).format(ledger),
                    (delivery.export, delivery.run_id),
                )
                row = cursor.fetchone()
                tables = [split_table(name, default_schema) for _, name in loads]
                shown = tuple(f"{schema}.{table}" for schema, table in tables)
                if row is not None and row[0] == checksum:
                    return DeliveryReceipt(
                        location=_location(target, default_schema),
                        items=shown,
                        skipped=tuple(skipped),
                        already_delivered=True,
                    )
                counts: dict[str, int] = {}
                for (item, _), (schema, table) in zip(loads, tables, strict=True):
                    cursor.execute(
                        sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(sql.Identifier(schema))
                    )
                    counts[f"{schema}.{table}"] = _load(
                        cursor, schema, table, read_arrow(item.source), mode
                    )
                cursor.execute(
                    sql.SQL(
                        "INSERT INTO {} (export_name, run_id, manifest_sha256, tables)"
                        " VALUES (%s, %s, %s, %s) ON CONFLICT (export_name, run_id) DO UPDATE"
                        " SET manifest_sha256 = EXCLUDED.manifest_sha256,"
                        " tables = EXCLUDED.tables, delivered_at = now()"
                    ).format(ledger),
                    (delivery.export, delivery.run_id, checksum, json.dumps(counts)),
                )
        except psycopg2.Error as exc:
            raise ExportDeliveryError(f"load failed ({_first_line(exc)})") from None
        finally:
            connection.close()
        return DeliveryReceipt(
            location=_location(target, default_schema),
            items=tuple(f"{name} ({rows} rows)" for name, rows in counts.items()),
            skipped=tuple(skipped),
        )


def _location(target: ExportTarget, schema: str) -> str:
    parts = urlsplit(target.url)
    port = f":{parts.port}" if parts.port else ""
    return f"postgresql://{parts.hostname}{port}{parts.path}?schema={schema}"

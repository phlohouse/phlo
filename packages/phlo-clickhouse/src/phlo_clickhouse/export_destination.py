"""``clickhouse://`` export destination: load an export's CSV and Parquet outputs into tables.

URL: ``clickhouse://user@host:8123/database`` over HTTP, or
``clickhouses://user@host:8443/database`` over HTTPS. Settings (values may be
``${NAME}`` project secrets):

* ``password``: the login's password.
* ``tables``: rename outputs, ``{<output>: <table or database.table>}``; by
  default each CSV or Parquet output loads into ``<export>_<output>``.
* ``mode``: ``replace`` (default) swaps each table for the run's rows in one
  atomic ``EXCHANGE TABLES``; ``append`` adds the run's rows.

Each run is recorded in ``<database>.phlo_export_deliveries``; delivering the
same run again changes nothing. ClickHouse has no multi-table transaction, so
each table is swapped on its own.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any
from urllib.parse import unquote, urlsplit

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

_SETTINGS = ("password",)
_LEDGER = "phlo_export_deliveries"
_TIMEOUT_SECONDS = 30


def _clickhouse_type(data_type: Any) -> str:
    import pyarrow as pa

    types = pa.types
    if types.is_dictionary(data_type):
        return _clickhouse_type(data_type.value_type)
    simple = [
        (types.is_boolean, "Bool"),
        (types.is_int8, "Int8"),
        (types.is_int16, "Int16"),
        (types.is_int32, "Int32"),
        (types.is_int64, "Int64"),
        (types.is_uint8, "UInt8"),
        (types.is_uint16, "UInt16"),
        (types.is_uint32, "UInt32"),
        (types.is_uint64, "UInt64"),
        (types.is_float16, "Float32"),
        (types.is_float32, "Float32"),
        (types.is_float64, "Float64"),
        (types.is_date, "Date32"),
    ]
    for check, name in simple:
        if check(data_type):
            return name
    if types.is_timestamp(data_type):
        return f"DateTime64(6, '{_zone(data_type.tz)}')" if data_type.tz else "DateTime64(6)"
    if types.is_decimal(data_type):
        return f"Decimal({data_type.precision}, {data_type.scale})"
    return "String"


def _zone(name: str) -> str:
    """The time zone as ClickHouse knows it: it has no offsets such as ``+00:00``.

    The column stores the moment in any case; its zone only says how it is shown.
    """
    return "UTC" if name[0] in "+-" else name


def _insert_ready(table: Any) -> Any:
    """Columns ClickHouse's Arrow reader takes as they are declared."""
    import pyarrow as pa

    table = json_nested_columns(table)
    for index, column_field in enumerate(table.schema):
        data_type = column_field.type
        if pa.types.is_dictionary(data_type):
            data_type = data_type.value_type
            table = table.set_column(index, column_field.name, table.column(index).cast(data_type))
        if pa.types.is_float16(data_type):
            table = table.set_column(
                index, column_field.name, table.column(index).cast(pa.float32())
            )
        elif _clickhouse_type(data_type) == "String" and not (
            pa.types.is_string(data_type)
            or pa.types.is_large_string(data_type)
            or pa.types.is_binary(data_type)
            or pa.types.is_large_binary(data_type)
        ):
            table = table.set_column(
                index, column_field.name, table.column(index).cast(pa.string())
            )
        elif pa.types.is_timestamp(data_type) and data_type.unit != "us":
            table = table.set_column(
                index,
                column_field.name,
                table.column(index).cast(pa.timestamp("us", data_type.tz), safe=False),
            )
    return table


def _quote(name: str) -> str:
    return "`" + name.replace("\\", "\\\\").replace("`", "\\`") + "`"


def _database(target: ExportTarget) -> str:
    return unquote(urlsplit(target.url).path.strip("/")) or "default"


def _client(target: ExportTarget) -> Any:
    import clickhouse_connect

    parts = urlsplit(target.url)
    secure = parts.scheme.lower() == "clickhouses"
    try:
        return clickhouse_connect.get_client(
            host=parts.hostname,
            port=parts.port or (8443 if secure else 8123),
            username=unquote(parts.username or "default"),
            password=str(target.options.get("password") or ""),
            database=_database(target),
            secure=secure,
            connect_timeout=_TIMEOUT_SECONDS,
            send_receive_timeout=300,
        )
    except Exception as exc:  # noqa: BLE001  # reason: the driver raises many types; none may echo the password
        raise ExportDeliveryError(f"cannot connect ({_first_line(exc)})") from None


def _first_line(exc: Exception) -> str:
    text = str(exc).strip().splitlines()
    return (text[0][:200] if text else "") or type(exc).__name__


def _load(client: Any, database: str, table: str, data: Any, mode: str) -> int:
    data = _insert_ready(data)
    target = f"{_quote(database)}.{_quote(table)}"
    columns = ", ".join(
        f"{_quote(item.name)} Nullable({_clickhouse_type(item.type)})" for item in data.schema
    )
    exists = bool(
        client.command(
            "SELECT count() FROM system.tables WHERE database = {db:String} AND name = {t:String}",
            parameters={"db": database, "t": table},
        )
    )
    if mode == "append" and exists:
        client.insert_arrow(table, data, database=database)
        return data.num_rows
    staging = f"{table}__phlo_{hashlib.sha256(table.encode()).hexdigest()[:8]}"
    staged = f"{_quote(database)}.{_quote(staging)}"
    client.command(f"DROP TABLE IF EXISTS {staged}")
    client.command(f"CREATE TABLE {staged} ({columns}) ENGINE = MergeTree ORDER BY tuple()")
    client.insert_arrow(staging, data, database=database)
    if exists:
        client.command(f"EXCHANGE TABLES {staged} AND {target}")
        client.command(f"DROP TABLE {staged}")
    else:
        client.command(f"RENAME TABLE {staged} TO {target}")
    return data.num_rows


class ClickHouseTableDestination:
    """Loads export outputs into tables of a ClickHouse database named by a URL."""

    loads_tables = True

    def match(self, url: str) -> int:
        return 10 if url.lower().startswith(("clickhouse://", "clickhouses://")) else 0

    def check(self, target: ExportTarget) -> None:
        check_table_options(target, _SETTINGS)
        parts = urlsplit(target.url)
        if not parts.hostname:
            raise ValueError("the URL must be clickhouse://user@host[:port]/database")
        if parts.password:
            raise ValueError("put the password in the password setting, not the URL")

    def probe(self, target: ExportTarget) -> str:
        client = _client(target)
        try:
            version = client.command("SELECT version()")
            user = client.command("SELECT currentUser()")
        except Exception as exc:  # noqa: BLE001  # reason: see _client
            raise ExportDeliveryError(f"query failed ({_first_line(exc)})") from None
        finally:
            client.close()
        return f"logged in as {user}; ClickHouse {version}"

    def deliver(self, target: ExportTarget, delivery: ExportDelivery) -> DeliveryReceipt:
        mode = check_table_options(target, _SETTINGS)
        loads, skipped = table_loads(target, delivery)
        database = _database(target)
        tables = [split_table(name, database) for _, name in loads]
        checksum = hashlib.sha256(delivery.manifest_bytes()).hexdigest()
        ledger = f"{_quote(database)}.{_LEDGER}"
        location = _location(target, database)
        client = _client(target)
        try:
            client.command(
                f"CREATE TABLE IF NOT EXISTS {ledger} (export_name String, run_id String,"
                " manifest_sha256 String, tables String, delivered_at DateTime64(3) DEFAULT now64(3))"
                " ENGINE = ReplacingMergeTree(delivered_at) ORDER BY (export_name, run_id)"
            )
            previous = client.query(
                f"SELECT manifest_sha256, tables FROM {ledger} FINAL"
                " WHERE export_name = {e:String} AND run_id = {r:String}",
                parameters={"e": delivery.export, "r": delivery.run_id},
            ).result_rows
            if previous and previous[0][0] == checksum:
                return DeliveryReceipt(
                    location=location,
                    items=tuple(f"{db}.{table}" for db, table in tables),
                    skipped=tuple(skipped),
                    already_delivered=True,
                )
            # A delivery of the same files that failed half way left a row naming the
            # tables that have the run's rows. Appending those again would double them.
            unfinished = f"unfinished:{checksum}"
            resumes = mode == "append" and bool(previous) and previous[0][0] == unfinished
            counts: dict[str, int] = json.loads(previous[0][1]) if resumes else {}
            for number, ((item, _), (db, table)) in enumerate(zip(loads, tables, strict=True), 1):
                if f"{db}.{table}" not in counts:
                    counts[f"{db}.{table}"] = _load(
                        client, db, table, read_arrow(item.source), mode
                    )
                client.insert(
                    _LEDGER,
                    [
                        [
                            delivery.export,
                            delivery.run_id,
                            checksum if number == len(loads) else unfinished,
                            json.dumps(counts),
                        ]
                    ],
                    column_names=["export_name", "run_id", "manifest_sha256", "tables"],
                    database=database,
                )
        except ExportDeliveryError:
            raise
        except Exception as exc:  # noqa: BLE001  # reason: see _client
            raise ExportDeliveryError(f"load failed ({_first_line(exc)})") from None
        finally:
            client.close()
        return DeliveryReceipt(
            location=location,
            items=tuple(f"{name} ({rows} rows)" for name, rows in counts.items()),
            skipped=tuple(skipped),
        )


def _location(target: ExportTarget, database: str) -> str:
    parts = urlsplit(target.url)
    port = f":{parts.port}" if parts.port else ""
    return f"{parts.scheme.lower()}://{parts.hostname}{port}/{database}"

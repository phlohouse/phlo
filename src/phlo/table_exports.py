"""Export the tables listed under ``exports.tables`` in ``phlo.yaml``.

Each entry becomes the asset that ``@phlo.export`` would have registered, with a
writer that reads the table through the project's query engine and writes one
CSV or Parquet file. Access policies apply, because the file leaves the stack.
The export runs after whatever writes the table, on its schedule or the
project's own.
"""

from __future__ import annotations

import csv
import json
import re
from collections.abc import Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Any

from phlo.capabilities.export_destinations import TableLoadingDestination
from phlo.capabilities.interfaces import QueryRows, TabularQueryEngine
from phlo.capabilities.refs import engine_on_ref
from phlo.capabilities.registry import get_capability_registry
from phlo.capabilities.resolver import resolve_capability
from phlo.capabilities.runtime import RuntimeContext, routing_from_context
from phlo.decimals import plain_decimal
from phlo.exceptions import PhloConfigError
from phlo.export_delivery import serving_targets
from phlo.exports import ExportContext, export

if TYPE_CHECKING:
    from pathlib import Path

    from phlo.config_schema import ExportsConfig, TableExportConfig

DESTINATION = ".phlo/exports"


def register_table_exports(project_root: Path) -> None:
    """Register one asset for every table under ``exports.tables``."""
    from phlo.config.project import load_project_model

    config = load_project_model(project_root).exports
    if config is None:
        return
    if not config.tables:
        return
    assets = {spec.key: spec for spec in get_capability_registry().list("asset")}
    for name, entry in config.tables.items():
        existing = assets.get(name)
        if existing is not None and not existing.metadata.get("phlo/table_export"):
            raise PhloConfigError(
                message=f"exports.tables.{name}: the project already has an asset called {name}",
                suggestions=["Give the export another name in phlo.yaml"],
            )
        known_names = {*config.destinations, *serving_targets()}
        if missing := [to for to in entry.to if to not in known_names]:
            known = ", ".join(sorted(known_names)) or "none"
            raise PhloConfigError(
                message=f"exports.tables.{name}.to: exports.destinations has no {missing[0]!r}",
                suggestions=[f"The destinations that this project has: {known}"],
            )
        file = entry.file or _default_file(entry, config)
        export(
            name=name,
            destination=project_root / DESTINATION,
            # Named like the export, so that a database's table is too.
            outputs={name: file},
            reads=[entry.table],
            deliver_to=entry.to,
            cron=entry.cron,
            metadata={"phlo/table_export": entry.table},
        )(_writer(entry.table, entry.columns, file))


def _default_file(entry: TableExportConfig, config: ExportsConfig) -> str:
    """The table's name; Parquet when only databases receive it, since CSV loses the types."""
    loads_tables = [_loads_tables(name, config) for name in entry.to]
    suffix = "parquet" if loads_tables and all(loads_tables) else "csv"
    return f"{entry.table.rpartition('.')[2]}.{suffix}"


def file_destinations(project_root: Path) -> list[str]:
    """The destinations that ``phlo.yaml`` has now and that keep a file as it is, unlike a database."""
    from phlo.config_schema import ExportsConfig
    from phlo.security.policies_now import settings_now

    config = ExportsConfig.model_validate(settings_now(project_root).get("exports") or {})
    return sorted(name for name in config.destinations if not _loads_tables(name, config))


def _loads_tables(name: str, config: ExportsConfig) -> bool:
    if name not in config.destinations:
        return True  # the project's own database
    url = config.destinations[name].to
    specs = get_capability_registry().list("export_destination")
    best = max(specs, key=lambda spec: spec.provider.match(url), default=None)
    return (
        best is not None
        and best.provider.match(url) > 0
        and isinstance(best.provider, TableLoadingDestination)
        and best.provider.loads_tables
    )


def _writer(table: str, columns: Sequence[str], file: str) -> Callable[[ExportContext], None]:
    def write(context: ExportContext) -> None:
        engine = _engine(context.runtime)
        names = list(columns) or _columns(engine, table)
        result = engine.query(context.select(table, names))
        # A retry of the same run must write the same file, and engines return
        # rows in any order.
        result = QueryRows(result.columns, result.column_types, _sorted(result.rows))
        path = context.staging_dir / file
        if path.suffix == ".parquet":
            _write_parquet(path, result)
        else:
            _write_csv(path, result)

    write.__doc__ = f"{table} as {file}."
    return write


def _engine(runtime: RuntimeContext) -> TabularQueryEngine:
    """The project's query engine, reading the branch this run works on."""
    found = resolve_capability("query_engine", runtime=runtime)
    if found is None:
        raise PhloConfigError(
            message="Exporting a table needs a query engine, and none is selected",
            suggestions=["Set capabilities.defaults.query_engine in phlo.yaml"],
        )
    engine: Any = engine_on_ref(found.provider, found.name, routing_from_context(runtime).ref)
    if not isinstance(engine, TabularQueryEngine):
        raise PhloConfigError(
            message=f"The {found.name!r} query engine cannot export a table",
            suggestions=["Write the export in Python with @phlo.export"],
        )
    return engine


def _columns(engine: TabularQueryEngine, table: str) -> list[str]:
    quoted = ".".join(f'"{part}"' for part in table.split("."))
    return engine.query(f"SELECT * FROM {quoted} LIMIT 0").columns


def _sorted(rows: Sequence[tuple[Any, ...]]) -> list[tuple[Any, ...]]:
    def key(row: tuple[Any, ...]) -> list[tuple[int, Any]]:
        # Nulls, and the NaN that is neither more nor less than a number, come last.
        return [
            (2, "") if value is None else (1, "") if value != value else (0, value) for value in row
        ]

    try:
        return sorted(rows, key=key)
    except TypeError:  # a value without an order, such as a map
        return sorted(rows, key=repr)


def _write_csv(path: Path, result: QueryRows) -> None:
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(result.columns)
        writer.writerows([_csv_value(value) for value in row] for row in result.rows)


def _csv_value(value: Any) -> Any:
    """A value as other programs read it: JSON for nested ones, and true, false and hex."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, bytes | bytearray | memoryview):
        return bytes(value).hex()
    if isinstance(value, Mapping | list | tuple | set | frozenset):
        items = sorted(value, key=repr) if isinstance(value, set | frozenset) else value
        return json.dumps(items, default=lambda item: str(plain_decimal(item)), ensure_ascii=False)
    return plain_decimal(value)


def _write_parquet(path: Path, result: QueryRows) -> None:
    import pyarrow as pa
    import pyarrow.parquet as pq

    arrays = []
    for index, type_name in enumerate(result.column_types):
        values = [row[index] for row in result.rows]
        arrays.append(_array(values, type_name))
    pq.write_table(pa.Table.from_arrays(arrays, names=result.columns), path)


def _array(values: list[Any], type_name: str) -> Any:
    """``values`` in the column's own type, so that every run writes the same one.

    A type is guessed from the values only where its name says nothing here; a
    guess from an empty table, or from decimals of another length, would change
    the receiver's table from one run to the next.
    """
    import pyarrow as pa

    wanted = _arrow_type(type_name)
    if wanted is not None:
        if pa.types.is_string(wanted):
            values = [None if value is None else str(value) for value in values]
        return pa.array(values, wanted)
    try:
        guessed = pa.array(values)
    except (pa.ArrowInvalid, pa.ArrowTypeError, pa.ArrowNotImplementedError):
        return pa.array([None if value is None else str(value) for value in values], pa.string())
    return guessed.cast(pa.string()) if pa.types.is_null(guessed.type) else guessed


def _arrow_type(type_name: str) -> Any | None:
    """The Arrow type for an SQL type name as query engines spell it, or None."""
    import pyarrow as pa

    name = type_name.strip().lower()
    if name.endswith("]"):
        return None  # a list, whatever its items are
    while wrapped := re.fullmatch(r"(?:nullable|lowcardinality)\((.*)\)", name):
        name = wrapped.group(1)
    if decimal := re.fullmatch(r"(?:decimal|numeric)\((\d+)\s*,\s*(\d+)\)", name):
        precision, scale = int(decimal.group(1)), int(decimal.group(2))
        return (pa.decimal128 if precision <= 38 else pa.decimal256)(precision, scale)
    if name.startswith(("timestamp", "datetime")):
        zoned = "with time zone" in name or name.startswith(("timestamptz", "timestamp_tz"))
        # Another engine's zone stands inside the name; the values carry it too.
        return None if "'" in name else pa.timestamp("us", tz="UTC" if zoned else None)
    base = name.partition("(")[0].strip()
    return {
        "boolean": pa.bool_(),
        "bool": pa.bool_(),
        "tinyint": pa.int8(),
        "smallint": pa.int16(),
        "integer": pa.int32(),
        "int": pa.int32(),
        "bigint": pa.int64(),
        "hugeint": pa.decimal128(38, 0),
        "int8": pa.int8(),
        "int16": pa.int16(),
        "int32": pa.int32(),
        "int64": pa.int64(),
        "float": pa.float64(),
        "real": pa.float32(),
        "float32": pa.float32(),
        "double": pa.float64(),
        "double precision": pa.float64(),
        "float64": pa.float64(),
        "date": pa.date32(),
        "date32": pa.date32(),
        "varchar": pa.string(),
        "char": pa.string(),
        "text": pa.string(),
        "string": pa.string(),
        "uuid": pa.string(),
    }.get(base)

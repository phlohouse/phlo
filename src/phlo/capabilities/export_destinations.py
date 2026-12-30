"""Export destinations: where a published export set is delivered.

``@phlo.export(deliver_to=[...])`` names destinations configured under
``exports.destinations`` in ``phlo.yaml`` (see :mod:`phlo.export_delivery`).
Core owns what a delivery *is*; plugins own where it goes:

* An **export destination** recognises the URL of a configured destination
  (``s3://``, ``sftp://``, ``postgresql://``, ...), checks its settings, and
  delivers one complete export set there.

Destinations that store files can build on :func:`deliver_file_set`, which
writes the set in the same order every time: files first, the manifest last,
then the ``current.json`` pointer, so a reader never sees a partial set.

Nothing here names a destination.
"""

from __future__ import annotations

import json
import struct
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Literal, Protocol, runtime_checkable

if TYPE_CHECKING:
    from pathlib import Path

DeliveryLayout = Literal["runs", "latest"]
DELIVERY_LAYOUTS: tuple[str, ...] = ("runs", "latest")


class ExportDeliveryError(RuntimeError):
    """A destination did not accept a delivery. The message never holds a credential."""


@dataclass(frozen=True, slots=True)
class ExportTarget:
    """One configured destination, with ``${NAME}`` references already resolved.

    ``options`` holds every key of the destination's ``phlo.yaml`` entry other
    than ``to`` and ``layout``; each destination documents the keys it reads
    and rejects the rest in ``check``.
    """

    name: str
    url: str
    layout: DeliveryLayout = "runs"
    options: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class DeliveryFile:
    """One file of the set: its output name, path inside the set, and local copy."""

    name: str
    path: str
    source: Path
    size_bytes: int
    checksum: str


@dataclass(frozen=True, slots=True)
class ExportDelivery:
    """One complete, already published export set to deliver.

    ``run_key`` is the stable directory name of the run (the same on every
    retry). ``manifest`` is the set's manifest (as JSON data) with each
    artifact ``uri`` relative to the run directory, so it is valid wherever
    the set lands.
    """

    export: str
    run_id: str
    run_key: str
    files: tuple[DeliveryFile, ...]
    manifest: Mapping[str, Any]

    def manifest_bytes(self) -> bytes:
        """The manifest as delivered, byte-for-byte the same on every retry."""
        return json.dumps(self.manifest, sort_keys=True).encode()


@dataclass(frozen=True, slots=True)
class DeliveryReceipt:
    """What a destination did, safe to show and to keep in run metadata."""

    location: str
    items: tuple[str, ...] = ()
    skipped: tuple[str, ...] = ()
    already_delivered: bool = False

    def as_metadata(self) -> dict[str, Any]:
        """A JSON-safe form for orchestrator metadata."""
        return {
            "location": self.location,
            "items": list(self.items),
            "skipped": list(self.skipped),
            "already_delivered": self.already_delivered,
        }


@runtime_checkable
class ExportDestination(Protocol):
    """Delivers export sets to the URLs it recognises."""

    def match(self, url: str) -> int:
        """How specifically this destination handles ``url``: 0 for not at all."""
        ...

    def check(self, target: ExportTarget) -> None:
        """Raise ValueError when the target's URL or options are wrong for this destination.

        Called before an export runs, so a typo fails before any work. The
        message must not repeat the URL or an option value, which may hold a
        credential.
        """
        ...

    def probe(self, target: ExportTarget) -> str:
        """Connect and confirm the destination is reachable; return a short description.

        Must not write anything. Raise ExportDeliveryError when it is not reachable.
        """
        ...

    def deliver(self, target: ExportTarget, delivery: ExportDelivery) -> DeliveryReceipt:
        """Deliver one complete set; raise ExportDeliveryError when it was not accepted.

        Delivering the same run again must be safe: the result is the same set.
        """
        ...


@runtime_checkable
class ServingTarget(Protocol):
    """Optional publish target capability: the project's own serving database takes exports.

    An export can then name the publish target as a destination, without an address
    or a password in ``phlo.yaml``: the provider knows both, wherever the export runs.
    """

    def export_target(self, name: str) -> ExportTarget:
        """The serving database as a destination called ``name``; an installed one takes its URL."""
        ...


class FileSetWriter(Protocol):
    """The two operations a file destination needs for :func:`deliver_file_set`."""

    def put_file(self, path: str, source: Path) -> None:
        """Write a local file at ``path`` (relative to the destination root), replacing it."""
        ...

    def put_bytes(self, path: str, data: bytes) -> None:
        """Write ``data`` at ``path`` (relative to the destination root), replacing it."""
        ...

    def get_bytes(self, path: str) -> bytes | None:
        """Read ``path`` (relative to the destination root); None when it does not exist."""
        ...


def delivery_paths(delivery: ExportDelivery, layout: DeliveryLayout) -> dict[str, str]:
    """Where each part of the set lands, relative to the destination root.

    ``runs`` mirrors the local export: ``<export>/runs/<run>/<files>``, its
    ``manifest.json``, then ``<export>/current.json`` naming that manifest.
    ``latest`` replaces ``<export>/<files>`` and ``<export>/manifest.json``
    on every run, for receivers that only want the newest files.
    """
    base = f"{delivery.export}/runs/{delivery.run_key}" if layout == "runs" else delivery.export
    paths = {f"file:{item.name}": f"{base}/{item.path}" for item in delivery.files}
    paths["manifest"] = f"{base}/manifest.json"
    if layout == "runs":
        paths["current"] = f"{delivery.export}/current.json"
    return paths


def deliver_file_set(
    writer: FileSetWriter, delivery: ExportDelivery, layout: DeliveryLayout
) -> tuple[tuple[str, ...], bool]:
    """Write a set in commit order; return the paths written and whether it was already there.

    Files first, then the manifest (the set's completion marker), then the
    ``current.json`` pointer for the ``runs`` layout. A failure part-way
    leaves the previous complete set current. With the ``runs`` layout, a run
    whose identical manifest is already at the destination is not written
    again (only ``current.json`` is refreshed).
    """
    paths = delivery_paths(delivery, layout)
    written: list[str] = []
    already = layout == "runs" and writer.get_bytes(paths["manifest"]) == delivery.manifest_bytes()
    if already:
        _write_pointer(writer, delivery, paths, written)
        return tuple(written), True
    for item in delivery.files:
        target = paths[f"file:{item.name}"]
        writer.put_file(target, item.source)
        written.append(target)
    writer.put_bytes(paths["manifest"], delivery.manifest_bytes())
    written.append(paths["manifest"])
    _write_pointer(writer, delivery, paths, written)
    return tuple(written), False


def _write_pointer(
    writer: FileSetWriter, delivery: ExportDelivery, paths: dict[str, str], written: list[str]
) -> None:
    if "current" not in paths:
        return
    manifest_in_export = paths["manifest"].removeprefix(f"{delivery.export}/")
    writer.put_bytes(paths["current"], json.dumps({"manifest": manifest_in_export}).encode())
    written.append(paths["current"])


TABULAR_SUFFIXES: tuple[str, ...] = (".csv", ".parquet")


@runtime_checkable
class TableLoadingDestination(Protocol):
    """Optional destination capability: it loads outputs into tables, so types matter.

    An export that phlo writes itself then goes out as Parquet, which carries
    the column types, where a file for a person would be CSV.
    """

    loads_tables: bool


def table_loads(
    target: ExportTarget, delivery: ExportDelivery
) -> tuple[list[tuple[DeliveryFile, str]], list[str]]:
    """Which outputs a table destination loads, and into which table.

    Every CSV or Parquet output loads into ``<export>_<output>``, or just
    ``<export>`` when the output has the export's own name; the destination's ``tables`` option renames one with ``<output>`` or
    ``<export>.<output>`` keys (the value may be ``schema.table``). Other
    outputs are returned as skipped. Raises ValueError when a key names a
    non-tabular output, a bare ``<output>`` key or an ``<export>.<output>``
    key names an output this export lacks, or nothing loads. A destination
    shared by several exports names other exports' outputs in full.
    """
    renames = dict(target.options.get("tables") or {})
    loads: list[tuple[DeliveryFile, str]] = []
    skipped: list[str] = []
    used: set[str] = set()
    for item in delivery.files:
        keys = [f"{delivery.export}.{item.name}", item.name]
        key = next((candidate for candidate in keys if candidate in renames), None)
        if not item.path.lower().endswith(TABULAR_SUFFIXES):
            if key is not None:
                raise ValueError(f"tables.{key}: output {item.name!r} is not a CSV or Parquet file")
            skipped.append(item.name)
            continue
        if key is not None:
            used.add(key)
        table = item.name if item.name == delivery.export else f"{delivery.export}_{item.name}"
        loads.append((item, str(renames[key]) if key else table))
    outputs = {item.name for item in delivery.files}
    for key in renames:
        export, _, output = key.rpartition(".")
        if key in used:
            continue
        if export == delivery.export:
            raise ValueError(f"tables.{key}: export {delivery.export!r} has no output {output!r}")
        if not export and output not in outputs:
            raise ValueError(
                f"tables.{key}: export {delivery.export!r} has no output {output!r}; "
                "name another export's output as <export>.<output>"
            )
    if not loads:
        raise ValueError(f"export {delivery.export!r} has no CSV or Parquet output to load")
    return loads, skipped


def check_table_options(target: ExportTarget, settings: tuple[str, ...]) -> str:
    """Check the settings every table destination shares and return the load mode.

    Shared settings: ``tables`` (output -> table renames) and ``mode``
    (``replace``, the default, swaps each table's rows for the run's in one
    step; ``append`` adds them). ``settings`` lists the destination's own keys.
    """
    allowed = {"tables", "mode", *settings}
    unknown = sorted(set(target.options) - allowed)
    if unknown:
        raise ValueError(
            f"unknown setting(s) {', '.join(unknown)} (allowed: {', '.join(sorted(allowed))})"
        )
    tables = target.options.get("tables")
    if tables is not None and (
        not isinstance(tables, Mapping)
        or not all(
            isinstance(key, str) and isinstance(value, str) and value
            for key, value in tables.items()
        )
    ):
        raise ValueError("tables must map output names to table names")
    if target.layout != "runs":
        raise ValueError(
            "layout applies to file destinations; leave it out for a table destination"
        )
    mode = target.options.get("mode", "replace")
    if mode not in ("replace", "append"):
        raise ValueError("mode must be replace or append")
    return str(mode)


def split_table(name: str, default_schema: str) -> tuple[str, str]:
    """``schema.table`` or ``table`` (in ``default_schema``) as a pair."""
    schema, _, table = name.rpartition(".")
    return (schema or default_schema), table


def json_nested_columns(table: Any) -> Any:
    """Replace list, struct and map columns with JSON text, which every database can store."""
    import json as _json

    import pyarrow as pa

    for index, column_field in enumerate(table.schema):
        if pa.types.is_nested(column_field.type):
            values = [
                None if value is None else _json.dumps(value, default=str, ensure_ascii=False)
                for value in table.column(index).to_pylist()
            ]
            table = table.set_column(
                index, pa.field(column_field.name, pa.string()), pa.array(values, pa.string())
            )
    return table


def read_arrow(path: Path) -> Any:
    """Read a CSV or Parquet output as a pyarrow Table (pyarrow is the destination's dependency).

    A CSV column's type is guessed from its values. One of digits that a number would
    change, such as the postcode ``01069`` or a 20-digit account number, stays text.
    """
    import pyarrow.compute
    import pyarrow.parquet as pq

    from phlo.operations.arrow_types import plain_columns

    pc: Any = pyarrow.compute

    if path.suffix.lower() == ".parquet":
        table = plain_columns(pq.read_table(path))
        columns = pq.read_metadata(path).schema
        for column in (columns.column(index) for index in range(len(columns))):
            if column.converted_type == "INTERVAL" and column.path in table.column_names:
                # Arrow has no such type, and leaves the bytes that Parquet keeps it in.
                table = _interval_as_text(table, column.path)
        return table
    guessed = _read_csv(path)
    numbers = [item.name for item in guessed.schema if str(item.type) in {"int64", "double"}]
    if not numbers:
        return guessed
    written = _read_csv(path, text=numbers)
    changed = [
        name
        for name in numbers
        if _digits_would_change(
            written.column(name), whole=str(guessed.field(name).type) == "int64"
        )
    ]
    if not changed:
        return guessed
    table = _read_csv(path, text=changed)
    for name in changed:
        # An empty cell among numbers is a missing one.
        filled = pc.if_else(pc.equal(table.column(name), ""), None, table.column(name))
        table = table.set_column(table.column_names.index(name), name, filled)
    return table


def _interval_as_text(table: Any, name: str) -> Any:
    """``table`` with one Parquet interval column in ISO 8601, such as ``P1M2DT3S``."""
    import pyarrow as pa

    def text(value: bytes) -> str:
        months, days, milliseconds = struct.unpack("<III", value)
        seconds = f"{milliseconds // 1000}.{milliseconds % 1000:03d}".rstrip("0").rstrip(".")
        return f"P{months}M{days}DT{seconds}S"

    values = [None if value is None else text(value) for value in table.column(name).to_pylist()]
    index = table.column_names.index(name)
    return table.set_column(index, pa.field(name, pa.string()), pa.array(values, pa.string()))


def _read_csv(path: Path, text: Sequence[str] = ()) -> Any:
    import pyarrow as pa
    import pyarrow.csv as pa_csv

    return pa_csv.read_csv(
        path,
        parse_options=pa_csv.ParseOptions(newlines_in_values=True),
        convert_options=pa_csv.ConvertOptions(
            column_types=dict.fromkeys(text, pa.string()),
        ),
    )


def _digits_would_change(values: Any, *, whole: bool) -> bool:
    """Whether a column guessed to be numbers holds digits that are not one."""
    import pyarrow.compute

    pc: Any = pyarrow.compute

    pattern = r"^-?0[0-9]" if whole else r"^-?(0[0-9]|[0-9]{16,}$)"
    if pc.any(pc.match_substring_regex(values, pattern)).as_py():
        return True
    if whole:
        return False
    # 0.30000000000000004 is a float as it is; 12345678901234567.89 would be rounded.
    long = values.filter(pc.match_substring_regex(values, r"[0-9.]{17,}")).to_pylist()
    return any(Decimal(text) != Decimal(repr(float(text))) for text in long)


__all__ = [
    "DELIVERY_LAYOUTS",
    "DeliveryFile",
    "DeliveryLayout",
    "DeliveryReceipt",
    "ExportDelivery",
    "ExportDeliveryError",
    "ExportDestination",
    "ExportTarget",
    "FileSetWriter",
    "ServingTarget",
    "TABULAR_SUFFIXES",
    "TableLoadingDestination",
    "deliver_file_set",
    "delivery_paths",
    "check_table_options",
    "json_nested_columns",
    "read_arrow",
    "split_table",
    "table_loads",
]

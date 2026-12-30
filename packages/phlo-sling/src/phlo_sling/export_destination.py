"""``connection://`` export destination: load export outputs into a ``connections:`` database.

URL: ``connection://<name>/<schema>``, where ``<name>`` is an entry under
``connections:`` in ``phlo.yaml`` (a Snowflake, BigQuery or Databricks
warehouse, or anything else with an installed connection type) and
``<schema>`` the schema (BigQuery: dataset) the tables go into. Sling loads
each table, so every warehouse uses its own bulk path (stages, volumes,
buckets) unless the connection turns it off with ``sling: {use_bulk: false}``.

Settings: ``tables`` renames outputs, ``{<output>: <table or schema.table>}``
(by default each CSV or Parquet output loads into ``<export>_<output>``), and
``mode``: ``replace`` (default) swaps each table's rows for the run's;
``append`` adds the run's rows, each tagged with the run
(``_phlo_export_run``, ``_phlo_export_row``) and merged on that pair, so
delivering the same run again adds nothing. Each table is loaded on its own,
so a receiver can see one table of a run before the next.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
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
from phlo.exceptions import PhloConfigError

if TYPE_CHECKING:
    from pathlib import Path

SCHEME = "connection"
RUN_COLUMN = "_phlo_export_run"
ROW_COLUMN = "_phlo_export_row"


def _parse(url: str) -> tuple[str, str]:
    parts = urlsplit(url)
    if parts.scheme != SCHEME or not parts.hostname:
        raise ValueError("URL must be connection://<connection name>/<schema>")
    schema = parts.path.strip("/")
    if not schema or "/" in schema:
        raise ValueError("URL must name one schema: connection://<connection name>/<schema>")
    return parts.hostname, schema


class ConnectionTableDestination:
    """Loads CSV and Parquet outputs into tables of a ``connections:`` database through Sling."""

    loads_tables = True

    def match(self, url: str) -> int:
        """Claim ``connection://`` URLs."""
        return 10 if urlsplit(url).scheme == SCHEME else 0

    def check(self, target: ExportTarget) -> None:
        """Check the URL, the shared table settings and the named connection."""
        from phlo.connections import ConnectionsConfigError, resolve_connection

        name, _ = _parse(target.url)
        check_table_options(target, ())
        try:
            resolve_connection(name)
        except ConnectionsConfigError as exc:
            raise ValueError(str(exc)) from exc

    def probe(self, target: ExportTarget) -> str:
        """Run the connection's own probe; writes nothing."""
        from phlo.capabilities.connection_types import ConnectionUnavailable
        from phlo.connections import probe

        name, schema = _parse(target.url)
        try:
            return f"{probe(name)}; tables go to schema {schema}"
        except ConnectionUnavailable as exc:
            raise ExportDeliveryError(str(exc)) from exc

    def deliver(self, target: ExportTarget, delivery: ExportDelivery) -> DeliveryReceipt:
        """Load every tabular output into its table with Sling."""
        from phlo_sling.connections import apply_project_connection_env, target_bulk_options

        name, schema = _parse(target.url)
        mode = check_table_options(target, ())
        loads, skipped = table_loads(target, delivery)
        try:
            apply_project_connection_env([name])
        except PhloConfigError as exc:
            raise ExportDeliveryError(str(exc)) from exc
        items: list[str] = []
        for item, table_name in loads:
            table_schema, table = split_table(table_name, schema)
            _load(
                name=name,
                rows=_rows(item.source, delivery.run_key, mode),
                target=f"{table_schema}.{table}",
                mode=mode,
                options=target_bulk_options(name),
            )
            items.append(f"{table_schema}.{table}")
        return DeliveryReceipt(
            location=f"{SCHEME}://{name}/{schema}", items=tuple(items), skipped=tuple(skipped)
        )


def _rows(source: Path, run_key: str, mode: str) -> Any:
    """The output as an Arrow table, nested columns as JSON text, run columns added for append."""
    import pyarrow as pa

    table = json_nested_columns(read_arrow(source))
    if mode == "append":
        table = table.append_column(RUN_COLUMN, pa.array([run_key] * table.num_rows, pa.string()))
        table = table.append_column(ROW_COLUMN, pa.array(range(table.num_rows), pa.int64()))
    return table


def _load(*, name: str, rows: Any, target: str, mode: str, options: dict[str, Any]) -> None:
    """Have Sling load the rows into the table from a private Arrow file, which keeps their types.

    Sling can also take the rows as ``input``, but then it reads the text ``\\N`` as null.
    """
    import pyarrow as pa

    from phlo_sling.runtime import sling_module
    from phlo_sling.staged import private_staging_dir

    Sling = sling_module().Sling

    arguments: dict[str, Any] = {
        # Without null_if, a surname "NULL" would arrive as an empty cell.
        "src_options": {"format": "arrow", "null_if": ""},
        "tgt_conn": name,
        "tgt_object": target,
        "mode": "full-refresh" if mode == "replace" else "incremental",
    }
    if mode == "append":
        arguments["primary_key"] = [RUN_COLUMN, ROW_COLUMN]
    if options:
        arguments["tgt_options"] = options
    with private_staging_dir() as staging:
        path = staging / "rows.arrow"
        with pa.OSFile(str(path), "wb") as file, pa.ipc.new_file(file, rows.schema) as writer:
            writer.write_table(rows)
        try:
            Sling(src_stream=f"file://{path}", **arguments).run(print_output=False)
        except Exception as exc:  # reason: Sling raises its own error types for every failure
            raise ExportDeliveryError(f"loading {target} failed: {sling_error(exc)}") from exc


def sling_error(exc: BaseException) -> str:
    """What Sling says went wrong, or the error's type when it says nothing."""
    from phlo_sling.runtime import sling_error_line

    return sling_error_line(str(exc)) or type(exc).__name__

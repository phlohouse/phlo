"""Hand a Delta table over as Parquet files, and take one in (``TableTransferStore``)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pyarrow as pa
import pyarrow.dataset as ds
import pyarrow.parquet as pq
from phlo.capabilities.interfaces import TableExport

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence
    from pathlib import Path

EXPORT_BATCH_ROWS = 1_000_000


def _parts(batches: Iterator[pa.RecordBatch], schema: pa.Schema) -> Iterator[pa.Table]:
    pending: list[pa.RecordBatch] = []
    rows = 0
    for batch in batches:
        pending.append(batch)
        rows += batch.num_rows
        if rows >= EXPORT_BATCH_ROWS:
            yield pa.Table.from_batches(pending).cast(schema)
            pending, rows = [], 0
    if rows:
        yield pa.Table.from_batches(pending).cast(schema)


def export_table(table: Any, table_name: str, directory: Path) -> TableExport:
    """Write the rows of one version of ``table`` as Parquet files."""
    directory.mkdir(parents=True, exist_ok=True)
    schema = pa.schema(table.schema().to_arrow())
    files: list[Path] = []
    rows = 0
    for data in _parts(table.to_pyarrow_dataset().to_batches(), schema):
        files.append(directory / f"part-{len(files):05d}.parquet")
        pq.write_table(data, files[-1])
        rows += data.num_rows
    if not files:
        # An empty table still exports one file, so replacing with it empties the target.
        files.append(directory / "part-00000.parquet")
        pq.write_table(schema.empty_table(), files[-1])
    return TableExport(
        table_name=table_name,
        schema=schema,
        files=tuple(files),
        rows=rows,
        partition_spec=tuple((name, "identity") for name in table.metadata().partition_columns),
    )


def write_export(
    uri: str,
    export: TableExport,
    partition_columns: Sequence[str] | None,
    storage_options: dict[str, str],
) -> None:
    """Make the table at ``uri`` what the export holds, as one new version of it."""
    from deltalake import write_deltalake

    batches = ds.dataset([str(path) for path in export.files], schema=export.schema).to_batches()
    write_deltalake(
        uri,
        pa.RecordBatchReader.from_batches(export.schema, batches),
        mode="overwrite",
        schema_mode="overwrite",
        # Not None, which keeps the partitions of the table that is there.
        partition_by=list(partition_columns or ()),
        storage_options=storage_options,
    )

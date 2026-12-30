"""One exported table in a folder: its Parquet files, and what those alone do not say.

A table is often written by one process and read by another, in another container or
with other packages, so everything about it travels in the folder.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from phlo.capabilities.interfaces import TableExport

if TYPE_CHECKING:
    from pathlib import Path

_TABLE = "table.json"
_SCHEMA = "schema.arrow"


def describe(export: TableExport, directory: Path) -> None:
    """Keep what the files alone do not say: the exact schema and the partitioning."""
    (directory / _SCHEMA).write_bytes(export.schema.serialize().to_pybytes())
    described = {
        "table_name": export.table_name,
        "files": [str(path.relative_to(directory)) for path in export.files],
        "rows": export.rows,
        "partition_spec": export.partition_spec,
    }
    (directory / _TABLE).write_text(json.dumps(described), encoding="utf-8")


def described(directory: Path) -> TableExport:
    """The export that ``describe`` wrote down in ``directory``."""
    import pyarrow as pa

    described = json.loads((directory / _TABLE).read_text(encoding="utf-8"))
    return TableExport(
        table_name=described["table_name"],
        schema=pa.ipc.read_schema(pa.py_buffer((directory / _SCHEMA).read_bytes())),
        files=tuple(directory / name for name in described["files"]),
        rows=described["rows"],
        partition_spec=tuple(
            (column, transform) for column, transform in described["partition_spec"]
        ),
    )

"""Refuse a merge whose key has empty values, for every ingestion engine."""

from __future__ import annotations

from typing import TYPE_CHECKING

from phlo.exceptions import NonRetryableError

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path


class EmptyMergeKeyError(NonRetryableError, ValueError):
    """Rows of a merge have no value in the column that tells them apart."""


def require_merge_key_values(paths: Sequence[Path], keys: Sequence[str], table_name: str) -> None:
    """Raise when a staged row has no value for one of the merge ``keys``.

    An empty key equals no other row, or every other empty one, depending on the
    engine: the rows would be loaded again on each run, or all but one of them
    lost. A key that is not in a file is left for the table store to report.
    """
    import pyarrow.parquet as pq

    empty: dict[str, int] = {}
    for path in paths:
        present = [key for key in keys if key in pq.read_schema(path).names]
        if not present:
            continue
        table = pq.read_table(path, columns=present)
        for key in present:
            if count := table[key].null_count:
                empty[key] = empty.get(key, 0) + count
    if empty:
        found = ", ".join(f"{count:,} in {key!r}" for key, count in empty.items())
        raise EmptyMergeKeyError(
            f"Rows for {table_name} have no merge key: {found}. Nothing was written. Fill the "
            "key in the source, leave those rows out, or choose a column that always has a value."
        )

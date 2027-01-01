"""Making an old version of a table current again, only when all of its files are there."""

from __future__ import annotations

import contextlib
from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from phlo_iceberg.file_lock import table_files_lock

_READERS = 16


@contextlib.contextmanager
def whole_version(
    io: Any, metadata_location: str, *, snapshot_id: int | None = None
) -> Generator[int]:
    """Keep the files of a version from being deleted for the block; yields how many are gone.

    The version is the one that the metadata file had, or ``snapshot_id`` in it.
    """
    from pyiceberg.serializers import FromInputFile

    try:
        metadata = FromInputFile.table_metadata(io.new_input(metadata_location))
    except FileNotFoundError:
        yield 1
        return
    with table_files_lock(str(metadata.location)):
        yield _missing(io, metadata_location, metadata, snapshot_id)


def _missing(io: Any, metadata_location: str, metadata: Any, snapshot_id: int | None) -> int:
    snapshot = (
        metadata.current_snapshot() if snapshot_id is None else metadata.snapshot_by_id(snapshot_id)
    )
    if snapshot is None and snapshot_id is not None:
        return 1
    paths = {metadata_location}
    try:
        for manifest in snapshot.manifests(io) if snapshot else []:
            paths.update(
                str(entry.data_file.file_path) for entry in manifest.fetch_manifest_entry(io)
            )
    except FileNotFoundError:
        return 1
    with ThreadPoolExecutor(max_workers=_READERS) as readers:
        return sum(not there for there in readers.map(lambda p: io.new_input(p).exists(), paths))

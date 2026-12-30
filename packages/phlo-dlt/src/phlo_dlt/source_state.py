"""Where a DLT source got to, kept beside the project and moved only by a table write.

A source that uses ``dlt.sources.incremental`` (or ``dlt.current.source_state``)
remembers what it has read. DLT saves that when *staging* ends, which is
before phlo validates the rows and writes the table, and it saves it in the
staging folder of whichever container ran. A load that then failed
validation left the cursor past rows no table held, so the next run skipped
them, and a new container started from the beginning.

phlo therefore keeps the saved state itself, one JSON file per DLT pipeline
(one per partition) in a folder per table under ``.phlo/state/dlt/``: every run starts from it, and it is replaced only
after the table write succeeded. The state of a write-audit-publish run counts only once
that run is published (see ``phlo.operations.load_positions``). The state is a shortcut, never the record:
the tables are. Deleting a file makes the next run read its source from the
start.
"""

from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from dlt.common.json import json
from phlo.config.env import resolve_project_root
from phlo.logging import get_logger
from phlo.operations.load_positions import (
    position_to_read,
    position_to_write,
    published_positions,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

logger = get_logger(__name__)

STATE_VERSION = 1


def _safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "_", name)


def state_path(pipeline_name: str, table_name: str) -> Path:
    """Return the file that keeps the source state of one pipeline of a table."""
    folder = resolve_project_root() / ".phlo" / "state" / "dlt" / _safe(table_name)
    return folder / f"{_safe(pipeline_name)}.json"


def load_source_state(
    pipeline_name: str, table_name: str, ref: str | None = None
) -> dict[str, Any]:
    """Return the state that the rows in the table on ``ref`` were loaded up to, or none.

    A file that cannot be read stops the run: starting from the beginning
    instead would load every row again into a table that appends.
    """
    path = position_to_read(state_path(pipeline_name, table_name), ref, resolve_project_root())
    try:
        payload = json.typed_loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except ValueError as exc:
        raise RuntimeError(
            f"The saved source state {path} is not readable JSON. Restore it from a backup, "
            "or delete it to read the source from the start."
        ) from exc
    if not isinstance(payload, dict) or payload.get("version") != STATE_VERSION:
        raise RuntimeError(
            f"The saved source state {path} is not in a format this phlo-dlt reads. "
            "Delete it to read the source from the start."
        )
    return payload["sources"]


def save_source_state(
    pipeline_name: str, table_name: str, sources: Mapping[str, Any] | None, ref: str | None = None
) -> None:
    """Keep ``sources`` as the state to start from once the rows on ``ref`` are published.

    A source without state writes no file, so ordinary sources leave none behind.
    """
    path = position_to_write(state_path(pipeline_name, table_name), ref)
    if not any((sources or {}).values()):
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.typed_dumps({"version": STATE_VERSION, "sources": sources}, sort_keys=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(payload)
        Path(temporary).replace(path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def _kept(table_name: str) -> list[Path]:
    return published_positions(state_path("any", table_name).parent, resolve_project_root())


def has_source_state(table_name: str) -> bool:
    """Whether any partition of the table has kept source state."""
    return bool(_kept(table_name))


def forget_source_state(table_name: str) -> None:
    """Drop the state of every partition of a table that does not exist.

    The table was dropped, or the project moved to a table store its rows were
    not copied to. Going on from the cursors would leave the earlier rows out.
    All of them go at once: the first partition to load creates the table, so
    a later one could no longer tell that its own rows are missing.
    """
    kept = _kept(table_name)
    if kept:
        logger.warning(
            "dlt_source_state_ignored_table_missing", table_name=table_name, states=len(kept)
        )
    for path in kept:
        path.unlink(missing_ok=True)


def restore_source_state(pipeline: Any, sources: Mapping[str, Any]) -> None:
    """Start ``pipeline`` from the kept state, whatever its staging folder says."""
    # The staged copy in the bucket is as unreliable as the local one.
    pipeline.config.restore_from_destination = False
    with pipeline.managed_state() as state:
        if sources:
            state["sources"] = dict(sources)
        else:
            state.pop("sources", None)


def read_source_state(pipeline: Any) -> dict[str, Any]:
    """Return the state the sources left in ``pipeline`` after a run."""
    return dict(pipeline.state.get("sources") or {})

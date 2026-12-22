"""Where a DLT source got to, kept beside the project and moved only by a table write.

A source that uses ``dlt.sources.incremental`` (or ``dlt.current.source_state``)
remembers what it has read. DLT saves that when *staging* ends, which is
before Phlo validates the rows and writes the table, and it saves it in the
staging folder of whichever container ran. A load that then failed
validation left the cursor past rows no table held, so the next run skipped
them, and a new container started from the beginning.

Phlo therefore keeps the saved state itself, one JSON file per DLT pipeline
under ``.phlo/state/dlt/``: every run starts from it, and it is replaced only
after the table write succeeded. The state is a shortcut, never the record:
the tables are. Deleting a file makes the next run read its source from the
start.
"""

from __future__ import annotations

import os
import re
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from dlt.common.json import json
from phlo.config.env import resolve_project_root
from phlo.logging import get_logger

logger = get_logger(__name__)

STATE_VERSION = 1


def state_path(pipeline_name: str) -> Path:
    """Return the file that keeps one pipeline's source state."""
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", pipeline_name)
    return resolve_project_root() / ".phlo" / "state" / "dlt" / f"{safe}.json"


def load_source_state(pipeline_name: str) -> dict[str, Any]:
    """Return the state the last successful table write left, or none.

    A file that cannot be read stops the run: starting from the beginning
    instead would load every row again into a table that appends.
    """
    path = state_path(pipeline_name)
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


def save_source_state(pipeline_name: str, sources: Mapping[str, Any] | None) -> None:
    """Keep ``sources`` as the state to start the next run from.

    A source without state writes no file, so ordinary sources leave none behind.
    """
    path = state_path(pipeline_name)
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


def forget_source_state(pipeline_name: str, *, table_name: str) -> None:
    """Drop the state of a source whose table does not exist, so it loads in full.

    The table was dropped, or the project moved to a table store its rows were
    not copied to. Going on from the cursor would leave the earlier rows out.
    """
    path = state_path(pipeline_name)
    if path.exists():
        logger.warning(
            "dlt_source_state_ignored_table_missing",
            pipeline_name=pipeline_name,
            table_name=table_name,
        )
        path.unlink(missing_ok=True)


def restore_source_state(pipeline: Any, pipeline_name: str) -> None:
    """Start ``pipeline`` from the kept state, whatever its staging folder says."""
    sources = load_source_state(pipeline_name)
    # The staged copy in the bucket is as unreliable as the local one.
    pipeline.config.restore_from_destination = False
    with pipeline.managed_state() as state:
        if sources:
            state["sources"] = sources
        else:
            state.pop("sources", None)


def read_source_state(pipeline: Any) -> dict[str, Any]:
    """Return the state the sources left in ``pipeline`` after a run."""
    return dict(pipeline.state.get("sources") or {})

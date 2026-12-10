"""Reload dbt seeds only when their file or config changed.

Seeds hold static reference data, so phlo does not partition them and does not
reload them on every run. After a seed loads, its fingerprint (the manifest file
checksum, config and relation) is recorded per dbt target in
``target/.phlo/seed-loads.json``. A later run with the same fingerprint skips the
load and still runs the seed's tests. A full refresh of the seed always reloads
it, and so does a missing or unreadable record.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from typing import Any

from phlo.logging import get_logger
from phlo.runs.capture import log

logger = get_logger(__name__)

SEED_LOADS_FILE = Path("target") / ".phlo" / "seed-loads.json"
UNCHANGED_SEED_STATUS = "unchanged"


def seed_fingerprint(props: Mapping[str, Any]) -> str | None:
    """Return what a seed load depends on, or None when the manifest lacks a checksum."""
    checksum = props.get("checksum")
    file_checksum = checksum.get("checksum") if isinstance(checksum, Mapping) else None
    if not file_checksum:
        return None
    payload = {
        "file": file_checksum,
        "config": props.get("config") or {},
        "relation": props.get("relation_name")
        or [props.get("database"), props.get("schema"), props.get("alias")],
    }
    return sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()


@contextmanager
def _exclusive(path: Path) -> Iterator[None]:
    """Hold an exclusive lock beside ``path`` so concurrent runs do not lose records."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path.with_suffix(".lock"), "a+b") as handle:
        fd = handle.fileno()
        # fcntl is POSIX-only and msvcrt Windows-only, so import the one this OS has.
        if sys.platform == "win32":
            import msvcrt

            msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                handle.seek(0)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(fd, fcntl.LOCK_UN)


def _read(project_dir: Path) -> dict[str, dict[str, str]]:
    path = project_dir / SEED_LOADS_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        # An unreadable record only costs a reload.
        logger.warning("dbt_seed_loads_unreadable", path=str(path))
        return {}
    if not isinstance(data, dict):
        return {}
    return {
        str(target): {str(uid): str(value) for uid, value in loads.items()}
        for target, loads in data.items()
        if isinstance(loads, dict)
    }


def unchanged_seeds(
    project_dir: Path,
    target: str,
    nodes: Mapping[str, Mapping[str, Any]],
) -> set[str]:
    """Return the seed unique ids whose last recorded load matches the manifest."""
    loads = _read(project_dir).get(target, {})
    return {
        uid
        for uid, props in nodes.items()
        if props.get("resource_type") == "seed"
        and (fingerprint := seed_fingerprint(props)) is not None
        and loads.get(uid) == fingerprint
    }


def record_seed_loads(
    project_dir: Path,
    target: str,
    nodes: Mapping[str, Mapping[str, Any]],
    loaded: Iterable[str],
) -> None:
    """Record the fingerprints of seeds that just loaded successfully."""
    fingerprints = {
        uid: fingerprint
        for uid in loaded
        if (props := nodes.get(uid)) is not None
        and props.get("resource_type") == "seed"
        and (fingerprint := seed_fingerprint(props)) is not None
    }
    if not fingerprints:
        return
    path = project_dir / SEED_LOADS_FILE
    try:
        with _exclusive(path):
            data = _read(project_dir)
            data.setdefault(target, {}).update(fingerprints)
            fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".seed-loads-", suffix=".json")
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(data, handle, indent=2, sort_keys=True)
            os.replace(tmp, path)
    except OSError:
        # Without a record the next run reloads the seed, which is always safe.
        logger.warning("dbt_seed_loads_not_recorded", path=str(path))


def report_unchanged_seed(name: str) -> None:
    """Say in the run why a seed was not reloaded."""
    log(f"seed {name} unchanged since its last load: not reloaded (a full refresh reloads it)")


def loaded_seeds(run_results: Mapping[str, Any] | None) -> set[str]:
    """Return the seed unique ids that dbt reports as loaded successfully."""
    return {
        str(item.get("unique_id"))
        for item in (run_results or {}).get("results", [])
        if str(item.get("unique_id", "")).startswith("seed.") and item.get("status") == "success"
    }

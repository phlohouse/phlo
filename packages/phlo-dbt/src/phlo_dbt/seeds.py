"""Reload dbt seeds only when their file or config changed.

Seeds hold static reference data, so phlo does not partition them and does not
reload them on every run. After a seed loads, its fingerprint (the manifest file
checksum, config and relation) is recorded per dbt target in
``target/.phlo/seed-loads.json``. A later run with the same fingerprint skips the
load and still runs the seed's tests. A full refresh of the seed always reloads
it, and so does a missing or unreadable record, or a table that is gone.

Loads are recorded per ref as well: a seed loaded on one branch is not on
another. A write-audit-publish run builds on a branch of its own that nothing
else reads until it is published, so it always loads its seeds and records
nothing; skipping there would build models against a seed that exists only on
an earlier run's unpublished branch.
"""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Iterable, Mapping
from hashlib import sha256
from pathlib import Path
from typing import Any

from phlo.capabilities import resolve_capability
from phlo.logging import get_logger
from phlo.runs.capture import log

from phlo_dbt.locking import exclusive_lock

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


def seed_record_key(runtime: Any, target: str) -> str | None:
    """Where seed loads of this run are recorded, or None when they are not.

    The dbt target on the main ref, the target and ref on another long-lived
    ref, and None on a WAP run's own branch or a private copy.
    """
    from phlo.capabilities.refs import is_owned_ref
    from phlo.capabilities.runtime import routing_from_context

    ref = routing_from_context(runtime).ref if runtime is not None else None
    if not ref or ref == "main":
        return target
    if is_owned_ref(ref):
        return None
    return f"{target}@{ref}"


def unchanged_seeds(
    project_dir: Path,
    target: str | None,
    nodes: Mapping[str, Mapping[str, Any]],
    runtime: Any = None,
) -> set[str]:
    """Return the seeds whose last recorded load matches the manifest and is still there."""
    if target is None:
        return set()
    loads = _read(project_dir).get(target, {})
    return {
        uid
        for uid, props in nodes.items()
        if props.get("resource_type") == "seed"
        and (fingerprint := seed_fingerprint(props)) is not None
        and loads.get(uid) == fingerprint
        and _can_be_read(props.get("relation_name"), runtime)
    }


def _can_be_read(relation: str | None, runtime: Any) -> bool:
    """Whether the query engine still finds a seed's table; True when there is none to ask."""
    if not relation:
        return True
    try:
        engine = resolve_capability("query_engine", runtime=runtime)
        if engine is None:
            return True
        engine.provider.execute(f"SELECT 1 FROM {relation} WHERE 1 = 0")
    except Exception as exc:
        # Whatever the engine's reason, loading the seed again is always safe.
        logger.info("dbt_seed_table_unreadable", relation=relation, error=str(exc))
        return False
    return True


def record_seed_loads(
    project_dir: Path,
    target: str | None,
    nodes: Mapping[str, Mapping[str, Any]],
    loaded: Iterable[str],
) -> None:
    """Record the fingerprints of seeds that just loaded successfully."""
    if target is None:
        return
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
        with exclusive_lock(path):
            data = _read(project_dir)
            data.setdefault(target, {}).update(fingerprints)
            fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".seed-loads-", suffix=".json")
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(data, handle, indent=2, sort_keys=True)
            Path(tmp).replace(path)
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

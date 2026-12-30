"""What Iceberg tables take up in storage, and joining their small files.

Backs the ``TableSizeStore`` capability. The files a table uses now come from
its current snapshot; everything else under its location comes from one
complete listing of the warehouse, so hundreds of tables cost one listing and
one metadata read each.
"""

from __future__ import annotations

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from phlo.capabilities import resolve_capability
from phlo.capabilities.interfaces import LakeSize, TableSize
from phlo.exceptions import PhloConfigError
from phlo.logging import get_logger
from pyiceberg.exceptions import NoSuchTableError

from phlo_iceberg.catalog import get_catalog
from phlo_iceberg.settings import get_settings
from phlo_iceberg.storage import storage_path_key

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable

logger = get_logger(__name__)

_READERS = 8


@dataclass
class _Current:
    """The files the newest version of a table uses."""

    name: str
    location: str
    sizes: dict[str, int] = field(default_factory=dict)


@dataclass
class _Beside:
    """What a listing found under a table's location that its newest version does not use."""

    old_bytes: int = 0
    old_files: int = 0
    freeable_bytes: int = 0
    notes_bytes: int = 0


def _current(name: str, ref: str) -> _Current | str | None:
    """Read one table; None when it is gone, and a sentence when it cannot be read."""
    try:
        table = get_catalog(ref=ref).load_table(name)
        found = _Current(name=name, location=table.location())
        snapshot = table.current_snapshot()
        for manifest in snapshot.manifests(table.io) if snapshot else []:
            for entry in manifest.fetch_manifest_entry(table.io):
                file = entry.data_file
                found.sizes[storage_path_key(str(file.file_path))] = int(file.file_size_in_bytes)
    except NoSuchTableError:
        return None
    except Exception as exc:  # noqa: BLE001  # reason: one broken table must not hide the others
        logger.warning("iceberg_table_size_unavailable", table_name=name, error=str(exc))
        return f"{name} could not be read: {exc}"
    return found


def _roots(warehouse: str, tables: Iterable[_Current], *, whole: bool) -> list[str]:
    """What to list: the whole warehouse, and each table that is not in it."""
    inside = storage_path_key(warehouse) + "/"
    outside = [
        table.location
        for table in tables
        if not whole or not storage_path_key(table.location).startswith(inside)
    ]
    return [*([warehouse] if whole else []), *outside]


def _owner(key: str, locations: dict[str, str]) -> tuple[str, str] | None:
    """The table whose location holds ``key``, and the rest of the path."""
    end = key.rfind("/")
    while end > 0:
        if (table := locations.get(key[:end])) is not None:
            return table, key[end + 1 :]
        end = key.rfind("/", 0, end)
    return None


def lake_size(
    resource: Any, *, ref: str, older_than_hours: int, table_names: Collection[str] | None
) -> LakeSize:
    """Measure the tables of one ref; see ``TableSizeStore.lake_size``."""
    whole = table_names is None
    names = resource.list_table_names(override_ref=ref) if whole else sorted(set(table_names or ()))
    with ThreadPoolExecutor(max_workers=_READERS) as pool:
        read = list(pool.map(lambda name: _current(name, ref), names))
    tables = [one for one in read if isinstance(one, _Current)]
    problems = [one for one in read if isinstance(one, str)]

    cutoff = datetime.now(UTC) - timedelta(hours=older_than_hours)
    locations = {storage_path_key(table.location): table.name for table in tables}
    used = {key for table in tables for key in table.sizes}
    beside: dict[str, _Beside] = defaultdict(_Beside)
    loose_bytes = loose_files = 0
    listed = True
    for root in _roots(get_settings().warehouse_path, tables, whole=whole):
        inventory = resource.inventory_owned_prefix(location=root, retention_cutoff=cutoff)
        if not inventory.complete:
            listed = False
            problems.append(f"The files in {root} could not be listed: {inventory.failure}")
            continue
        for item in inventory.objects:
            key = storage_path_key(item.identity)
            if key in used:
                continue
            size = int(item.size_bytes or 0)
            owner = _owner(key, locations)
            if owner is None:
                loose_bytes += size
                loose_files += 1
                continue
            found = beside[owner[0]]
            if owner[1].startswith("metadata/"):
                found.notes_bytes += size
                continue
            found.old_bytes += size
            found.old_files += 1
            if item.modified_at is not None and item.modified_at < cutoff:
                found.freeable_bytes += size
    return LakeSize(
        tables=tuple(_size(table, beside[table.name] if listed else None) for table in tables),
        # A table that could not be read owns some of these, so then nobody knows.
        loose_bytes=loose_bytes if whole and not problems else None,
        loose_files=loose_files if whole and not problems else None,
        problems=tuple(problems),
    )


def _size(table: _Current, beside: _Beside | None) -> TableSize:
    now = TableSize(table=table.name, bytes=sum(table.sizes.values()), files=len(table.sizes))
    if beside is None:
        return now
    return replace(
        now,
        old_bytes=beside.old_bytes,
        old_files=beside.old_files,
        freeable_bytes=beside.freeable_bytes,
        notes_bytes=beside.notes_bytes,
    )


def join_small_files(resource: Any, *, table_name: str, ref: str) -> None:
    """Compact the table through the installed maintenance executor."""
    executor = resolve_capability("maintenance_executor")
    if executor is None:
        raise PhloConfigError(
            message="No query engine that can join small files is installed",
            suggestions=["Add a service that runs table maintenance"],
        )
    result = resource.compact(
        table_name=table_name, override_ref=ref, executor=executor.provider.for_ref(ref)
    )
    if str(result.get("status")) in {"failed", "blocked"}:
        failure = result.get("failure") or {}
        raise RuntimeError(str(failure.get("message") or "the small files could not be joined"))

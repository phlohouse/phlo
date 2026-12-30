"""The tables' share: their sizes, their small files and their old versions.

Every step goes through what the project's table store says it can do
(``TableSizeStore``, ``RetentionTableStore``); no table format is named here.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Any

from phlo.capabilities.interfaces import RetentionTableStore, TableSize, TableSizeStore
from phlo.capabilities.resolver import resolve_capability
from phlo.exceptions import PhloConfigError
from phlo.logging_context import get_logger

if TYPE_CHECKING:
    from collections.abc import Collection, Sequence

logger = get_logger(__name__)

# How long old versions are kept unless someone asks for something else.
KEEP_DAYS = 7
# Many files that are small on average make a table slow to read. A few do not.
_MANY_FILES = 10
_SMALL_BYTES = 16 * 1024 * 1024


def table_store() -> TableSizeStore:
    """The project's table store; PhloConfigError when it cannot say what tables take up."""
    found = resolve_capability("table_store")
    if found is None:
        raise PhloConfigError(message="This project has no table store")
    if not isinstance(found.provider, TableSizeStore):
        raise PhloConfigError(
            message=f"The table store {found.name} cannot say how much space its tables take"
        )
    return found.provider


def has_small_files(table: TableSize) -> bool:
    """Whether joining the table's files is worth it."""
    return table.files >= _MANY_FILES and table.bytes / table.files < _SMALL_BYTES


def _row(table: TableSize) -> dict[str, Any]:
    return {**asdict(table), "small_files": has_small_files(table)}


def lake_report(keep_days: int = KEEP_DAYS) -> dict[str, Any]:
    """What every table takes up, largest first."""
    size = table_store().lake_size(older_than_hours=keep_days * 24)
    rows = sorted(
        (_row(table) for table in size.tables),
        key=lambda row: (-(row["bytes"] + (row["old_bytes"] or 0)), row["table"]),
    )
    return {
        "keep_days": keep_days,
        "tables": rows,
        "loose_bytes": size.loose_bytes,
        "loose_files": size.loose_files,
        "one_history": size.one_history,
        "problems": list(size.problems),
    }


@dataclass(slots=True)
class Tidied:
    """What tidying did to one table, or would do."""

    table: str
    status: str
    files_before: int
    files_after: int | None = None
    bytes_before: int | None = None
    bytes_after: int | None = None
    # What goes when old versions are deleted; None when nobody can tell beforehand.
    old_bytes_removed: int | None = None
    notes: tuple[str, ...] = ()


def _all_bytes(table: TableSize) -> int | None:
    if table.old_bytes is None:
        return None
    return table.bytes + table.old_bytes + (table.notes_bytes or 0)


def tidy_report(names: Sequence[str], *, keep_days: int, check: bool) -> dict[str, Any]:
    """Join the tables' small files and delete their versions older than ``keep_days``.

    One table that fails is reported and does not stop the others. With
    ``check``, nothing changes. Raises LookupError for a table that is not there,
    or for a name without its schema that more than one table has.
    """
    store = table_store()
    names = _meant(names, store.list_table_names())
    before = _sizes(store, names, keep_days)
    if missing := sorted(set(names) - set(before)):
        raise LookupError(f"There is no table called {', '.join(missing)}")
    done = [_tidy(store, before[name], keep_days=keep_days, check=check) for name in before]
    if not check:
        after = _sizes(store, names, keep_days)
        for one in done:
            if (now := after.get(one.table)) is not None:
                one.files_after, one.bytes_after = now.files, _all_bytes(now)
    return {"keep_days": keep_days, "check": check, "tables": [asdict(one) for one in done]}


def _meant(names: Sequence[str], tables: Collection[str]) -> list[str]:
    """The full names of the tables meant. A name may leave its schema out, or add its catalogue."""
    meant: dict[str, None] = {}
    missing: set[str] = set()
    for name in names:
        found = (
            [table for table in tables if table == name]
            or [table for table in tables if name.endswith(f".{table}")]
            or [table for table in tables if table.endswith(f".{name}")]
        )
        if len(found) > 1:
            raise LookupError(
                f"{name} could be {' or '.join(sorted(found))}. Name it with its schema"
            )
        if found:
            meant[found[0]] = None
        else:
            missing.add(name)
    if missing:
        raise LookupError(f"There is no table called {', '.join(sorted(missing))}")
    return list(meant)


def _sizes(store: TableSizeStore, names: Sequence[str], keep_days: int) -> dict[str, TableSize]:
    found = store.lake_size(older_than_hours=keep_days * 24, table_names=names)
    if found.problems:
        raise RuntimeError(" ".join(found.problems))
    return {table.table: table for table in found.tables}


def _tidy(store: TableSizeStore, table: TableSize, *, keep_days: int, check: bool) -> Tidied:
    result = Tidied(
        table=table.table,
        status="planned" if check else "tidied",
        files_before=table.files,
        bytes_before=_all_bytes(table),
    )
    notes: list[str] = []
    try:
        if table.files > 1 and not check:
            store.join_small_files(table_name=table.table)
        if isinstance(store, RetentionTableStore):
            expired = store.expire_history(
                table_name=table.table, older_than_hours=keep_days * 24, dry_run=check
            )
            result.old_bytes_removed = expired.get("bytes_removed")
            if expired.get("detail"):
                notes.append(str(expired["detail"]))
            if expired.get("status") in {"failed", "blocked"}:
                result.status = "failed"
        if result.old_bytes_removed is None and check:
            result.old_bytes_removed = table.freeable_bytes
    except Exception as exc:  # noqa: BLE001  # reason: the other tables still get their turn
        logger.warning("table_tidy_failed", table_name=table.table, error=str(exc))
        result.status = "failed"
        notes.append(str(exc))
    result.notes = tuple(notes)
    return result

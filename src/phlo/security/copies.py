"""Copies of tables outside the lakehouse, and which of them the rules have overtaken.

An export or a published table leaves out what ``access_policies`` hide on the day that it is
made. No engine applies the rules to it afterwards, so a rule that comes later changes
nothing there until it is made again. Whatever makes copies says here what it
left out. This module knows no engine and no destination.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from phlo.security.access_policy import AccessPolicies, TableAccessPolicy, combined

FOLDER = Path(".phlo/copies")
_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
# As many partitions as a command can name and still be read.
_NAMED = 3


@dataclass(frozen=True, slots=True)
class Copied:
    """What was read of one table for a copy, and what was left out of it."""

    table: str
    # What is shown for each column instead of its values, or None for the values.
    columns: Mapping[str, str | None]
    row_filter: str | None = None

    @classmethod
    def under(cls, policy: TableAccessPolicy | None, table: str, columns: Sequence[str]) -> Copied:
        """What ``policy`` leaves of ``columns`` for someone whom phlo does not know."""
        masks = {} if policy is None else {k.lower(): v for k, v in policy.column_masks.items()}
        return cls(
            table,
            {column: masks.get(column.lower()) for column in columns},
            None if policy is None else policy.row_filter,
        )


@dataclass(frozen=True, slots=True)
class Copy:
    """One copy as it was last made: all that it holds, and how to make it again."""

    # What people call it, such as "The export orders".
    name: str
    holds: Sequence[Copied]
    made: str
    asset: str | None = None
    partition: str | None = None
    # Whether whoever wrote it chose to leave nothing out.
    on_purpose: bool = False
    # Whether each run adds files and leaves the ones before.
    keeps_earlier: bool = False


def note_copy(
    root: Path,
    name: str,
    holds: Iterable[Copied],
    *,
    asset: str | None = None,
    partition: str | None = None,
    on_purpose: bool = False,
    keeps_earlier: bool = False,
) -> None:
    """Record that the copy ``name`` was made, in place of what was recorded of it before."""
    made = datetime.now(UTC).date().isoformat()
    copy = Copy(name, list(holds), made, asset, partition, on_purpose, keeps_earlier)
    folder = root / FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    which = hashlib.sha256(json.dumps([name, partition]).encode()).hexdigest()[:32]
    path = folder / f"{which}.json"
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(asdict(copy), sort_keys=True), encoding="utf-8")
    temporary.replace(path)


def copies(root: Path) -> list[Copy]:
    """Every copy that was recorded, by name and partition."""
    found = []
    for path in (root / FOLDER).glob("*.json"):
        try:
            record: Any = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(record, dict):
                raise ValueError("it is no record of a copy")
            holds = [Copied(**one) for one in record.pop("holds")]
            found.append(Copy(holds=holds, **record))
        except (OSError, ValueError, TypeError, KeyError) as exc:
            raise ValueError(f"{path} cannot be read, so its copy is unknown: {exc}") from exc
    return sorted(found, key=lambda copy: (copy.name, copy.partition or ""))


def overtaken(
    policies: AccessPolicies | None, made: Iterable[Copy], table: str | None = None
) -> list[str]:
    """What to say of each copy that still shows what ``policies`` hide by now.

    With ``table`` (``schema.name``) only of copies of that one.
    """
    groups: dict[tuple[str, str, tuple[str, ...]], list[Copy]] = {}
    for copy in made:
        for copied in copy.holds:
            if table is not None and not _same(copied.table, table):
                continue
            if about := _hidden_since(policies, copied):
                groups.setdefault((copy.name, copied.table, tuple(about)), []).append(copy)
    return [_said(table, about, found) for (_, table, about), found in groups.items()]


def _same(one: str, other: str) -> bool:
    """Whether two names can be of one table; the shorter says less of where it is."""
    ends = zip(reversed(one.lower().split(".")), reversed(other.lower().split(".")), strict=False)
    return all(left == right for left, right in ends)


def _hidden_since(policies: AccessPolicies | None, copied: Copied) -> list[str]:
    parts = copied.table.split(".")
    policy = combined(
        entry
        for entry in (policies.tables if policies is not None else ())
        if _same(copied.table, entry.table)
        and (len(parts) < 3 or entry.catalog is None or entry.catalog.lower() == parts[0].lower())
    )
    if policy is None:
        return []
    now = Copied.under(policy, copied.table, list(copied.columns))
    changed = [
        column
        for column, mask in now.columns.items()
        if mask is not None and mask != copied.columns[column]
    ]
    if now.row_filter is not None and now.row_filter != copied.row_filter:
        changed.append("the rows")
    return changed


def _said(table: str, about: Sequence[str], found: Sequence[Copy]) -> str:
    last = max(found, key=lambda copy: copy.made)
    partitions = [copy.partition for copy in found if copy.partition]
    name = f"{last.name} ({len(partitions)} partitions)" if len(partitions) > 1 else last.name
    what = about[0] if len(about) == 1 else f"{', '.join(about[:-1])} and {about[-1]}"
    if last.on_purpose:
        return f"{name} shows {what} in {table} to whoever reads it, because its code says so."
    said = f"{name} was made on {last.made}, before the current rules for {what} in {table}."
    again = (
        f" To make it again, run {_command(last.asset, partitions)}."
        if last.asset
        else " Make it again to apply them."
    )
    earlier = " Its earlier files stay until someone deletes them." if last.keeps_earlier else ""
    return said + again + earlier


def _every_day(partitions: Sequence[str]) -> bool:
    """Whether these are days with none left out between the first and the last."""
    if not all(_DAY.fullmatch(one) for one in partitions):
        return False
    try:
        days = {date.fromisoformat(one) for one in partitions}
    except ValueError:
        return False
    return (max(days) - min(days)).days + 1 == len(days)


def _command(asset: str, partitions: Sequence[str]) -> str:
    if not partitions:
        return f"phlo run {asset}"
    if len(partitions) > _NAMED and _every_day(partitions):
        return f"phlo run {asset} --partition-range {min(partitions)}..{max(partitions)}"
    return f"phlo run {asset} --partition {','.join(partitions)}"

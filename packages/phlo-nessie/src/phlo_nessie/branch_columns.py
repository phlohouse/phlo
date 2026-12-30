"""Compares a table's columns on two branches, and merges the ones that somebody chose.

Nessie knows only that both sides changed a table. The columns are in the table's own files,
so these are read through the project's table store. A chosen mix of columns is written on
branches that nobody else uses, and Nessie then merges that content. Anything that changed
meanwhile stops it.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol
from uuid import uuid4

from phlo.capabilities import TableRevisionStore, resolve_capability
from phlo.capabilities.table_branches import (
    BranchedColumn,
    BranchesUnavailable,
    BranchMoved,
    BranchPoint,
    BranchRefused,
    ColumnChoice,
    ColumnDifference,
    TableDifference,
)

_MOST_DIFFERENCES = 500
_READ_SECONDS = 5


class Nessie(Protocol):
    """What this needs of :class:`phlo_nessie.table_branches.NessieBranches`."""

    async def point(self, name: str) -> BranchPoint | None: ...
    async def create(self, name: str, at: BranchPoint) -> BranchPoint: ...
    async def remove(self, scratch: str) -> None: ...
    async def content(self, at: BranchPoint, table: str) -> dict[str, Any]: ...


@dataclass(frozen=True)
class ChosenColumns:
    """The tables with the chosen columns, on branches of their own."""

    branches: Nessie
    scratch: tuple[str, ...]
    key_merge_modes: tuple[dict[str, Any], ...]

    async def close(self) -> None:
        """Delete the branches that held the chosen columns."""
        for name in reversed(self.scratch):
            await self.branches.remove(name)

    async def confirm(self, merged: BranchPoint) -> None:
        """Check that the merged branch really has each table as it was chosen."""
        for mode in self.key_merge_modes:
            table = ".".join(mode["key"]["elements"])
            if await self.branches.content(merged, table) != mode["resolvedContent"]:
                raise BranchMoved(
                    f"Nessie merge did not apply the verified per-column schema for {table}."
                )


def _parts(table: str) -> tuple[str, ...]:
    parts = tuple(table.split("."))
    if not all(parts):
        raise BranchRefused(f"Invalid table name: {table!r}.")
    return parts


def _load(ref: str, tables: Iterable[str]) -> dict[str, Any]:
    store = resolve_capability("table_store")
    if store is None or not isinstance(store.provider, TableRevisionStore):
        raise BranchesUnavailable("The project's table store cannot read a table on a branch.")
    catalog = store.provider.get_catalog(override_ref=ref)
    return {table: catalog.load_table(_parts(table)) for table in tables}


def _definition(field: Any) -> dict[str, Any]:
    if not getattr(field.field_type, "is_primitive", False):
        raise BranchRefused("Nested Iceberg fields cannot be schema-resolved.")
    return {
        "field_id": field.field_id,
        "name": field.name,
        "field_type": field.field_type,
        "type": str(field.field_type),
        "required": field.required,
        "doc": field.doc,
    }


def _fields(table: Any) -> dict[str, dict[str, Any]]:
    definitions = [_definition(field) for field in table.schema().fields]
    if len({field["name"] for field in definitions}) != len(definitions) or len(
        {field["field_id"] for field in definitions}
    ) != len(definitions):
        raise BranchRefused("Duplicate Iceberg field identities are unsupported.")
    return {field["name"]: field for field in definitions}


def _column(field: Mapping[str, Any] | None) -> BranchedColumn | None:
    if field is None:
        return None
    return BranchedColumn(
        field_id=field["field_id"],
        name=field["name"],
        type=field["type"],
        required=field["required"],
        doc=field["doc"],
    )


def _columns_at(ref: str, table: str, content: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    if content.get("type") != "ICEBERG_TABLE":
        raise BranchMoved("Schema comparison requires Iceberg table content on both branches.")
    location = content.get("metadataLocation")
    if not isinstance(location, str) or not location:
        raise BranchMoved("Pinned table metadata location is unavailable.")
    try:
        found = _load(ref, [table])[table]
    except BranchesUnavailable:
        raise
    except Exception as exc:
        raise BranchesUnavailable("The scoped branch table schema is unavailable.") from exc
    if found.metadata_location != location:
        raise BranchMoved("Provider table metadata no longer matches the pinned branch revision.")
    return _fields(found)


async def column_differences(
    branches: Nessie, source: BranchPoint, target: BranchPoint, table: str
) -> TableDifference:
    """How the table differs, unless it moved on while it was read."""
    _parts(table)
    on_source, on_target = await asyncio.gather(
        branches.content(source, table), branches.content(target, table)
    )
    try:
        left, right = await asyncio.wait_for(
            asyncio.gather(
                asyncio.to_thread(_columns_at, source.name, table, on_source),
                asyncio.to_thread(_columns_at, target.name, table, on_target),
            ),
            timeout=_READ_SECONDS,
        )
    except TimeoutError as exc:
        raise BranchesUnavailable(
            "Branch schema comparison exceeded the read time budget."
        ) from exc
    both = [
        ColumnDifference(name, _column(left.get(name)), _column(right.get(name)))
        for name in sorted(left.keys() | right.keys())
    ]
    found = [column for column in both if column.source != column.target]
    if len(found) > _MOST_DIFFERENCES:
        raise BranchesUnavailable("Schema differences exceed the 500-column decision limit.")
    return TableDifference(tuple(found), _same_rows(on_source, on_target))


def _same_rows(source: Mapping[str, Any], target: Mapping[str, Any]) -> bool:
    snapshot = source.get("snapshotId")
    return (
        _same_table(source, target)
        and isinstance(snapshot, int)
        and snapshot == target.get("snapshotId")
    )


def _same_table(source: Mapping[str, Any], target: Mapping[str, Any]) -> bool:
    """Two tables of one name, each made on its own branch, can share a snapshot's number."""
    name = source.get("id")
    return isinstance(name, str) and bool(name) and name == target.get("id")


def _require_same_data(table: str, source: Mapping[str, Any], target: Mapping[str, Any]) -> None:
    if source.get("type") != "ICEBERG_TABLE" or target.get("type") != "ICEBERG_TABLE":
        raise BranchMoved(f"Schema resolution is only supported for Iceberg tables: {table}.")
    if not _same_table(source, target):
        raise BranchMoved(f"Iceberg content IDs differ for {table}.")
    if not _same_rows(source, target):
        raise BranchMoved(
            f"{table} has different rows on the two branches, so a choice of columns "
            "can't bring them together."
        )


def _require_same_identities(
    source: Mapping[str, dict[str, Any]], target: Mapping[str, dict[str, Any]]
) -> None:
    target_names = {field["field_id"]: name for name, field in target.items()}
    for name, field in source.items():
        if (name in target and target[name]["field_id"] != field["field_id"]) or (
            target_names.get(field["field_id"], name) != name
        ):
            raise BranchRefused("Changed or duplicate Iceberg field identities are unsupported.")


def _wanted(
    choice: ColumnChoice,
    source: Mapping[str, dict[str, Any]],
    target: Mapping[str, dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """The columns the table gets: the target's, with each different one from its chosen side."""
    _require_same_identities(source, target)
    compared = ("field_id", "type", "required", "doc")
    differing = {
        name
        for name in source.keys() | target.keys()
        if name not in source
        or name not in target
        or any(source[name][item] != target[name][item] for item in compared)
    }
    if set(choice.columns) != differing or not set(choice.columns.values()) <= {"source", "target"}:
        raise BranchRefused(
            "Schema decision fields must exactly match differing top-level fields "
            f"for {choice.table}."
        )
    wanted = dict(target)
    for name, side in choice.columns.items():
        chosen = source if side == "source" else target
        if name in chosen:
            wanted[name] = chosen[name]
        else:
            wanted.pop(name, None)
    return wanted


def _apply(table: Any, wanted: Mapping[str, dict[str, Any]]) -> None:
    current = _fields(table)
    with table.update_schema(allow_incompatible_changes=True) as update:
        for name in sorted(current.keys() - wanted.keys()):
            update.delete_column(name)
        for name in sorted(wanted.keys() - current.keys()):
            field = wanted[name]
            update.add_column(
                name, field["field_type"], doc=field["doc"], required=field["required"]
            )
        for name in sorted(current.keys() & wanted.keys()):
            before, after = current[name], wanted[name]
            if before["type"] != after["type"] or before["doc"] != after["doc"]:
                update.update_column(name, field_type=after["field_type"], doc=after["doc"])
            if before["required"] and not after["required"]:
                update.make_column_optional(name)
            elif after["required"] and not before["required"]:
                update.update_column(name, required=True)


async def prepare_columns(
    branches: Nessie,
    source: BranchPoint,
    target: BranchPoint,
    choices: Sequence[ColumnChoice],
) -> ChosenColumns:
    """Write the chosen columns on branches of their own, ready for a merge."""
    tables = [choice.table for choice in choices]
    if not tables or len(tables) != len(set(tables)):
        raise BranchRefused("Requested schema keys must be non-empty and unique.")
    for table in tables:
        _parts(table)
    pinned: dict[str, dict[str, Any]] = {}
    for table in tables:
        on_source, pinned[table] = await asyncio.gather(
            branches.content(source, table), branches.content(target, table)
        )
        _require_same_data(table, on_source, pinned[table])

    scratch: list[str] = []
    try:
        for side in (source, target):
            name = f"phlo-schema-resolution-{uuid4().hex}"
            scratch.append(name)
            await branches.create(name, side)
        source_tables, chosen_tables = await asyncio.gather(
            asyncio.to_thread(_load, scratch[0], tables),
            asyncio.to_thread(_load, scratch[1], tables),
        )
        # Look at every table before the first one changes.
        wanted = {
            choice.table: _wanted(
                choice, _fields(source_tables[choice.table]), _fields(chosen_tables[choice.table])
            )
            for choice in choices
        }
        for table in tables:
            await asyncio.to_thread(_apply, chosen_tables[table], wanted[table])
        resolved = await branches.point(scratch[1])
        if resolved is None:
            raise BranchMoved("Nessie lost the branch with the chosen columns.")
        contents = await asyncio.gather(*(branches.content(resolved, table) for table in tables))
    except BaseException:
        await ChosenColumns(branches, tuple(scratch), ()).close()
        raise
    return ChosenColumns(
        branches,
        tuple(scratch),
        tuple(
            {
                "key": {"elements": list(_parts(table))},
                "mergeBehavior": "NORMAL",
                "expectedTargetContent": pinned[table],
                "resolvedContent": content,
            }
            for table, content in zip(tables, contents, strict=True)
        ),
    )

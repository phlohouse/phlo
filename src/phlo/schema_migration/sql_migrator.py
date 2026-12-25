"""Schema migrations for a table store that changes its tables with SQL.

The plan, the refusals and the events are the same for every such store. A store
says what its tables look like, which changes it can make, and how it makes them.
"""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping
from dataclasses import asdict, replace
from typing import Any, ClassVar

from phlo.capabilities.specs import FieldSpec, NormalizedSchema, SchemaChange, SchemaMigrationPlan
from phlo.hooks.emitters import SchemaMigrationEventContext, SchemaMigrationEventEmitter
from phlo.logging import get_logger
from phlo.schema_migration.planning import (
    SchemaMigrationInstructions,
    SchemaPlanningPolicy,
    classify_schema_change,
    decimal_size,
    is_lossless_widening,
    plan_schema_migration,
)

logger = get_logger(__name__)

# What each kind of change is in SQL. Renames come first, so that a later change
# finds the column under its new name, and required columns last.
_ORDER = (
    "rename",
    "add",
    "drop",
    "widen_type",
    "nullability_relaxed",
    "nullability_tightened",
)

_INTEGER = re.compile(r"(u?)int(8|16|32|64)")


def keeps_every_value(current: str, desired: str) -> bool:
    """Whether a column can change its type in place and every value stays the same."""
    if (current, desired) == ("date", "timestamptz"):
        # The moment that a date becomes depends on the reader's time zone.
        return False
    old, new = decimal_size(current), decimal_size(desired)
    if old and new:
        return old != new and old[1] <= new[1] and old[0] - old[1] <= new[0] - new[1]
    small, large = _INTEGER.fullmatch(current), _INTEGER.fullmatch(desired)
    if small and large:
        room = int(large[2]) - int(small[2])
        return room > 0 and (small[1] == large[1] or not large[1])
    if small and desired == "float64":
        return int(small[2]) <= 32
    return is_lossless_widening(current, desired)


class SqlSchemaMigrator(ABC):
    """A ``SchemaMigrator`` for a store with ``ALTER TABLE``."""

    # The name of the table store, and what people call it.
    store: ClassVar[str]
    label: ClassVar[str]
    policy: ClassVar[SchemaPlanningPolicy]

    @abstractmethod
    def current_schema(self, table_name: str) -> NormalizedSchema | None:
        """Return the table's columns, or None when there is no such table."""

    @abstractmethod
    def make_changes(self, plan: SchemaMigrationPlan) -> None:
        """Change the table as planned, after ``refuse_rows_that_do_not_fit``."""

    @abstractmethod
    def versions(self, table_name: str, limit: int) -> list[dict[str, Any]]:
        """Return the versions of a table that exists, newest first."""

    def get_schema_history(self, *, table_name: str, limit: int = 10) -> list[dict[str, Any]]:
        """Return the table's versions, newest first, or raise LookupError without a table."""
        self._columns(table_name)
        return self.versions(table_name, limit)

    def _columns(self, table_name: str) -> NormalizedSchema:
        schema = self.current_schema(table_name)
        if schema is None:
            raise LookupError(f"Table does not exist: {table_name}")
        return schema

    def stored_dtype(self, dtype: str) -> str:
        """The dtype that a column declared as ``dtype`` has in this store."""
        return dtype

    def supported_changes(self) -> set[str]:
        """Return the kinds of change that ``apply_plan`` can make."""
        return set(_ORDER)

    def classify_change(self, change_type: str, **details: Any) -> str:
        """Classify a change as ``safe``, ``warning`` or ``breaking`` on this store."""
        return classify_schema_change(change_type, policy=self.policy, **details)

    def diff_schema(
        self,
        *,
        table_name: str,
        desired: NormalizedSchema,
        instructions: SchemaMigrationInstructions | None = None,
    ) -> SchemaMigrationPlan:
        """Plan what makes the table's columns those of ``desired``.

        Raises LookupError when there is no such table.
        """
        current = self._columns(table_name)
        dtypes = {field.name: field.dtype for field in current.fields}
        for old, new in (instructions.renames if instructions else {}).items():
            dtypes.setdefault(new, dtypes.get(old, ""))
        plan = plan_schema_migration(
            table_name=table_name,
            current=current,
            desired=NormalizedSchema(
                fields=[self._as_stored(field, dtypes) for field in desired.fields]
            ),
            policy=self.policy,
            instructions=instructions,
        )
        self._emit("planned", plan, plan.changes)
        return plan

    def _as_stored(self, field: FieldSpec, current: Mapping[str, str]) -> FieldSpec:
        """The declared column as this store would hold it.

        A load holds a Decimal column as a float. A column that something else
        made a decimal is compared as one.
        """
        if decimal_size(field.dtype) and not decimal_size(current.get(field.name, "")):
            return replace(field, dtype=self.stored_dtype("float64"))
        return replace(field, dtype=self.stored_dtype(field.dtype))

    def apply_plan(self, *, plan: SchemaMigrationPlan, approved: bool = False) -> dict[str, Any]:
        """Make the planned changes.

        Raises ValueError, before anything changes, for a breaking plan without
        approval, for a change this store cannot make, and for rows that do not fit.
        """
        if plan.requires_approval and not approved:
            raise ValueError(
                f"Plan for {plan.table_name} contains breaking changes and requires approval."
            )
        for change in plan.changes:
            if change.change_type == "narrow_type":
                raise ValueError(
                    f"Column {change.field_name} can't change from {change.old_value} to "
                    f"{change.new_value}. {refused_type_change(self.label)}"
                )
            if change.change_type not in self.supported_changes():
                raise ValueError(f"Unsupported {self.label} schema change: {change.change_type}")
            if change.new_default is not None:
                raise ValueError(
                    f"Column {change.field_name} has a default value, which a migration does not "
                    "set. Add it without one, then fill it in."
                )
        if plan.changes:
            self.make_changes(plan)
        applied = [f"{change.change_type}:{change.field_name}" for change in in_order(plan)]
        logger.info(
            "schema_migration_applied",
            table_store=self.store,
            table_name=plan.table_name,
            applied_count=len(applied),
            changes=applied,
        )
        self._emit("applied", plan, in_order(plan))
        return {"status": "applied", "applied_count": len(applied), "changes_applied": applied}

    def _emit(self, status: str, plan: SchemaMigrationPlan, changes: list[SchemaChange]) -> None:
        SchemaMigrationEventEmitter(
            SchemaMigrationEventContext(table_name=plan.table_name, tags={"backend": self.store})
        ).emit(
            status=status,
            classification=plan.classification,
            change_count=len(changes),
            changes=[asdict(change) for change in changes],
        )


def in_order(plan: SchemaMigrationPlan) -> list[SchemaChange]:
    """The changes of a plan in the order in which they can be made."""
    return sorted(plan.changes, key=lambda change: _ORDER.index(change.change_type))


def refused_type_change(label: str) -> str:
    """What to do instead of a type change that the store called ``label`` can't make."""
    return (
        f"{label} can't make this type change without losing values: add a column of the new "
        "type, fill it from the old one, and drop the old one later."
    )


def refuse_rows_that_do_not_fit(
    plan: SchemaMigrationPlan, holds: Callable[[str | None], bool]
) -> None:
    """Raise ValueError when existing rows have no value for a column that needs one.

    ``holds`` says whether the table has a row that is null in the given column,
    or any row at all for None. It is asked about columns under their old names.
    """
    required = [c.field_name for c in plan.changes if c.change_type == "add" and not c.new_nullable]
    if required and holds(None):
        raise ValueError(
            f"Existing rows of {plan.table_name} hold no value for {', '.join(required)}, so it "
            "can't be added as required. Add it as nullable, fill it in, then make it required."
        )
    old_names = {c.new_value: c.old_value for c in plan.changes if c.change_type == "rename"}
    for change in plan.changes:
        column = old_names.get(change.field_name) or change.field_name
        if change.change_type == "nullability_tightened" and holds(column):
            raise ValueError(
                f"Column {column} holds nulls, so it cannot become required. "
                "Fill them in first, or keep the column nullable in the schema."
            )


__all__ = [
    "SqlSchemaMigrator",
    "in_order",
    "keeps_every_value",
    "refuse_rows_that_do_not_fit",
    "refused_type_change",
]

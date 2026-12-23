"""Compare one table on two copies of the lake with SQL both engines run.

With a key, rows are matched and counted as added, removed or changed. Without
one, only whole rows can be told apart, so a changed row counts as one removed
and one added. The SQL is standard (``IS DISTINCT FROM``, ``EXCEPT ALL``,
``TRY_CAST``), and all column facts come from the engine's
``RelationColumnsEngine`` answer.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from phlo.capabilities.interfaces import QueryRows
from phlo.helpers.sql import quote_identifier
from phlo.security.access_policy import AccessPolicies, policy_for_table

MASKED = "(masked)"
# Sums of floating point numbers depend on the order rows are read in, so two
# correct builds of one model can differ in the last digits.
_FLOAT_TOLERANCES = {
    "double": "1e-9",
    "float8": "1e-9",
    "real": "1e-6",
    "float": "1e-6",
    "float4": "1e-6",
}
# Digits after the first one that rows without a key are compared on, for the same reason.
_FLOAT_DIGITS = {"double": 11, "float8": 11, "real": 5, "float": 5, "float4": 5}


class ComparingEngine(Protocol):
    """What comparing needs from a query engine."""

    def query(self, sql: str) -> QueryRows: ...

    def relation_columns(self, catalog: str, schema: str, table: str) -> list[tuple[str, str]]: ...


@dataclass(slots=True)
class TableComparison:
    """How one table differs between the live copy and the try.

    ``changed`` is None when rows could not be matched on a key; ``note`` says
    why. ``rows_before`` is None for a table that is not in the live lake.
    """

    table: str
    rows_before: int | None = None
    rows_after: int | None = None
    added: int = 0
    removed: int = 0
    changed: int | None = None
    key: list[str] = field(default_factory=list)
    changed_columns: dict[str, int] = field(default_factory=dict)
    columns_added: list[str] = field(default_factory=list)
    columns_removed: list[str] = field(default_factory=list)
    columns_retyped: dict[str, list[str]] = field(default_factory=dict)
    note: str | None = None

    @property
    def same(self) -> bool:
        """Whether the try left this table exactly as it is live."""
        return self.rows_before is not None and not (
            self.added
            or self.removed
            or self.changed
            or self.columns_added
            or self.columns_removed
            or self.columns_retyped
        )


@dataclass(frozen=True, slots=True)
class _Column:
    name: str
    before: str
    after: str

    @property
    def retyped(self) -> bool:
        return self.before.lower() != self.after.lower()


def _distinct(new: str, old: str, kind: str) -> str:
    """SQL that is true when two values of type ``kind`` differ, nulls included."""
    test = f"{new} IS DISTINCT FROM {old}"
    tolerance = _FLOAT_TOLERANCES.get(kind.lower())
    if tolerance is None:
        return test
    size = f"greatest(abs({new}), abs({old}))"
    # An infinity is within any fraction of an infinity, so it has to be equal.
    close = f"{size} <= 1e308 AND abs({new} - {old}) <= {tolerance} * {size}"
    return f"({test} AND NOT coalesce({close}, FALSE))"


def _rounded(value: str, kind: str) -> str:
    """SQL for ``value`` without the last digits of a floating point number."""
    digits = _FLOAT_DIGITS.get(kind.lower())
    if digits is None:
        return value
    scale = f"power(10, floor(log10(abs({value}))))"
    return (
        f"CASE WHEN {value} = 0 OR abs({value}) > 1e30 THEN {value} "
        f"ELSE round({value} / {scale}, {digits}) * {scale} END"
    )


class _Sides:
    """The two sides of a comparison, as subqueries over their common columns."""

    def __init__(
        self,
        engine: ComparingEngine,
        relation: tuple[str, str],
        before_catalog: str,
        after_catalog: str,
    ) -> None:
        schema, table = relation
        self.engine = engine
        self.before_name = self._name(before_catalog, schema, table)
        self.after_name = self._name(after_catalog, schema, table)
        self.before = engine.relation_columns(before_catalog, schema, table)
        self.after = engine.relation_columns(after_catalog, schema, table)
        old = {name.lower(): (name, kind) for name, kind in self.before}
        self.common = [
            _Column(name, old[name.lower()][1], kind)
            for name, kind in self.after
            if name.lower() in old
        ]
        self._old_names = {key: name for key, (name, _) in old.items()}

    @staticmethod
    def _name(catalog: str, schema: str, table: str) -> str:
        return ".".join(quote_identifier(part) for part in (catalog, schema, table))

    def position(self, column: str) -> int | None:
        for index, item in enumerate(self.common):
            if item.name.lower() == column.lower():
                return index
        return None

    def select(self, side: str) -> str:
        """One side's common columns as ``c0, c1, ...``, in the new table's types.

        A column whose type changed also comes in its old type, as ``r0, ...``.
        A cast can round, so two values are the same only if they are in both.
        """
        parts = []
        for index, column in enumerate(self.common):
            new = old = quote_identifier(column.name)
            if side == "after":
                old = f"TRY_CAST({old} AS {column.before})"
            else:
                new = old = quote_identifier(self._old_names[column.name.lower()])
                if column.retyped:
                    new = f"TRY_CAST({new} AS {column.after})"
            parts.append(f"{new} AS c{index}")
            if column.retyped:
                parts.append(f"{old} AS r{index}")
        name = self.after_name if side == "after" else self.before_name
        return f"SELECT {', '.join(parts)} FROM {name}"

    def rows(self, side: str) -> str:
        """One side's rows as they are compared when no key can match them."""
        parts = []
        for index, column in enumerate(self.common):
            parts.append(f"{_rounded(f'c{index}', column.after)} AS c{index}")
            if column.retyped:
                parts.append(f"{_rounded(f'r{index}', column.before)} AS r{index}")
        return f"SELECT {', '.join(parts)} FROM ({self.select(side)}) s"

    def differs(self, index: int) -> str:
        """SQL that is true when column ``index`` differs between matched rows."""
        column = self.common[index]
        test = _distinct(f"n.c{index}", f"o.c{index}", column.after)
        if column.retyped:
            test = f"({test} OR {_distinct(f'n.r{index}', f'o.r{index}', column.before)})"
        return test

    def old_value(self, index: int) -> str:
        """The column that holds the live side's value ``index`` in the type it is stored in."""
        return f"r{index}" if self.common[index].retyped else f"c{index}"

    def matched(self, key: Sequence[int]) -> str:
        """Both sides joined on the key; ``present`` is null where a side has no row."""
        condition = " AND ".join(f"n.c{index} = o.c{index}" for index in key)
        return (
            f"(SELECT s.*, 1 AS present FROM ({self.select('after')}) s) n FULL OUTER JOIN "
            f"(SELECT s.*, 1 AS present FROM ({self.select('before')}) s) o ON {condition}"
        )

    def values(self, key: Sequence[int]) -> list[int]:
        return [index for index in range(len(self.common)) if index not in key]

    def number(self, sql: str) -> int:
        return int(self.engine.query(sql).rows[0][0] or 0)

    def has_empty(self, key: Sequence[int], side: str) -> bool:
        empty = " OR ".join(f"c{index} IS NULL" for index in key)
        return bool(self.number(f"SELECT count(*) FROM ({self.select(side)}) s WHERE {empty}"))

    def is_unique(self, key: Sequence[int], side: str) -> bool:
        columns = ", ".join(f"c{index}" for index in key)
        return not self.number(
            f"SELECT count(*) FROM (SELECT {columns} FROM ({self.select(side)}) s "
            f"GROUP BY {columns} HAVING count(*) > 1) d"
        )


def _usable_key(sides: _Sides, key: Sequence[str]) -> tuple[list[int], str | None]:
    """The key's column positions, or why rows cannot be matched on it."""
    if not key:
        return [], "no unique key, so a changed row counts as one removed and one added"
    positions = [sides.position(column) for column in key]
    missing = [column for column, at in zip(key, positions, strict=True) if at is None]
    if missing:
        return [], f"the key {', '.join(missing)} is not in both versions, so rows are not matched"
    found = [at for at in positions if at is not None]
    for side, words in (("before", "the live table"), ("after", "the try")):
        if sides.has_empty(found, side):
            return [], f"{', '.join(key)} is empty in some rows of {words}, so rows are not matched"
        if not sides.is_unique(found, side):
            return [], f"{', '.join(key)} is not unique in {words}, so rows are not matched"
    return found, None


def compare_table(
    engine: ComparingEngine,
    relation: tuple[str, str],
    *,
    before_catalog: str,
    after_catalog: str,
    key: Sequence[str] = (),
) -> TableComparison:
    """Compare ``relation`` between two catalogs that hold copies of the lake."""
    sides = _Sides(engine, relation, before_catalog, after_catalog)
    result = TableComparison(table=".".join(relation))
    if sides.after:
        result.rows_after = sides.number(f"SELECT count(*) FROM {sides.after_name}")
    if sides.before:
        result.rows_before = sides.number(f"SELECT count(*) FROM {sides.before_name}")
    if not sides.before or not sides.after:
        result.added, result.removed = result.rows_after or 0, result.rows_before or 0
        result.note = (
            "not in the live lake yet" if not sides.before else "the try has no such table"
        )
        return result
    common = {column.name.lower() for column in sides.common}
    result.columns_added = [name for name, _ in sides.after if name.lower() not in common]
    result.columns_removed = [name for name, _ in sides.before if name.lower() not in common]
    result.columns_retyped = {
        column.name: [column.before, column.after]
        for column in sides.common
        if column.before.lower() != column.after.lower()
    }
    if not sides.common:
        result.added, result.removed = result.rows_after or 0, result.rows_before or 0
        result.note = "the two versions share no column"
        return result
    positions, result.note = _usable_key(sides, key)
    if not positions:
        after, before = sides.rows("after"), sides.rows("before")
        result.added = sides.number(f"SELECT count(*) FROM ({after} EXCEPT ALL {before}) d")
        result.removed = sides.number(f"SELECT count(*) FROM ({before} EXCEPT ALL {after}) d")
        return result
    result.key = [sides.common[index].name for index in positions]
    values = sides.values(positions)
    both = "n.present = 1 AND o.present = 1"
    counts = [
        "o.present IS NULL",
        "n.present IS NULL",
        f"{both} AND ({' OR '.join(sides.differs(index) for index in values) or 'FALSE'})",
        *(f"{both} AND {sides.differs(index)}" for index in values),
    ]
    totals = ", ".join(f"sum(CASE WHEN {count} THEN 1 ELSE 0 END)" for count in counts)
    row = [
        int(value or 0)
        for value in _one(engine, f"SELECT {totals} FROM {sides.matched(positions)}")
    ]
    result.added, result.removed, result.changed = row[:3]
    result.changed_columns = {
        sides.common[index].name: count
        for index, count in zip(values, row[3:], strict=True)
        if count
    }
    return result


def _one(engine: ComparingEngine, sql: str) -> tuple[Any, ...]:
    return tuple(engine.query(sql).rows[0])


def sample_table(
    engine: ComparingEngine,
    comparison: TableComparison,
    *,
    before_catalog: str,
    after_catalog: str,
    policies: AccessPolicies | None = None,
    limit: int = 5,
) -> dict[str, Any]:
    """Return a few added, removed and changed rows of a compared table.

    A table that is not live yet has only added ones.

    A column the project's ``access_policies`` mask for anyone is shown as
    masked, and a table with a row filter shows no rows: whoever runs a try is
    nobody the policies know. A model can also copy what another table hides
    into a column with another name, so rules on other tables hide all rows.
    """
    schema, table = comparison.table.split(".", 1)
    policy = policy_for_table(policies, schema, table)
    samples: dict[str, Any] = {"added": [], "removed": [], "changed": []}
    if policy is not None and policy.row_filter is not None:
        samples["note"] = "rows are hidden: this table has a row filter in access_policies"
        return samples
    if policies is not None and (
        policies.allow_lists or any(item is not policy for item in policies.tables)
    ):
        samples["note"] = (
            "rows are hidden: a model can copy what access_policies hides in another table"
        )
        return samples
    sides = _Sides(engine, (schema, table), before_catalog, after_catalog)
    hidden = {name.lower() for name in policy.column_masks} if policy is not None else set()
    new = not sides.before
    names = [name for name, _ in sides.after] if new else [item.name for item in sides.common]
    if not names:
        return samples

    def shown(index: int, value: Any) -> Any:
        return MASKED if names[index].lower() in hidden else value

    new_values = [f"c{index}" for index in range(len(names))]

    def rows(sql: str) -> list[dict[str, Any]]:
        return [
            {names[index]: shown(index, value) for index, value in enumerate(row)}
            for row in engine.query(f"{sql} LIMIT {int(limit)}").rows
        ]

    if new:
        columns = ", ".join(quote_identifier(name) for name in names)
        samples["added"] = rows(f"SELECT {columns} FROM {sides.after_name}")
        return samples

    old_values = [sides.old_value(index) for index in range(len(names))]
    key = [at for name in comparison.key if (at := sides.position(name)) is not None]
    if not key:
        after, before = sides.rows("after"), sides.rows("before")
        if comparison.added:
            samples["added"] = rows(
                f"SELECT {', '.join(new_values)} FROM ({after} EXCEPT ALL {before}) d"
            )
        if comparison.removed:
            samples["removed"] = rows(
                f"SELECT {', '.join(old_values)} FROM ({before} EXCEPT ALL {after}) d"
            )
        return samples
    source = sides.matched(key)
    for name, side, absent, values in (
        ("added", "n", "o", new_values),
        ("removed", "o", "n", old_values),
    ):
        if getattr(comparison, name):
            columns = ", ".join(f"{side}.{value}" for value in values)
            order = ", ".join(f"{side}.c{index}" for index in key)
            samples[name] = rows(
                f"SELECT {columns} FROM {source} WHERE {absent}.present IS NULL ORDER BY {order}"
            )
    if comparison.changed:
        samples["changed"] = _changed_rows(engine, sides, key, shown, limit)
    return samples


def _changed_rows(
    engine: ComparingEngine, sides: _Sides, key: list[int], shown: Any, limit: int
) -> list[dict[str, Any]]:
    values = sides.values(key)
    columns = [f"n.c{index}" for index in key]
    for index in values:
        columns += [f"CASE WHEN {sides.differs(index)} THEN 1 ELSE 0 END"]
        columns += [f"o.{sides.old_value(index)}", f"n.c{index}"]
    differs = " OR ".join(sides.differs(index) for index in values)
    order = ", ".join(f"n.c{index}" for index in key)
    found = engine.query(
        f"SELECT {', '.join(columns)} FROM {sides.matched(key)} "
        f"WHERE n.present = 1 AND o.present = 1 AND ({differs}) ORDER BY {order} "
        f"LIMIT {int(limit)}"
    ).rows
    samples = []
    for row in found:
        changes = {}
        for offset, index in enumerate(values):
            flag, old, new = row[len(key) + 3 * offset : len(key) + 3 * offset + 3]
            if flag:
                changes[sides.common[index].name] = [shown(index, old), shown(index, new)]
        samples.append(
            {
                "key": {
                    sides.common[index].name: shown(index, value)
                    for index, value in zip(key, row, strict=False)
                },
                "changes": changes,
            }
        )
    return samples

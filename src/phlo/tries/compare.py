"""Compare one table on two copies of the lakehouse with SQL both engines run.

With a key, rows are matched and counted as added, removed or changed. Without
one, only whole rows can be told apart, so a changed row counts as one removed
and one added. The SQL is standard (``IS DISTINCT FROM``, ``EXCEPT ALL``,
``TRY_CAST``), and all column facts come from the engine's
``RelationColumnsEngine`` answer.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol

from phlo.helpers.sql import quote_identifier

if TYPE_CHECKING:
    from collections.abc import Sequence

    from phlo.capabilities.interfaces import QueryRows
    from phlo.security.access_policy import AccessPolicies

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
# A double inside a list, a struct or a map, such as `array(double)` or `STRUCT(a DOUBLE)`.
_INNER_DOUBLE = re.compile(
    r"\b(?:double(?: precision)?|float8)\b(?=\s*(?:[\[\],)]|$))", re.IGNORECASE
)
# Types whose values can be matched as text, which a key with empty values needs.
_AS_TEXT = re.compile(
    r"(?:var)?char|text|string|(?:tiny|small|big|huge|u\w*)?int(?:eger)?|decimal|numeric|bool|date"
    r"|time|uuid",
    re.IGNORECASE,
)


class ComparingEngine(Protocol):
    """What comparing needs from a query engine."""

    def query(self, sql: str) -> QueryRows: ...

    def relation_columns(self, catalog: str, schema: str, table: str) -> list[tuple[str, str]]: ...


@dataclass(slots=True)
class TableComparison:
    """How one table differs between the live copy and the try.

    ``changed`` is None when rows could not be matched on a key; ``note`` says
    why. ``rows_before`` is None for a table that is not in the live lakehouse.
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


def _coarser(kind: str) -> tuple[str, str] | None:
    """``kind`` with fewer digits for the doubles inside it, or None when it holds none.

    The first has as many digits before the point, and the second as many after the first digit.
    Only both together tell large numbers apart, and small ones.
    """
    if kind.lower() in _FLOAT_TOLERANCES or not _INNER_DOUBLE.search(kind):
        return None
    return _INNER_DOUBLE.sub("DECIMAL(38,6)", kind), _INNER_DOUBLE.sub("REAL", kind)


def _distinct(new: str, old: str, kind: str) -> str:
    """SQL that is true when two values of type ``kind`` differ, nulls included."""
    test = f"{new} IS DISTINCT FROM {old}"
    if coarser := _coarser(kind):
        # What has no coarser value, such as a list with an infinity, has to be equal.
        close = " AND ".join(
            f"TRY_CAST({new} AS {other}) IS NOT NULL AND "
            f"TRY_CAST({new} AS {other}) IS NOT DISTINCT FROM TRY_CAST({old} AS {other})"
            for other in coarser
        )
        return f"({test} AND NOT ({close}))"
    tolerance = _FLOAT_TOLERANCES.get(kind.lower())
    if tolerance is None:
        return test
    size = f"greatest(abs({new}), abs({old}))"
    # An infinity is within any fraction of an infinity, so it has to be equal.
    close = f"{size} <= 1e308 AND abs({new} - {old}) <= {tolerance} * {size}"
    return f"({test} AND NOT coalesce({close}, FALSE))"


def _rounded(name: str, kind: str) -> str:
    """SQL for the column ``name`` without the last digits of a floating point number.

    A list or a struct with such numbers takes more columns, which all have to be the same.
    """
    if coarser := _coarser(kind):
        fixed, short = (f"TRY_CAST({name} AS {other})" for other in coarser)
        return (
            f"coalesce(TRY_CAST({fixed} AS {kind}), {name}) AS {name}, {short} AS {name}_short, "
            f"CASE WHEN {fixed} IS NULL OR {short} IS NULL THEN {name} END AS {name}_exact"
        )
    return f"{_rounded_number(name, kind)} AS {name}"


def _rounded_number(value: str, kind: str) -> str:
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
        self.empty_keys: set[int] = set()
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
            parts.append(_rounded(f"c{index}", column.after))
            if column.retyped:
                parts.append(_rounded(f"r{index}", column.before))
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
        condition = " AND ".join(self._matches(index) for index in key)
        return (
            f"(SELECT s.*, 1 AS present FROM ({self.select('after')}) s) n FULL OUTER JOIN "
            f"(SELECT s.*, 1 AS present FROM ({self.select('before')}) s) o ON {condition}"
        )

    def _matches(self, index: int) -> str:
        new, old = f"n.c{index}", f"o.c{index}"
        if index not in self.empty_keys:
            return f"{new} = {old}"
        # Engines join on `=` alone, and there an empty value matches nothing.
        return " AND ".join(
            f"{value.format(new)} = {value.format(old)}"
            for value in (
                "CASE WHEN {0} IS NULL THEN 1 ELSE 0 END",
                "coalesce(CAST({0} AS VARCHAR), '')",
            )
        )

    def values(self, key: Sequence[int]) -> list[int]:
        return [index for index in range(len(self.common)) if index not in key]

    def number(self, sql: str) -> int:
        return int(self.engine.query(sql).rows[0][0] or 0)

    def find_empty(self, key: Sequence[int]) -> None:
        """Remember which columns of ``key`` are empty in some rows of either side."""
        counts = ", ".join(f"count(*) - count(c{index})" for index in key)
        for side in ("before", "after"):
            row = _one(self.engine, f"SELECT {counts} FROM ({self.select(side)}) s")
            self.empty_keys |= {index for index, count in zip(key, row, strict=True) if count}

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
    sides.find_empty(found)
    for index in sides.empty_keys:
        if not _AS_TEXT.match(sides.common[index].after):
            name = sides.common[index].name
            return [], f"{name} is empty in some rows, so rows are not matched"
    for side, words in (("before", "the live table"), ("after", "the try")):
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
    """Compare ``relation`` between two catalogues that hold copies of the lakehouse."""
    sides = _Sides(engine, relation, before_catalog, after_catalog)
    result = TableComparison(table=".".join(relation))
    if sides.after:
        result.rows_after = sides.number(f"SELECT count(*) FROM {sides.after_name}")
    if sides.before:
        result.rows_before = sides.number(f"SELECT count(*) FROM {sides.before_name}")
    if not sides.before or not sides.after:
        result.added, result.removed = result.rows_after or 0, result.rows_before or 0
        result.note = (
            "not in the live lakehouse yet" if not sides.before else "the try has no such table"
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

    None at all when the project's ``access_policies`` hide anything: whoever
    runs a try is nobody the policies know, and a model can copy what they hide,
    in this table or another, into a column with another name.
    """
    schema, table = comparison.table.split(".", 1)
    samples: dict[str, Any] = {"added": [], "removed": [], "changed": []}
    if policies is not None and (policies.allow_lists or policies.tables):
        samples["note"] = "rows are hidden: a model can copy what access_policies hides"
        return samples
    sides = _Sides(engine, (schema, table), before_catalog, after_catalog)
    new = not sides.before
    names = [name for name, _ in sides.after] if new else [item.name for item in sides.common]
    if not names:
        return samples

    new_values = [f"c{index}" for index in range(len(names))]

    def rows(sql: str) -> list[dict[str, Any]]:
        return [
            dict(zip(names, row, strict=False))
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
    sides.find_empty(key)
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
        samples["changed"] = _changed_rows(engine, sides, key, limit)
    return samples


def _changed_rows(
    engine: ComparingEngine, sides: _Sides, key: list[int], limit: int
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
                changes[sides.common[index].name] = [old, new]
        samples.append(
            {
                "key": {
                    sides.common[index].name: value for index, value in zip(key, row, strict=False)
                },
                "changes": changes,
            }
        )
    return samples

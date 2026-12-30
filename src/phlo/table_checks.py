"""A table's checks as SQL that anyone with a query engine can run again.

An asset checks its table as part of the run that builds it. When a person
changes the table with SQL there is no such run, so the asset also describes
those checks here: each is a query that returns the rows that break it. They
travel with the asset's metadata, so every orchestrator carries them.
"""

from __future__ import annotations

import json
import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

TABLE_CHECKS_METADATA = "phlo/table_checks"


@dataclass(frozen=True, slots=True)
class TableCheck:
    """One check. ``failing_rows`` is SQL, and ``about`` says what holds when it finds none.

    One that ``warns`` says something about the table, and stops nothing.
    """

    name: str
    about: str
    failing_rows: str
    warns: bool = False


def not_empty(table: str, column: str, *, name: str | None = None) -> TableCheck:
    """``column`` has a value in every row."""
    return TableCheck(
        name or f"{column}_not_empty",
        f"{column} is never empty",
        f"SELECT * FROM {_table(table)} WHERE {_name(column)} IS NULL",
    )


def unique(table: str, columns: Sequence[str], *, name: str | None = None) -> TableCheck:
    """No two rows have the same ``columns``. Rows where one is empty do not count."""
    listed = ", ".join(_name(column) for column in columns)
    filled = " AND ".join(f"{_name(column)} IS NOT NULL" for column in columns)
    return TableCheck(
        name or f"{'_'.join(columns)}_unique",
        f"{' and '.join(columns)} {'are' if len(columns) > 1 else 'is'} unique",
        "SELECT * FROM (SELECT *, count(*) OVER "
        f"(PARTITION BY {listed}) AS times_used FROM {_table(table)} WHERE {filled}) AS counted "
        "WHERE times_used > 1",
    )


def one_of(
    table: str, column: str, values: Iterable[Any], *, name: str | None = None
) -> TableCheck | None:
    """``column`` holds one of ``values``, or None where a value has no plain SQL."""
    literals = [_literal(value) for value in values]
    if not literals or None in literals:
        return None
    listed = ", ".join(str(literal) for literal in literals)
    return TableCheck(
        name or f"{column}_accepted_values",
        f"{column} is one of the accepted values",
        f"SELECT * FROM {_table(table)} WHERE {_name(column)} NOT IN ({listed})",
    )


def compared(
    table: str, column: str, operator: str, value: Any, *, name: str | None = None
) -> TableCheck | None:
    """``column operator value`` holds in every row, or None where ``value`` is no number."""
    literal = None if isinstance(value, (str, bool)) else _literal(value)
    if literal is None:
        return None
    return TableCheck(
        name or f"{column}_{operator}_{value}",
        f"{column} is {_WORDS[operator]} {value}",
        f"SELECT * FROM {_table(table)} WHERE NOT ({_name(column)} {operator} {literal})",
    )


_WORDS = {">=": "at least", ">": "more than", "<=": "at most", "<": "less than"}


def schema_checks(table: str, schema: Any) -> list[TableCheck]:
    """The rules of a Pandera schema that a query can check: empty, unique, listed and bounded.

    Rules written as Python functions have no SQL, so they are left out.
    """
    columns = getattr(schema.to_schema() if hasattr(schema, "to_schema") else schema, "columns", {})
    found: list[TableCheck | None] = []
    for column, rules in columns.items():
        if not getattr(rules, "required", True):
            continue  # The table may have been made without it.
        if not rules.nullable:
            found.append(not_empty(table, column))
        if rules.unique:
            found.append(unique(table, [column]))
        for rule in rules.checks or ():
            found.extend(_rule(table, column, rule.name, rule.statistics or {}))
    return [check for check in found if check is not None]


def _rule(
    table: str, column: str, rule: str | None, values: Mapping[str, Any]
) -> list[TableCheck | None]:
    if rule == "isin":
        return [one_of(table, column, values.get("allowed_values") or ())]
    if rule == "greater_than_or_equal_to":
        return [compared(table, column, ">=", values.get("min_value"))]
    if rule == "greater_than":
        return [compared(table, column, ">", values.get("min_value"))]
    if rule == "less_than_or_equal_to":
        return [compared(table, column, "<=", values.get("max_value"))]
    if rule == "less_than":
        return [compared(table, column, "<", values.get("max_value"))]
    if rule == "in_range":
        low = ">=" if values.get("include_min", True) else ">"
        high = "<=" if values.get("include_max", True) else "<"
        return [
            compared(table, column, low, values.get("min_value")),
            compared(table, column, high, values.get("max_value")),
        ]
    return []


def table_checks_metadata(checks: Iterable[TableCheck]) -> dict[str, str]:
    """The asset metadata that carries ``checks``; empty when there are none."""
    listed = [
        {
            "name": check.name,
            "about": check.about,
            "failing_rows": check.failing_rows,
            **({"warns": True} if check.warns else {}),
        }
        for check in checks
    ]
    return {TABLE_CHECKS_METADATA: json.dumps(listed)} if listed else {}


def read_table_checks(value: object) -> list[TableCheck]:
    """The checks that :func:`table_checks_metadata` wrote. Raises ``ValueError`` when unreadable."""
    try:
        return [
            TableCheck(
                str(item["name"]),
                str(item["about"]),
                str(item["failing_rows"]),
                warns=item.get("warns") is True,
            )
            for item in json.loads(str(value))
        ]
    except (TypeError, KeyError) as exc:
        raise ValueError("The table's checks could not be read.") from exc


def _name(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def _table(table: str) -> str:
    return ".".join(_name(part) for part in table.split("."))


def _literal(value: Any) -> str | None:
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (int, float)):
        return repr(value) if math.isfinite(value) else None
    if isinstance(value, str):
        return "'" + value.replace("'", "''") + "'"
    return None


__all__ = [
    "TABLE_CHECKS_METADATA",
    "TableCheck",
    "compared",
    "not_empty",
    "one_of",
    "read_table_checks",
    "schema_checks",
    "table_checks_metadata",
    "unique",
]

"""Suggests columns to hide because they look like personal data.

phlo looks at the names of the columns, and at some values of each through the
engine's read-only path. It hides nothing by itself: a person takes a suggestion,
which gives the column the label ``personal``, or says that the column is no personal data
(``not_personal_data``). Columns that a rule hides from someone are decided already.

The values are looked at here and forgotten. What is kept says how many fit.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from phlo.capabilities.read_only_query import (
    ReadOnlyQueryBudget,
    ReadOnlyQueryEngine,
    ReadOnlyQueryInvalid,
    ReadOnlyQueryLimitExceeded,
    ReadOnlyQueryRejected,
)
from phlo.rbac.hidden import whom
from phlo.security.access_policy import AccessPolicies
from phlo.security.labelled import followed_labels, parse_access_policies
from phlo.security.labels import PERSONAL, Followed, parse_labels
from phlo.security.not_personal import parse_not_personal
from phlo.security.personal_data import Confidence, Finding, is_text, look

# Columns by name with their types.
Columns = Mapping[str, str]
# What was found in the columns of a table that were looked at.
Looked = Mapping[str, Finding | None]

# The rule that a first label needs to hide anything.
HIDE_PERSONAL = f"ALTER LABEL {PERSONAL} HIDE EXCEPT ROLE admin"

ROWS = 1000
_FEWER_ROWS = (ROWS, 100, 10)
_LETTERS = 300
_SECONDS = 20.0
_BYTES = 4 * 1_048_576
# What phlo and its tools add to a table for themselves.
_OF_TOOLS = ("_dlt_", "_phlo_")
_PLAIN = re.compile(r"[a-z_][a-z0-9_]*")
_TABLE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
# Signs that a statement takes for a wildcard or for the end of a name.
_COLUMN = re.compile(r"[^*?\[\]|=.\"]+")


@dataclass(frozen=True, slots=True)
class Suggestion:
    """A column that looks like personal data, and how to hide it."""

    table: str
    column: str
    type: str
    kind: str
    called: str
    confidence: Confidence
    why: str
    # Whether values were looked at, and not only the name.
    looked: bool
    # Whether a rule can name such a column.
    nameable: bool
    # Whether a rule hides columns with the label ``personal`` from someone already.
    label_hides: bool = False

    @property
    def label_sql(self) -> str | None:
        """The statement that labels it as personal data."""
        if not self.nameable:
            return None
        return f"ALTER TABLE {self.table} ALTER COLUMN {quoted(self.column)} SET LABEL {PERSONAL}"

    @property
    def hide_sql(self) -> str | None:
        """The statements that hide it by its label, and all that is made from it.

        The first column also needs the rule, which hides it from all but administrators.
        """
        label = self.label_sql
        return f"{label};\n{HIDE_PERSONAL}" if label and not self.label_hides else label


@dataclass(frozen=True, slots=True)
class Decided:
    """The columns that someone has decided about."""

    policies: AccessPolicies | None
    not_personal: frozenset[str]
    labels: Followed = field(default_factory=lambda: Followed({}))

    @classmethod
    def of(cls, project_config: Mapping[str, Any]) -> Decided:
        """Raises ``ValueError`` when the project's settings about this are wrong."""
        return cls(
            parse_access_policies(project_config),
            parse_not_personal(project_config),
            followed_labels(parse_labels(project_config)),
        )

    @property
    def label_hides(self) -> bool:
        """Whether a rule hides personal data from someone by its label."""
        return self.policies is not None and any(
            rule.label == PERSONAL for rule in self.policies.labels
        )

    @property
    def hidden_from(self) -> str | None:
        """From whom a rule hides personal data by its label, in words."""
        rules = self.policies.labels if self.policies is not None else ()
        found = [
            whom(rule.model_dump(exclude_none=True)) for rule in rules if rule.label == PERSONAL
        ]
        return " and ".join(found) or None

    def labelled(self, table: str) -> frozenset[str]:
        """The columns of ``table`` that are known to be personal, in lower case."""
        columns = self.labels.tables.get(table.lower(), {})
        return frozenset(name for name, labels in columns.items() if PERSONAL in labels)

    def hidden(self, table: str) -> frozenset[str]:
        """The columns of ``table`` that a rule hides from someone, in lower case."""
        return frozenset(
            column.lower()
            for entry in (self.policies.tables if self.policies else ())
            if entry.table.lower() == table.lower()
            for column in entry.column_masks
        )

    def cleared(self, table: str) -> frozenset[str]:
        """The columns of ``table`` that are no personal data, in lower case."""
        prefix = f"{table.lower()}."
        return frozenset(
            name.removeprefix(prefix) for name in self.not_personal if name.startswith(prefix)
        )

    def open_columns(self, table: str, columns: Columns) -> dict[str, str]:
        """The columns that nobody has decided about."""
        done = self.hidden(table) | self.labelled(table) | self.cleared(table)
        return {
            name: kind
            for name, kind in columns.items()
            if name.lower() not in done and not name.lower().startswith(_OF_TOOLS)
        }


def quoted(name: str) -> str:
    """A column's name for a statement of phlo's own, in quotes where it needs them."""
    return name if _PLAIN.fullmatch(name) else '"' + name.replace('"', '""') + '"'


async def look_at_table(
    engine: ReadOnlyQueryEngine, scope: str, table: str, columns: Columns
) -> dict[str, Finding | None]:
    """Look at the names and some values of ``columns``, which ``table`` has.

    Reads as whoever :func:`phlo.security.reader.reading_as` names. Raises what the
    engine's read-only path raises.
    """
    if not columns:
        return {}
    rows = await _some_rows(engine, scope, table, columns)
    return {
        column: look(table, column, kind, [row[f"c{at}"] for row in rows])
        for at, (column, kind) in enumerate(columns.items())
    }


async def _some_rows(
    engine: ReadOnlyQueryEngine, scope: str, table: str, columns: Columns
) -> Sequence[Mapping[str, Any]]:
    """The first rows, and fewer of them where long values make them too much."""
    selected = ", ".join(
        f"{_beginning(column, kind)} AS c{at}" for at, (column, kind) in enumerate(columns.items())
    )
    source = ".".join(_in_engine(part) for part in table.split("."))
    try:
        sql = engine.validate(f"SELECT {selected} FROM {source}", scope)
    except ReadOnlyQueryInvalid as exc:
        # Nobody wrote this query, so it is one more reason why a table cannot be read.
        raise ReadOnlyQueryRejected(f"The query engine does not allow it: {exc}") from exc
    for rows in _FEWER_ROWS:
        budget = ReadOnlyQueryBudget(
            rows=rows,
            response_bytes=_BYTES,
            page_bytes=4 * _BYTES,
            seconds=_SECONDS,
            admission_wait=_SECONDS,
        )
        try:
            return (await engine.run(sql, scope=scope, limit=rows, budget=budget))["rows"]
        except ReadOnlyQueryLimitExceeded:
            if rows == _FEWER_ROWS[-1]:
                raise
    raise AssertionError("unreachable")


def _in_engine(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _beginning(column: str, kind: str) -> str:
    """A column, without the rest of a long text: the beginning says what it is."""
    name = _in_engine(column)
    return f"substr({name}, 1, {_LETTERS})" if is_text(kind) else name


def suggest(
    tables: Mapping[str, Columns], decided: Decided, looked: Mapping[str, Looked] | None = None
) -> list[Suggestion]:
    """What to hide in ``tables``, the clearest first within each table.

    ``looked`` has what the values said. A column that is not in it goes by its name.
    """
    return [
        suggestion
        for table, columns in sorted(tables.items())
        for suggestion in sorted(
            _in_table(
                table,
                decided.open_columns(table, columns),
                (looked or {}).get(table, {}),
                label_hides=decided.label_hides,
            ),
            key=lambda one: one.confidence != "likely",
        )
    ]


def _in_table(
    table: str, columns: Columns, looked: Looked, *, label_hides: bool
) -> Iterator[Suggestion]:
    for column, kind in columns.items():
        found = looked[column] if column in looked else look(table, column, kind)
        if found is None:
            continue
        nameable = bool(_COLUMN.fullmatch(column)) and column.isprintable()
        nameable = nameable and all(_TABLE.fullmatch(part) for part in table.split("."))
        yield Suggestion(
            table=table,
            column=column,
            type=kind,
            kind=found.kind,
            called=found.called,
            confidence=found.confidence,
            why=found.why,
            looked=column in looked,
            nameable=nameable,
            label_hides=label_hides,
        )


ANSWER = ("table", "column", "looks_like", "confidence", "why", "to_hide_it")


def as_rows(suggestions: Iterable[Suggestion]) -> list[tuple[str | None, ...]]:
    """The suggestions as SHOW PERSONAL DATA gives them, under the names in ``ANSWER``."""
    return [
        (one.table, one.column, one.called, one.confidence, one.why, one.hide_sql)
        for one in suggestions
    ]

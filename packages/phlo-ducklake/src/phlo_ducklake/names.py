"""What a table in the lakehouse is called."""

from __future__ import annotations

import re
from dataclasses import dataclass

from phlo.exceptions import PhloConfigError
from phlo.helpers.sql import quote_identifier


@dataclass(frozen=True, slots=True)
class TableName:
    """A ``namespace.table`` name resolved against the default namespace."""

    namespace: str
    table: str

    @classmethod
    def parse(cls, name: str, default_namespace: str) -> TableName:
        parts = _parts(name)
        if len(parts) == 1:
            return cls(default_namespace, parts[0])
        if len(parts) == 2:
            return cls(parts[0], parts[1])
        if len(parts) == 3:
            # catalog.namespace.table: the catalog is the lakehouse itself.
            return cls(parts[1], parts[2])
        raise PhloConfigError(message=f"Invalid table name {name!r}; expected namespace.table")

    def qualified(self, catalog: str) -> str:
        return ".".join(quote_identifier(part) for part in (catalog, self.namespace, self.table))

    def __str__(self) -> str:
        return f"{_written(self.namespace)}.{_written(self.table)}"


_PART = re.compile(r'"((?:[^"]|"")+)"|([^".]+)')


def _parts(name: str) -> list[str]:
    """The parts of a dotted name; one in double quotes can have dots itself."""
    if '"' not in name:
        return [part for part in name.split(".") if part]
    parts: list[str] = []
    at = 0
    while found := _PART.match(name, at):
        quoted, plain = found.groups()
        parts.append(quoted.replace('""', '"') if quoted else plain)
        at = found.end()
        if name[at : at + 1] != ".":
            break
        at += 1
    if at != len(name) or name.endswith("."):
        raise PhloConfigError(
            message=f"Invalid table name {name!r}",
            suggestions=['Write a part that has a dot or a quote as "a.b"'],
        )
    return parts


def _written(part: str) -> str:
    """``part`` as :meth:`TableName.parse` reads it back."""
    return quote_identifier(part) if "." in part or '"' in part else part

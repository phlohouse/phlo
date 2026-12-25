"""What a table in the lake is called."""

from __future__ import annotations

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
        parts = [part for part in name.split(".") if part]
        if len(parts) == 1:
            return cls(default_namespace, parts[0])
        if len(parts) == 2:
            return cls(parts[0], parts[1])
        if len(parts) == 3:
            # catalog.namespace.table: the catalog is the lake itself.
            return cls(parts[1], parts[2])
        raise PhloConfigError(message=f"Invalid table name {name!r}; expected namespace.table")

    def qualified(self, catalog: str) -> str:
        return ".".join(quote_identifier(part) for part in (catalog, self.namespace, self.table))

    def __str__(self) -> str:
        return f"{self.namespace}.{self.table}"

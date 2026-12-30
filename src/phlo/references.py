"""Logical relation references for pipeline authors.

``ref`` resolves an asset name through the capability registry into a
LogicalRelation; rendering quotes each physical segment with ANSI
double-quote escaping. An asset that is not loaded yet is looked up again when
the table is needed, so the order in which files are imported does not matter.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from phlo.capabilities.registry import CapabilityRegistry, get_capability_registry
from phlo.capabilities.specs import AssetSpec
from phlo.exceptions import PhloConfigError

if TYPE_CHECKING:
    from collections.abc import Mapping


def quote_identifier(identifier: str, *, quote_char: str = '"') -> str:
    """Render one SQL identifier segment with ANSI double-quote escaping."""
    # Imported lazily: ``phlo.helpers`` imports this module while initializing.
    from phlo.helpers.sql import quote_identifier as _quote_identifier

    return _quote_identifier(identifier, quote_char=quote_char)


@dataclass(frozen=True, slots=True)
class LogicalRelation:
    """A logical asset reference plus optional physical relation metadata."""

    asset_key: str
    catalog: str | None = None
    schema: str | None = None
    table: str | None = None
    relation: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    @property
    def is_resolved(self) -> bool:
        """Whether this reference has physical relation metadata."""
        return any((self.catalog, self.schema, self.table, self.relation))

    def resolved(self) -> LogicalRelation:
        """Return this reference with its table, looked up now if it was not known before.

        Raises: PhloConfigError when no loaded asset has this name or it names no table.
        """
        if self.is_resolved:
            return self
        found = ref(self.asset_key, discover=False)
        if not found.is_resolved:
            found = ref(self.asset_key)
        if found.is_resolved:
            return found
        if any(spec.key == self.asset_key for spec in get_capability_registry().list("asset")):
            raise PhloConfigError(
                message=f"The asset {self.asset_key!r} does not say which table it writes",
                suggestions=["Name the table instead of the asset, as in 'raw.orders'"],
            )
        raise PhloConfigError(
            message=f"No asset called {self.asset_key!r} is loaded, so its table is not known",
            suggestions=[
                "Check the name: `phlo status` lists the assets",
                "If its file is imported after this one, use the reference inside the function "
                "that needs the table, not in text that is built at import",
            ],
        )

    def render(self) -> str:
        """Render a SQL relation identifier; raises like :meth:`resolved` without a table."""
        if not self.is_resolved:
            return self.resolved().render()
        if self.relation:
            return self.relation
        parts = [part for part in (self.catalog, self.schema, self.table) if part]
        return ".".join(quote_identifier(part) for part in parts)

    def __str__(self) -> str:
        return self.render()

    def __repr__(self) -> str:
        parts = [f"asset_key={self.asset_key!r}"]
        if self.catalog is not None:
            parts.append(f"catalog={self.catalog!r}")
        if self.schema is not None:
            parts.append(f"schema={self.schema!r}")
        if self.table is not None:
            parts.append(f"table={self.table!r}")
        if self.relation is not None:
            parts.append(f"relation={self.relation!r}")
        return f"{type(self).__name__}({', '.join(parts)})"


def ref(
    name: str,
    *,
    registry: CapabilityRegistry | None = None,
    discover: bool = True,
) -> LogicalRelation:
    """Create a logical reference to a named asset."""
    return _resolve_logical_relation(name, registry=registry, discover=discover)


def source(
    source_name: str,
    table_name: str,
    *,
    registry: CapabilityRegistry | None = None,
    discover: bool = True,
) -> LogicalRelation:
    """Create a logical reference to a dbt-style source table."""
    return _resolve_logical_relation(
        f"{source_name}.{table_name}", registry=registry, discover=discover
    )


def _resolve_logical_relation(
    asset_key: str,
    *,
    registry: CapabilityRegistry | None,
    discover: bool,
) -> LogicalRelation:
    # An asset that is not registered yet gives an unresolved LogicalRelation,
    # which looks again when its table is needed.
    capability_registry = registry or get_capability_registry()
    if discover:
        _discover_capabilities()

    for spec in capability_registry.list("asset"):
        if isinstance(spec, AssetSpec) and spec.key == asset_key:
            return _relation_from_asset_spec(spec)
    return LogicalRelation(asset_key=asset_key)


def _relation_from_asset_spec(spec: AssetSpec) -> LogicalRelation:
    metadata = dict(spec.metadata)
    catalog = _first_metadata_value(metadata, "catalog", "database")
    schema = _first_metadata_value(metadata, "schema", "namespace")
    table = _first_metadata_value(metadata, "table", "table_name")
    relation = _first_metadata_value(metadata, "relation", "relation_name")
    if relation is None and schema is None:
        # The table that the asset says it writes has its schema, as in raw.orders,
        # where table_name is often the last part alone.
        written = str(metadata.get("phlo/relation") or "").split(".")
        if len(written) > 1:
            schema, table = written[-2:]
    return LogicalRelation(
        asset_key=spec.key,
        catalog=catalog,
        schema=schema,
        table=table,
        relation=relation,
        metadata=metadata,
    )


def _first_metadata_value(metadata: Mapping[str, Any], *keys: str) -> str | None:
    for key in keys:
        value = metadata.get(key)
        if value is not None and str(value):
            return str(value)
    return None


def _discover_capabilities() -> None:
    from phlo.application.discovery import discover_capabilities

    discover_capabilities()

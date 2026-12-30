"""Per-source schema-change policy for DLT ingestion, enforced with DLT schema contracts.

``on_schema_change`` selects what happens when upstream data no longer matches the
destination table. Enforcement is DLT's own ``schema_contract`` applied to the
resource; this module only seeds DLT's schema with the destination table's
columns, because phlo runs each partition in a fresh pipeline that cannot
remember earlier loads. The same value also fixes the table store's write
``schema_policy`` so both layers always agree.
"""

from __future__ import annotations

import re
from types import GeneratorType
from typing import TYPE_CHECKING, Any

import dlt
import pyarrow as pa
from dlt.common.libs.pyarrow import py_arrow_to_table_schema_columns
from dlt.extract.exceptions import DataItemRequiredForDynamicTableHints
from phlo.capabilities.interfaces import TableSchemaObserver
from phlo.exceptions import PhloConfigError
from phlo.ingest_policies.schema_change import (
    ON_SCHEMA_CHANGE_VALUES,
    OnSchemaChange,
    SchemaChangeError,
    StorePolicy,
    resolve_store_schema_policy,
)
from phlo.operations.arrow_types import conform_table

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

__all__ = [
    "ON_SCHEMA_CHANGE_VALUES",
    "OnSchemaChange",
    "SchemaChangeError",
    "StorePolicy",
    "apply_schema_change_policy",
    "contract_violation",
    "resolve_store_schema_policy",
    "schema_change_error",
]

# DLT contract mode applied to both the ``columns`` and ``data_type`` entities.
_DLT_MODE = {
    "freeze": "freeze",
    "discard_columns": "discard_value",
    "discard_rows": "discard_row",
}
# Columns DLT and phlo add themselves; they are not part of the source contract.
_MANAGED_PREFIXES = ("_dlt_", "_phlo_")
_CONTRACT_MARKER = re.compile(r"Contract on `(?P<entity>\w+)`")


def _seed_columns(schema: Any) -> dict[str, dict[str, Any]]:
    """Convert an Arrow schema to complete DLT column hints, skipping managed columns."""
    columns: dict[str, dict[str, Any]] = {}
    for name, hint in py_arrow_to_table_schema_columns(schema).items():
        if name.startswith(_MANAGED_PREFIXES):
            continue
        hint = {key: value for key, value in hint.items() if key != "x-nested-type"}
        if hint.get("data_type") == "bigint":
            hint.pop("precision", None)
        columns[name] = hint
    return columns


def _ignore_nullability(
    columns: dict[str, dict[str, Any]], resource: Any, declared: dict[str, Any]
) -> dict[str, dict[str, Any]]:
    """Make ``resource`` and the destination ``columns`` agree on what may be empty.

    DLT counts nullability as part of a column's type, and a data frame always says
    that a column may be empty, so every NOT NULL column would look changed. The
    table store refuses empty values when it writes.
    """
    undeclared = {
        name: {"name": name, "nullable": True} for name in columns if name not in declared
    }
    # A Pydantic model already declares its columns, and new hints would replace it.
    if undeclared and resource.validator is None:
        resource.apply_hints(columns=undeclared)
    return {
        name: {**hint, "nullable": declared.get(name, {}).get("nullable", True)}
        for name, hint in columns.items()
    }


def _in_known_widths(known: Any, column_name: Callable[[str], str]) -> Callable[[Any], Any]:
    """Return the step that gives a data frame's numbers and times the width the table has for them.

    A frame states the width of its own values: a price of 9.99 is a decimal(3, 2).
    DLT's contract would call that another type than the table's decimal(38, 9).
    Rows have no widths, and pass through.
    """

    def convert(item: Any) -> Any:
        if type(item).__module__.startswith("pandas"):
            item = pa.Table.from_pandas(item, preserve_index=False)
        elif isinstance(item, pa.RecordBatch):
            item = pa.Table.from_batches([item])
        if not isinstance(item, pa.Table):
            return item
        return conform_table(item, known, column_name=column_name)

    return convert


def _as_source(dlt_source: Any, name: str, policy: str = "on_schema_change") -> Any:
    """Return a DltSource, wrapping a resource or generator so its schema can be seeded."""
    from dlt.extract.resource import DltResource
    from dlt.extract.source import DltSource

    if isinstance(dlt_source, DltSource):
        return dlt_source
    resource = dlt_source
    if isinstance(dlt_source, GeneratorType):
        # DLT names a bare generator after its function; keep that table name.
        resource = dlt.resource(dlt_source, name=dlt_source.__name__)
    if isinstance(resource, DltResource):
        return dlt.source(lambda: resource, name=re.sub(r"\W", "_", name))()
    raise PhloConfigError(
        message=f"{policy} needs a DLT source or resource to apply to",
        suggestions=[
            "Return a @dlt.resource, @dlt.source or generator from the ingestion function"
        ],
    )


def _selected_resources(source: Any) -> Iterator[Any]:
    yield from source.resources.selected.values()


def _known_columns(table_store: Any, table_name: str, ref: str, mode: str) -> Any:
    if not isinstance(table_store, TableSchemaObserver):
        raise PhloConfigError(
            message=(
                f"on_schema_change={mode!r} needs a table store that can report its current "
                "columns, and the active table store cannot"
            ),
            suggestions=[
                "Use the Iceberg table store, or set on_schema_change='evolve'",
                "Or remove on_schema_change to keep the store's default behaviour",
            ],
        )
    return table_store.observe_table_schema(table_name=table_name, override_ref=ref)


def apply_schema_change_policy(
    dlt_source: Any,
    *,
    mode: str | None,
    table_store: Any,
    table_name: str,
    ref: str,
    resource_name: str | None = None,
) -> Any:
    """Attach the DLT schema contract for ``mode`` and return the source to extract.

    ``evolve`` and an absent table leave DLT's default contract in place, so the
    first load defines the table. Otherwise the resource named ``resource_name``
    (every resource of a single-resource source) inherits the destination columns
    and the mapped contract.

    Raises: PhloConfigError when the table store cannot report its columns or the
    source is not a DLT source or resource.
    """
    if mode is None or mode == "evolve":
        return dlt_source
    known = _known_columns(table_store, table_name, ref, mode)
    if known is None:
        return dlt_source
    columns = _seed_columns(known)
    source = _as_source(dlt_source, resource_name or table_name)
    contract = {"tables": "evolve", "columns": _DLT_MODE[mode], "data_type": _DLT_MODE[mode]}
    resources = list(_selected_resources(source))
    if len(resources) > 1 and resource_name is not None:
        # Only the destination's own resource is judged against its columns;
        # other resources keep DLT's default and the store policy still applies.
        resources = [r for r in resources if r.name == resource_name]
    for resource in resources:
        try:
            resource_schema = resource.compute_table_schema()
        except DataItemRequiredForDynamicTableHints:
            resource_schema = {}
        resource_table = resource_schema.get("name")
        if not isinstance(resource_table, str):
            raise PhloConfigError(
                message=f"on_schema_change cannot enforce a contract on resource {resource.name!r}",
                suggestions=["Give the resource a fixed table_name"],
            )
        resource.add_map(_in_known_widths(known, source.schema.naming.normalize_path))
        resource.apply_hints(schema_contract=contract)
        source.schema.update_table(
            {
                "name": resource_table,
                "columns": _ignore_nullability(
                    columns, resource, resource_schema.get("columns") or {}
                ),
            }
        )
    return source


def contract_violation(exc: BaseException) -> str | None:
    """Return DLT's contract-violation message found in an exception chain, or None."""
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        text = getattr(current, "failed_message", None) or str(current)
        if _CONTRACT_MARKER.search(text):
            return text
        current = current.__cause__ or current.__context__
    return None


def schema_change_error(message: str, *, table_name: str, mode: str) -> SchemaChangeError:
    """Build the user-facing error for a contract violation raised by DLT."""
    detail = re.search(r"(Column: `[^`]+` .*?)(?:\n|Offending|$)", message, re.DOTALL)
    reason = re.search(r"(Can't [^\n]*?\.)(?: Offending|\n|$)", message)
    found = (
        (reason.group(1) if reason else detail.group(1) if detail else message).strip().rstrip(".")
    )
    return SchemaChangeError(
        f"Schema change rejected for {table_name} (on_schema_change={mode!r}): {found}. "
        "Nothing was written. Set on_schema_change to 'evolve', 'discard_columns' or "
        "'discard_rows' to accept the change, or migrate the table first."
    )

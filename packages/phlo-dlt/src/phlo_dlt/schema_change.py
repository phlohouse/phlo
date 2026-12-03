"""Per-source schema-change policy for DLT ingestion, enforced with DLT schema contracts.

``on_schema_change`` selects what happens when upstream data no longer matches the
destination table. Enforcement is DLT's own ``schema_contract`` applied to the
resource; this module only seeds DLT's schema with the destination table's
columns, because Phlo runs each partition in a fresh pipeline that cannot
remember earlier loads. The same value also fixes the table store's write
``schema_policy`` so both layers always agree.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from types import GeneratorType
from typing import Any, Literal, get_args

import dlt
from dlt.common.libs.pyarrow import py_arrow_to_table_schema_columns
from dlt.extract.exceptions import DataItemRequiredForDynamicTableHints
from phlo.capabilities.interfaces import TableSchemaObserver
from phlo.exceptions import PhloConfigError

OnSchemaChange = Literal["evolve", "freeze", "discard_columns", "discard_rows"]
StorePolicy = Literal["strict", "additive", "drop_extra"]
ON_SCHEMA_CHANGE_VALUES: tuple[str, ...] = get_args(OnSchemaChange)

# DLT contract mode applied to both the ``columns`` and ``data_type`` entities.
_DLT_MODE = {
    "freeze": "freeze",
    "discard_columns": "discard_value",
    "discard_rows": "discard_row",
}
# Table-store write policy that never contradicts the DLT contract.
_STORE_POLICY: dict[str, StorePolicy] = {
    "evolve": "additive",
    "freeze": "strict",
    "discard_columns": "drop_extra",
    "discard_rows": "strict",
}
# Columns DLT and Phlo add themselves; they are not part of the source contract.
_MANAGED_PREFIXES = ("_dlt_", "_phlo_")
_CONTRACT_MARKER = re.compile(r"Contract on `(?P<entity>\w+)`")


class SchemaChangeError(RuntimeError):
    """The source schema no longer matches the table and ``on_schema_change`` forbids it."""


def resolve_store_schema_policy(
    on_schema_change: str | None, schema_policy: StorePolicy
) -> StorePolicy:
    """Validate the policy pair and return the table-store schema policy to use.

    Raises: PhloConfigError when the value is unknown or when a non-default
    ``schema_policy`` is combined with ``on_schema_change``, which would let the
    two layers contradict each other.
    """
    if on_schema_change is None:
        return schema_policy
    if on_schema_change not in ON_SCHEMA_CHANGE_VALUES:
        raise PhloConfigError(
            message=f"Unknown on_schema_change: {on_schema_change!r}",
            suggestions=[f"Use one of: {', '.join(ON_SCHEMA_CHANGE_VALUES)}"],
        )
    if schema_policy != "strict":
        raise PhloConfigError(
            message=(
                f"on_schema_change={on_schema_change!r} cannot be combined with "
                f"schema_policy={schema_policy!r}"
            ),
            suggestions=[
                "Remove schema_policy: on_schema_change sets the table-store policy too",
            ],
        )
    return _STORE_POLICY[on_schema_change]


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


def _as_source(dlt_source: Any, name: str) -> Any:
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
        message="on_schema_change needs a DLT source or resource to enforce a schema contract",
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
            resource_table = resource.compute_table_schema().get("name")
        except DataItemRequiredForDynamicTableHints:
            resource_table = None
        if not isinstance(resource_table, str):
            raise PhloConfigError(
                message=f"on_schema_change cannot enforce a contract on resource {resource.name!r}",
                suggestions=["Give the resource a fixed table_name"],
            )
        resource.apply_hints(schema_contract=contract)
        source.schema.update_table(
            {
                "name": resource_table,
                "columns": {name: dict(hint) for name, hint in columns.items()},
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
    detail = re.search(r"(Column: `[^`]+` .*?)(?:\n|Offending|$)", message, re.S)
    reason = re.search(r"(Can't [^\n]*?\.)(?: Offending|\n|$)", message)
    found = (
        (reason.group(1) if reason else detail.group(1) if detail else message).strip().rstrip(".")
    )
    return SchemaChangeError(
        f"Schema change rejected for {table_name} (on_schema_change={mode!r}): {found}. "
        "Nothing was written. Set on_schema_change to 'evolve', 'discard_columns' or "
        "'discard_rows' to accept the change, or migrate the table first."
    )

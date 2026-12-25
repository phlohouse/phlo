"""Engine-neutral ``on_schema_change`` policy: values, store mapping, Arrow enforcement.

``on_schema_change`` selects what happens when upstream data no longer matches the
destination table. An engine that sees rows in flight may enforce it with its own
mechanism (phlo-dlt uses DLT schema contracts); an engine that stages Arrow data
before the table commit uses :func:`apply_arrow_schema_change`. Either way the
value also fixes the table store's write ``schema_policy`` so both layers agree.
"""

from __future__ import annotations

from typing import Any, Literal, get_args

from phlo.exceptions import PhloConfigError

OnSchemaChange = Literal["evolve", "freeze", "discard_columns", "discard_rows"]
StorePolicy = Literal["strict", "additive", "drop_extra"]
ON_SCHEMA_CHANGE_VALUES: tuple[str, ...] = get_args(OnSchemaChange)

# Table-store write policy that never contradicts the chosen behaviour.
_STORE_POLICY: dict[str, StorePolicy] = {
    "evolve": "additive",
    "freeze": "strict",
    "discard_columns": "drop_extra",
    "discard_rows": "strict",
}
# Columns phlo and engines add themselves; they are not part of the source contract.
MANAGED_PREFIXES = ("_dlt_", "_phlo_")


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


def apply_arrow_schema_change(table: Any, known: Any, *, mode: str, table_name: str) -> Any:
    """Enforce ``mode`` on a staged Arrow table against the destination's Arrow schema.

    ``known`` is the destination's ``pyarrow.Schema`` or ``None`` when the table does
    not exist yet (the first load defines it). A column is *changed* when it is absent
    from the destination or its type differs. ``evolve`` passes everything through;
    ``freeze`` raises naming the first changed column; ``discard_columns`` drops
    changed columns; ``discard_rows`` drops rows that carry a value in a changed column.

    Raises: SchemaChangeError under ``freeze``.
    """
    import pyarrow as pa

    if mode == "evolve" or known is None:
        return table
    expected = {field.name: field.type for field in known}
    changed = [
        field.name
        for field in table.schema
        if not field.name.startswith(MANAGED_PREFIXES)
        and (field.name not in expected or not _compatible(field.type, expected[field.name]))
    ]
    if not changed:
        return table
    if mode == "freeze":
        column = changed[0]
        reason = (
            f"new column `{column}`"
            if column not in expected
            else f"column `{column}` changed type from {expected[column]} to "
            f"{table.schema.field(column).type}"
        )
        raise SchemaChangeError(
            f"Schema change rejected for {table_name} (on_schema_change='freeze'): {reason}. "
            "Nothing was written. Set on_schema_change to 'evolve', 'discard_columns' or "
            "'discard_rows' to accept the change, or migrate the table first."
        )
    if mode == "discard_columns":
        return table.drop_columns(changed)
    if mode == "discard_rows":
        valid = [table.column(column).is_valid().to_pylist() for column in changed]
        keep = [not any(flags[row] for flags in valid) for row in range(table.num_rows)]
        kept = table.filter(pa.array(keep, pa.bool_()))
        return kept.drop_columns(changed)
    raise PhloConfigError(
        message=f"Unknown on_schema_change: {mode!r}",
        suggestions=[f"Use one of: {', '.join(ON_SCHEMA_CHANGE_VALUES)}"],
    )


def _compatible(actual: Any, expected: Any) -> bool:
    import pyarrow as pa

    if actual == expected:
        return True
    # Arrow string flavours and widened integers are not drift.
    if pa.types.is_string(actual) or pa.types.is_large_string(actual):
        return pa.types.is_string(expected) or pa.types.is_large_string(expected)
    if pa.types.is_integer(actual) and pa.types.is_integer(expected):
        return True
    if pa.types.is_floating(actual) and pa.types.is_floating(expected):
        return True
    # A decimal states the width of its values and a timestamp its unit; the table
    # store widens them or refuses what does not fit.
    if pa.types.is_timestamp(actual) and pa.types.is_timestamp(expected):
        return True
    return pa.types.is_decimal(actual) and pa.types.is_decimal(expected)

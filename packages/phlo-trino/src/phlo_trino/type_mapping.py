"""Schema-aware type mapping utilities for Trino to Pandas conversion.

apply_schema_types coerces a DataFrame with the type hints of a Pandera schema,
so a query's columns do not need to be converted by hand.
"""

from __future__ import annotations

import types
from typing import Annotated, Any, Union, get_args, get_origin

import pandas as pd
from phlo.logging import get_logger

logger = get_logger(__name__)


def _value_type(type_hint: Any) -> Any:
    """The type of one value: ``int`` for ``Series[int]`` and for ``int | None``."""
    origin = get_origin(type_hint)
    if origin is Annotated or str(getattr(origin, "__module__", "")).startswith("pandera."):
        return _value_type(get_args(type_hint)[0])
    if origin in (types.UnionType, Union):
        values = [item for item in get_args(type_hint) if item is not type(None)]
        return _value_type(values[0]) if len(values) == 1 else type_hint
    return type_hint


def apply_schema_types(
    df: pd.DataFrame,
    schema_class: type[Any],
) -> pd.DataFrame:
    """Apply types from a Pandera schema to a DataFrame.

    This eliminates manual type conversion code in quality checks.
    Uses the schema's type hints to coerce DataFrame columns.

    Example:
        from phlo_trino.type_mapping import apply_schema_types
        from workflows.schemas.orders import FactOrders

        df = trino.query("SELECT * FROM gold.fct_orders")
        df = apply_schema_types(df, FactOrders)
        # Types are now correct for validation
    """
    from typing import get_type_hints

    hints = get_type_hints(schema_class)

    for col_name, type_hint in hints.items():
        if col_name not in df.columns:
            continue

        type_hint = _value_type(type_hint)

        # Apply type conversion based on Python type hint
        try:
            if type_hint is int:
                df[col_name] = pd.to_numeric(df[col_name], errors="coerce").astype("Int64")
            elif type_hint is float:
                df[col_name] = pd.to_numeric(df[col_name], errors="coerce")
            elif type_hint is str:
                df[col_name] = df[col_name].astype("string")
            elif type_hint is bool:
                df[col_name] = df[col_name].astype("boolean")
            # datetime types are usually handled by Pandera coerce=True
        # Coercion is best-effort: a failed conversion leaves the column
        # unchanged instead of failing the load.
        except Exception:
            logger.debug("type_coercion_skipped", column=col_name, target_type=str(type_hint))

    return df

"""Find the query engine a quality check runs on, without naming engines.

``backend`` on ``@phlo.quality`` names a query engine; leaving it out uses the
project's configured default (``capabilities.defaults.query_engine``), the only
installed engine, or the query-engine family default. The
engine comes from, in order:

1. a runtime resource with that name (how Dagster hands over a routed Trino
   resource, or how tests hand over a DuckDB connection);
2. the ``query_engine`` capability registered under that name by any engine
   plugin (Trino, ClickHouse, ...);
3. a local in-process engine phlo bundles for tests (``duckdb``).

Engines that implement :class:`phlo.capabilities.TabularQueryEngine` are used
directly. Other resources only need a DB-API ``cursor()`` or ``execute()``; their NaN predicate
comes from the registered engine of the same name, else ``isnan(x)``.
"""

from __future__ import annotations

from contextlib import nullcontext
from importlib import metadata
from typing import TYPE_CHECKING, Any

import pandas as pd
from phlo.capabilities import QueryRows, RuntimeContext, TabularQueryEngine
from phlo.capabilities.refs import engine_on_ref
from phlo.capabilities.resolver import (
    FAMILY_DEFAULT_CAPABILITIES,
    configured_capability_name,
    list_capabilities,
    resolve_capability,
)
from phlo.capabilities.runtime import routing_from_context

if TYPE_CHECKING:
    from collections.abc import Callable


class CursorQueryEngine:
    """Adapt a DB-API resource to the tabular contract.

    The resource either runs statements itself (``execute(sql)`` returning a
    cursor-like result, as DuckDB and sqlite do) or opens cursors (``cursor()``).
    ``execute`` wins: a DuckDB cursor is a new connection that cannot see the
    relations registered on the resource.
    """

    def __init__(self, resource: Any, is_nan: Callable[[str], str] | None = None) -> None:
        self._resource = resource
        self._is_nan = is_nan or (lambda expression: f"isnan({expression})")

    def query(self, sql: str) -> QueryRows:
        if not hasattr(self._resource, "execute"):
            cursor = self._resource.cursor()
            manager = cursor if hasattr(cursor, "__enter__") else nullcontext(cursor)
        else:
            manager = nullcontext(None)
        with manager as active:
            if active is None:
                active = self._resource.execute(sql)
            else:
                active.execute(sql)
            if not active.description:
                raise ValueError("The query engine did not return column metadata")
            description = active.description
            rows = [tuple(row) for row in active.fetchall()]
        return QueryRows(
            columns=[str(column[0]) for column in description],
            column_types=[str(column[1]) for column in description],
            rows=rows,
        )

    def is_nan(self, expression: str) -> str:
        return self._is_nan(expression)


def _duckdb() -> Any:
    try:
        import duckdb
    except Exception as exc:  # noqa: BLE001  # reason: surface the missing engine cleanly
        raise ValueError("The duckdb engine needs the duckdb package installed") from exc
    return duckdb.connect()


# In-process engines for local runs and tests, used only when no runtime
# resource or registered engine has the requested name.
_LOCAL_ENGINES: dict[str, Callable[[], Any]] = {"duckdb": _duckdb}


def _runtime_resource(runtime: RuntimeContext, name: str) -> Any | None:
    resources = getattr(runtime, "resources", None)
    if isinstance(resources, dict):
        found = resources.get(name)
    else:
        found = getattr(resources, name, None) if resources is not None else None
    if found is None and hasattr(runtime, "get_resource"):
        try:
            found = runtime.get_resource(name)
        except Exception:  # noqa: BLE001  # reason: an absent resource
            found = None
    return found


def _install_hint(engine_name: str) -> str:
    """Name this package's extra for the engine when it declares one."""
    try:
        extras = metadata.metadata("phlo-pandera").get_all("Provides-Extra") or []
    except metadata.PackageNotFoundError:
        extras = []
    if engine_name in extras:
        return f"install 'phlo-pandera[{engine_name}]'"
    return "install its package"


def query_engine_name(runtime: RuntimeContext, name: str | None = None) -> str:
    """Return the query engine quality checks run on: ``name``, else the selected one."""
    registered = resolve_capability("query_engine", name, runtime=runtime)
    engine_name = (
        name
        or (registered.name if registered is not None else None)
        or configured_capability_name("query_engine", runtime=runtime)
        or FAMILY_DEFAULT_CAPABILITIES.get("query_engine")
    )
    if engine_name is None:
        raise ValueError("No query engine selected for quality checks")
    return engine_name


def resolve_query_engine(
    runtime: RuntimeContext, name: str | None = None
) -> tuple[str, TabularQueryEngine]:
    """Return the engine name and a tabular engine for ``name`` (or the default)."""
    engine_name = query_engine_name(runtime, name)
    registered = resolve_capability("query_engine", engine_name, runtime=runtime)
    engine = _runtime_resource(runtime, engine_name)
    if engine is None and registered is not None:
        engine = registered.provider
    if engine is None and engine_name in _LOCAL_ENGINES:
        engine = _LOCAL_ENGINES[engine_name]()
    if engine is None:
        installed = sorted(list_capabilities("query_engine"))
        raise ImportError(
            f"No query engine named {engine_name!r} is installed "
            f"(installed: {', '.join(installed) or 'none'}); "
            f"{_install_hint(engine_name)}, or set backend= or "
            "capabilities.defaults.query_engine in phlo.yaml"
        )
    engine = engine_on_ref(engine, engine_name, routing_from_context(runtime).ref)
    if isinstance(engine, TabularQueryEngine):
        return engine_name, engine
    if not hasattr(engine, "cursor") and not hasattr(engine, "execute"):
        raise ValueError(f"Query engine {engine_name!r} cannot run SQL for quality checks")
    dialect = registered.provider if registered is not None else None
    is_nan = dialect.is_nan if isinstance(dialect, TabularQueryEngine) else None
    return engine_name, CursorQueryEngine(engine, is_nan)


_FLOAT_TYPES = ("real", "double", "float")
_TIMESTAMP_TYPES = ("timestamp", "datetime")


def _base_type(type_name: str) -> str:
    """Normalise engine type names such as ``Nullable(Float64)`` or ``timestamp(6)``."""
    lowered = type_name.strip().lower()
    unwrapped = True
    while unwrapped:
        unwrapped = False
        for wrapper in ("nullable(", "lowcardinality("):
            if lowered.startswith(wrapper) and lowered.endswith(")"):
                lowered = lowered[len(wrapper) : -1]
                unwrapped = True
    return lowered


def load_frame(engine: TabularQueryEngine, sql: str) -> pd.DataFrame:
    """Run ``sql`` and return a DataFrame noting floating and timestamp columns."""
    result = engine.query(sql)
    frame = pd.DataFrame(result.rows, columns=result.columns)
    types = dict(zip(result.columns, map(_base_type, result.column_types), strict=False))
    frame.attrs["floating_columns"] = {
        column for column, kind in types.items() if kind.startswith(_FLOAT_TYPES)
    }
    frame.attrs["timestamp_columns"] = {
        column for column, kind in types.items() if kind.startswith(_TIMESTAMP_TYPES)
    }
    return frame


__all__ = ["CursorQueryEngine", "load_frame", "resolve_query_engine"]

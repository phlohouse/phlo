"""Quality checks find their query engine by name, not by special-casing engines."""

from __future__ import annotations

from types import SimpleNamespace

import duckdb
import pytest
from phlo.capabilities import QueryRows, TabularQueryEngine
from phlo.capabilities.registry import get_capability_registry
from phlo.capabilities.specs import QueryEngineSpec
from phlo.exceptions import PhloConfigError

from phlo_pandera.query_engines import CursorQueryEngine, load_frame, resolve_query_engine


class _Engine:
    def __init__(self, rows: QueryRows) -> None:
        self.rows = rows
        self.queries: list[str] = []

    def query(self, sql: str) -> QueryRows:
        self.queries.append(sql)
        return self.rows

    def is_nan(self, expression: str) -> str:
        return f"isNaN({expression})"


def _runtime(**resources):
    return SimpleNamespace(resources=resources, get_resource=lambda name: None)


@pytest.fixture
def registered_engine():
    registry = get_capability_registry()
    saved = registry.list("query_engine")
    engine = _Engine(QueryRows(columns=["x"], column_types=["Float64"], rows=[(1.0,)]))
    # The only installed engine, whatever earlier tests registered.
    registry.clear("query_engine")
    registry.register("query_engine", QueryEngineSpec(name="column-store", provider=engine))
    try:
        yield engine
    finally:
        registry.clear("query_engine")
        for spec in saved:
            registry.register("query_engine", spec)


def test_registered_engine_is_used_by_name(registered_engine) -> None:
    name, engine = resolve_query_engine(_runtime(), "column-store")

    assert name == "column-store"
    assert engine is registered_engine
    assert isinstance(engine, TabularQueryEngine)


def test_runtime_resource_wins_and_borrows_the_registered_dialect(registered_engine) -> None:
    connection = duckdb.connect()

    name, engine = resolve_query_engine(_runtime(**{"column-store": connection}), "column-store")

    assert name == "column-store"
    assert isinstance(engine, CursorQueryEngine)
    assert engine.is_nan("v") == "isNaN(v)"
    assert engine.query("SELECT 1 AS one").rows == [(1,)]


@pytest.fixture
def no_registered_engines():
    registry = get_capability_registry()
    saved = registry.list("query_engine")
    # Without a plugin, even when an earlier test discovered phlo-duckdb.
    registry.clear("query_engine")
    try:
        yield
    finally:
        for spec in saved:
            registry.register("query_engine", spec)


@pytest.mark.usefixtures("no_registered_engines")
def test_local_duckdb_runs_without_a_plugin() -> None:
    _, engine = resolve_query_engine(_runtime(), "duckdb")

    frame = load_frame(engine, "SELECT 1.5::DOUBLE AS d, TIMESTAMP '2025-01-01' AS t, 1 AS i")

    assert frame.attrs["floating_columns"] == {"d"}
    assert frame.attrs["timestamp_columns"] == {"t"}
    assert engine.is_nan("d") == "isnan(d)"


TRY = "try-orders-1-20261225120000"


def test_a_check_in_a_try_reads_the_private_copy(registered_engine) -> None:
    runtime = _runtime()
    runtime.tags = {"phlo/ref": TRY}
    asked = []
    registered_engine.for_ref = lambda ref: asked.append(ref) or registered_engine

    resolve_query_engine(runtime, "column-store")

    assert asked == [TRY]


@pytest.mark.usefixtures("registered_engine")
@pytest.mark.parametrize("resources", [{}, {"column-store": duckdb.connect()}])
def test_a_check_in_a_try_refuses_an_engine_that_would_read_the_live_tables(resources) -> None:
    runtime = _runtime(**resources)
    runtime.tags = {"phlo/ref": TRY}

    with pytest.raises(PhloConfigError, match="cannot read the private copy"):
        resolve_query_engine(runtime, "column-store")

    runtime.tags = {"phlo/ref": "main"}
    assert resolve_query_engine(runtime, "column-store")


def test_unknown_engine_fails_closed_with_install_hint() -> None:
    with pytest.raises(ImportError, match="No query engine named 'nowhere' is installed"):
        resolve_query_engine(_runtime(), "nowhere")


def test_wrapped_engine_types_are_normalised() -> None:
    engine = _Engine(
        QueryRows(
            columns=["f", "t", "s"],
            column_types=["Nullable(Float64)", "LowCardinality(Nullable(DateTime64(3)))", "String"],
            rows=[(1.0, None, "a")],
        )
    )

    frame = load_frame(engine, "SELECT 1")

    assert frame.attrs["floating_columns"] == {"f"}
    assert frame.attrs["timestamp_columns"] == {"t"}


def test_quality_events_name_the_engine_that_ran(registered_engine) -> None:
    from phlo_pandera.decorator_helpers import _make_emitters

    runtime = SimpleNamespace(resources={}, get_resource=lambda name: None, run_id="r1")
    emitter, telemetry = _make_emitters(runtime, "orders", None, "phlo", None)

    assert emitter._context.tags["backend"] == "column-store"
    assert telemetry._context.tags["backend"] == "column-store"


def test_runtime_duckdb_connection_sees_registered_relations() -> None:
    import pandas as pd

    connection = duckdb.connect()
    connection.register("observed_rows", pd.DataFrame({"id": [1]}))

    _, engine = resolve_query_engine(_runtime(duckdb=connection), "duckdb")

    assert engine.query("SELECT id FROM observed_rows").rows == [(1,)]

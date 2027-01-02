"""Tests for Trino publishing helpers.

Covers table-reference candidate ordering with fallback from
catalog-qualified to schema-qualified names, retry rules keyed on
table-not-found introspection errors only, publish-target default
resolution, and correlation propagation onto publish and lineage events.
"""

from __future__ import annotations

import pytest
from phlo.hooks.events import LineageEvent, PublishEvent, TelemetryEvent

import phlo_trino.publishing as publishing
from phlo_trino.publishing import (
    _describe_trino_table,
    _is_retryable_introspection_error,
    _resolve_publish_target,
    _trino_table_ref_candidates,
)


@pytest.fixture(autouse=True)
def _project(tmp_path, monkeypatch) -> None:
    """Where the copies that were published are recorded."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))


class _FakeCursor:
    """Test cursor double that replays canned Trino responses."""

    def __init__(self, trino: _FakeTrino) -> None:
        """Initialize the fake cursor with its parent client."""
        self._trino = trino
        self._rows: list[tuple[object, ...]] = []

    def __enter__(self) -> _FakeCursor:
        """Return this cursor instance for context-manager usage."""
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        """Close the context manager; arguments are ignored."""
        return

    def execute(self, query: str) -> None:
        """Record and resolve a fake query, raising when the response is an exception."""
        self._trino.queries.append(query)
        response = self._trino.get_response(query)
        if isinstance(response, Exception):
            raise response
        self._rows = list(response or [])

    def fetchall(self) -> list[tuple[object, ...]]:
        """Return rows from the last executed query."""
        return self._rows


class _FakeTrino:
    """Test Trino client double with deterministic query responses."""

    def __init__(
        self,
        responses: dict[str, object],
        sequence_responses: dict[str, list[object]] | None = None,
    ) -> None:
        """Initialize static and queued query responses."""
        self.responses = responses
        self.sequence_responses = {
            query: list(values) for query, values in (sequence_responses or {}).items()
        }
        self.queries: list[str] = []

    def get_response(self, query: str) -> object:
        """Return the next queued response for a query, else its static response."""
        queued = self.sequence_responses.get(query)
        if queued:
            return queued.pop(0)
        return self.responses.get(query)

    def cursor(self) -> _FakeCursor:
        """Create a fake cursor bound to this client."""
        return _FakeCursor(self)


def test_trino_table_ref_candidates_include_three_and_two_part_variants() -> None:
    """Ensures table reference candidates include three-part and schema/table forms."""
    refs = _trino_table_ref_candidates("iceberg.raw_marts.posts_mart")

    assert refs == [
        '"iceberg"."raw_marts"."posts_mart"',
        "iceberg.raw_marts.posts_mart",
        '"raw_marts"."posts_mart"',
        "raw_marts.posts_mart",
    ]


def test_describe_trino_table_falls_back_to_schema_table_reference() -> None:
    """Verifies fallback to schema/table reference after catalog-qualified failures."""
    trino = _FakeTrino(
        {
            'DESCRIBE "iceberg"."raw_marts"."posts_mart"': RuntimeError("http 404"),
            'SHOW COLUMNS FROM "iceberg"."raw_marts"."posts_mart"': RuntimeError("http 404"),
            "DESCRIBE iceberg.raw_marts.posts_mart": RuntimeError("http 404"),
            "SHOW COLUMNS FROM iceberg.raw_marts.posts_mart": RuntimeError("http 404"),
            'DESCRIBE "raw_marts"."posts_mart"': [
                ("id", "bigint"),
                ("title", "varchar"),
            ],
        }
    )

    columns, resolved_ref = _describe_trino_table(trino, "iceberg.raw_marts.posts_mart")

    assert resolved_ref == '"raw_marts"."posts_mart"'
    assert columns == [
        ("id", "bigint", '"id"'),
        ("title", "text", '"title"'),
    ]
    assert trino.queries[:3] == [
        'DESCRIBE "iceberg"."raw_marts"."posts_mart"',
        "DESCRIBE iceberg.raw_marts.posts_mart",
        'DESCRIBE "raw_marts"."posts_mart"',
    ]
    assert 'SHOW COLUMNS FROM "iceberg"."raw_marts"."posts_mart"' not in trino.queries
    assert "SHOW COLUMNS FROM iceberg.raw_marts.posts_mart" not in trino.queries


def test_describe_trino_table_retries_after_table_not_found() -> None:
    """Verifies retry occurs when introspection fails with table-not-found error."""
    trino = _FakeTrino(
        responses={},
        sequence_responses={
            'DESCRIBE "iceberg"."raw_marts"."posts_mart"': [
                RuntimeError(
                    "TrinoUserError(type=USER_ERROR, name=TABLE_NOT_FOUND, "
                    'message="table does not exist")'
                ),
                [("id", "bigint"), ("title", "varchar")],
            ]
        },
    )

    columns, resolved_ref = _describe_trino_table(trino, "iceberg.raw_marts.posts_mart")

    assert resolved_ref == '"iceberg"."raw_marts"."posts_mart"'
    assert columns == [
        ("id", "bigint", '"id"'),
        ("title", "text", '"title"'),
    ]
    assert trino.queries.count('DESCRIBE "iceberg"."raw_marts"."posts_mart"') == 2


def test_describe_trino_table_skips_non_retryable_candidate_after_first_failure() -> None:
    """Verifies non-retryable candidates are not retried after first failure."""
    trino = _FakeTrino(
        responses={},
        sequence_responses={
            'DESCRIBE "iceberg"."raw_marts"."posts_mart"': [
                RuntimeError("permission denied"),
                RuntimeError("should not execute"),
            ],
            "DESCRIBE iceberg.raw_marts.posts_mart": [
                RuntimeError(
                    "TrinoUserError(type=USER_ERROR, name=TABLE_NOT_FOUND, "
                    'message="table does not exist")'
                ),
                [("id", "bigint"), ("title", "varchar")],
            ],
        },
    )

    columns, resolved_ref = _describe_trino_table(trino, "iceberg.raw_marts.posts_mart")

    assert resolved_ref == "iceberg.raw_marts.posts_mart"
    assert columns == [
        ("id", "bigint", '"id"'),
        ("title", "text", '"title"'),
    ]
    assert trino.queries.count('DESCRIBE "iceberg"."raw_marts"."posts_mart"') == 1


def test_retryable_introspection_error_uses_structured_fields() -> None:
    """Verifies structured error fields are recognized as retryable."""

    class _StructuredTrinoError(RuntimeError):
        """Structured exception stub mimicking Trino client errors."""

        def __init__(self) -> None:
            """Initialize the structured Trino error stub."""
            super().__init__("opaque server error")
            self.error_name = "TABLE_NOT_FOUND"
            self.error_type = "USER_ERROR"

    assert _is_retryable_introspection_error(_StructuredTrinoError())


def test_resolve_publish_target_uses_wrapper_defaults() -> None:
    class _PublishTarget:
        resource = object()
        target_system = "postgres"
        default_schema = "serving"

    resource, target_system, schema = _resolve_publish_target(_PublishTarget(), target_schema=None)

    assert resource is _PublishTarget.resource
    assert target_system == "postgres"
    assert schema == "serving"


def test_publish_marts_emits_correlation(monkeypatch) -> None:
    class RecordingBus:
        def __init__(self) -> None:
            self.events: list[object] = []

        def emit(self, event: object) -> None:
            self.events.append(event)

    bus = RecordingBus()
    monkeypatch.setattr("phlo.hooks.emitters.get_hook_bus", lambda: bus)
    inserted_rows: list[tuple[object, ...]] = []

    def _record_execute_values(_cursor, _query, rows, page_size) -> None:
        assert page_size == 1000
        inserted_rows.extend(rows)

    monkeypatch.setattr(publishing, "execute_values", _record_execute_values)

    class _FakePostgresCursor:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return None

        def execute(self, query, _values=()) -> None:
            return None

        def fetchall(self):
            return []

    class _FakeTrinoCursor:
        def __init__(self) -> None:
            self._rows: list[tuple[object, ...]] = []

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return None

        def execute(self, query: str) -> None:
            if query.startswith(("DESCRIBE ", "SHOW COLUMNS FROM ")):
                self._rows = [
                    ("order_id", "bigint"),
                    ("status", "varchar"),
                    ("amount", "double"),
                ]
                return
            if query.startswith("SELECT "):
                self._rows = [
                    (1, "placed", 10.0),
                    (2, "paid", 12.5),
                    (3, "fulfilled", 18.0),
                ]
                return
            raise AssertionError(f"Unexpected Trino query: {query}")

        def fetchall(self) -> list[tuple[object, ...]]:
            return list(self._rows)

        def fetchmany(self, batch_size: int) -> list[tuple[object, ...]]:
            batch = self._rows[:batch_size]
            self._rows = self._rows[batch_size:]
            return batch

    class _FakeTrino:
        def cursor(self) -> _FakeTrinoCursor:
            return _FakeTrinoCursor()

    class _FakePostgres:
        def cursor(self) -> _FakePostgresCursor:
            return _FakePostgresCursor()

        def commit(self) -> None:
            return None

    class _UnpartitionedDagsterContext:
        asset_key = "publish_orders"
        run_id = "run-88"
        job_name = "__ASSET_JOB"
        has_partition_key = False

        @property
        def partition_key(self) -> str:
            raise RuntimeError("Cannot access partition_key for a non-partitioned run")

    stats = publishing._publish_marts(
        context=_UnpartitionedDagsterContext(),
        trino=_FakeTrino(),
        postgres=_FakePostgres(),
        target_system="postgres",
        tables_to_publish={"orders": "silver.orders"},
        data_source="orders",
        target_schema="marts",
        batch_size=1000,
    )

    assert stats["orders"].row_count == 3
    assert stats["orders"].column_count == 3
    assert inserted_rows == [
        (1, "placed", 10.0),
        (2, "paid", 12.5),
        (3, "fulfilled", 18.0),
    ]
    publish_event = next(event for event in bus.events if isinstance(event, PublishEvent))
    telemetry_event = next(event for event in bus.events if isinstance(event, TelemetryEvent))
    lineage_event = next(event for event in bus.events if isinstance(event, LineageEvent))

    assert publish_event.correlation.run_id == "run-88"
    assert publish_event.correlation.asset_key == "publish_orders"
    assert publish_event.correlation.partition_key is None
    assert telemetry_event.correlation.run_id == "run-88"
    assert telemetry_event.correlation.asset_key == "publish_orders"
    assert telemetry_event.correlation.partition_key is None
    assert lineage_event.correlation.run_id == "run-88"
    assert lineage_event.correlation.asset_key == "publish_orders"
    assert lineage_event.correlation.partition_key is None


def test_resolve_source_table_reference_uses_logical_ref(monkeypatch) -> None:
    class _Relation:
        def render(self) -> str:
            return '"iceberg"."marts"."orders"'

    calls: list[str] = []
    monkeypatch.setattr(
        publishing,
        "ref",
        lambda model_name: calls.append(model_name) or _Relation(),
    )

    assert publishing._resolve_source_table_reference("ref:mrt_orders") == (
        '"iceberg"."marts"."orders"'
    )
    assert calls == ["mrt_orders"]


def test_resolve_source_table_reference_preserves_physical_table() -> None:
    assert publishing._resolve_source_table_reference("marts.orders") == "marts.orders"


@pytest.mark.parametrize("source_table", ["ref:", "ref:   "])
def test_resolve_source_table_reference_rejects_empty_model_name(source_table: str) -> None:
    with pytest.raises(ValueError, match="must include a dbt model name"):
        publishing._resolve_source_table_reference(source_table)


def test_resolve_partition_key_does_not_swallow_runtime_specific_errors() -> None:
    class _ContextWithProviderError:
        @property
        def partition_key(self) -> str:
            raise RuntimeError("Cannot access partition_key for a non-partitioned run")

    with pytest.raises(RuntimeError, match="Cannot access partition_key"):
        publishing._resolve_partition_key(_ContextWithProviderError())


@pytest.mark.parametrize(
    ("published_type", "failure"),
    [
        *(("bigint", step) for step in (None, "empty", "select", "stream", "insert", "swap")),
        *(("integer", step) for step in (None, "empty", "insert", "swap", "rename")),
    ],
)
def test_publication_keeps_serving_rows_until_atomic_replacement(
    tmp_path, monkeypatch, published_type, failure
):
    """Failed reads, loads and swaps preserve the previously published table."""
    import sqlite3
    from contextlib import contextmanager
    from types import SimpleNamespace

    monkeypatch.setattr(
        "psycopg2.extensions.quote_ident",
        lambda name, _connection: '"' + name.replace('"', '""') + '"',
    )
    monkeypatch.setattr(
        "phlo.hooks.emitters.get_hook_bus", lambda: SimpleNamespace(emit=lambda _event: None)
    )
    database = tmp_path / "marts.sqlite"
    reader = sqlite3.connect(database)
    with reader:
        reader.execute(f"CREATE TABLE orders (id {published_type})")
        reader.execute("INSERT INTO orders VALUES (91)")

    class Postgres:
        def __init__(self):
            self.connection = sqlite3.connect(":memory:")
            self.connection.execute("ATTACH DATABASE ? AS marts", (str(database),))

        @contextmanager
        def cursor(self):
            yield self

        def execute(self, query):
            statement = query.as_string(None)
            if statement.startswith("CREATE SCHEMA"):
                return
            if not self.connection.in_transaction:
                self.connection.execute("BEGIN")
            if failure == "swap" and statement.startswith(("DROP TABLE", "DELETE FROM")):
                raise RuntimeError("swap failed")
            if failure == "rename" and statement.startswith("ALTER TABLE"):
                raise RuntimeError("rename failed")
            self.connection.execute(statement)

        def commit(self):
            self.connection.commit()

        def rollback(self):
            self.connection.rollback()

    class Trino:
        fetched = False

        @contextmanager
        def cursor(self):
            yield self

        def execute(self, query):
            if query.startswith("SELECT") and failure == "select":
                raise RuntimeError("select failed")

        def fetchall(self):
            return [("id", "bigint")]

        def fetchmany(self, _batch_size):
            assert reader.execute("SELECT * FROM orders").fetchall() == [(91,)]
            if failure == "empty":
                return []
            if self.fetched:
                if failure == "stream":
                    raise RuntimeError("stream failed")
                return []
            self.fetched = True
            return [(2,), (7,)]

    def insert(cursor, query, rows, page_size):
        cursor.connection.executemany(query.as_string(None).replace("%s", "(?)"), rows)
        if failure == "insert":
            raise RuntimeError("insert failed")

    def columns(cursor, schema, table):
        described = cursor.connection.execute(f'PRAGMA "{schema}".table_info("{table}")')
        return [(name, kind.lower()) for _position, name, kind, *_rest in described]

    monkeypatch.setattr(publishing, "execute_values", insert)
    monkeypatch.setattr(publishing, "_published_columns", columns)
    postgres = Postgres()
    try:
        kwargs = {
            "context": SimpleNamespace(),
            "trino": Trino(),
            "postgres": postgres,
            "tables_to_publish": {"orders": "silver.orders"},
            "data_source": "orders",
        }
        if failure not in {None, "empty"}:
            with pytest.raises(RuntimeError, match=f"{failure} failed"):
                publishing.publish_marts_to_postgres(**kwargs)
            expected = [(91,)]
        else:
            stats = publishing.publish_marts_to_postgres(**kwargs)
            expected = [] if failure == "empty" else [(2,), (7,)]
            assert stats == {"orders": publishing.TablePublishStats(len(expected), 1)}
        assert reader.execute("SELECT * FROM orders").fetchall() == expected
        assert reader.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall() == [
            ("orders",)
        ]
    finally:
        postgres.connection.close()
        reader.close()


_POLICY_CONFIG = {
    "access_policies": [
        {
            "table": "silver.orders",
            "users": ["analyst"],
            "column_masks": {"status": "'***'"},
            "row_filter": "amount > 11",
        }
    ]
}


def _policies(config: dict) -> object:
    from phlo.security.labelled import parse_access_policies

    return parse_access_policies(config)


def test_protected_tables_are_published_masked_and_filtered() -> None:
    policies = _policies(_POLICY_CONFIG)
    policy = publishing._protecting_policy(policies, "iceberg.silver.orders")
    assert policy is not None
    relation = publishing._masked_relation(policy, '"silver"."orders"', ["order_id", "STATUS"])
    assert relation == (
        '(SELECT "order_id", \'***\' AS "STATUS" FROM "silver"."orders" '
        "WHERE amount > 11) AS phlo_masked"
    )
    assert publishing._protecting_policy(policies, "silver.customers") is None
    assert publishing._protecting_policy(policies, "orders") is policy
    assert publishing._protecting_policy(None, "silver.orders") is None


def test_publish_reads_a_protected_table_through_its_policy(monkeypatch, tmp_path) -> None:
    from phlo.security.copies import Copied, copies

    queries: list[str] = []
    monkeypatch.setattr(publishing, "execute_values", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(publishing, "_publishing_policies", lambda: _policies(_POLICY_CONFIG))

    class _Cursor:
        def __init__(self) -> None:
            self._rows: list[tuple[object, ...]] = []

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return None

        def execute(self, query: object, _values: object = ()) -> None:
            if not isinstance(query, str) or "pg_attribute" in query:  # for Postgres
                self._rows = []
                return
            queries.append(query)
            if query.startswith(("DESCRIBE ", "SHOW COLUMNS FROM ")):
                self._rows = [("order_id", "bigint"), ("status", "varchar")]
            else:
                self._rows = []

        def fetchall(self):
            return list(self._rows)

        def fetchmany(self, _size: int):
            rows, self._rows = self._rows, []
            return rows

    class _Connection:
        def cursor(self) -> _Cursor:
            return _Cursor()

        def commit(self) -> None:
            return None

    def publish(**kwargs: object) -> None:
        publishing._publish_marts(
            context=None,
            trino=_Connection(),
            postgres=_Connection(),
            target_system="postgres",
            tables_to_publish={"orders": "silver.orders"},
            data_source="orders",
            target_schema="marts",
            batch_size=10,
            **kwargs,
        )

    publish()
    select = next(query for query in queries if query.startswith("SELECT "))
    assert "'***' AS \"status\"" in select and "WHERE amount > 11" in select
    (copy,) = copies(tmp_path)
    assert (copy.name, copy.on_purpose) == ("marts.orders in postgres", False)
    assert list(copy.holds) == [
        Copied("silver.orders", {"order_id": None, "status": "'***'"}, "amount > 11")
    ]

    queries.clear()
    monkeypatch.setattr(
        publishing, "_publishing_policies", lambda: pytest.fail("policies were read")
    )
    publish(apply_access_policies=False)
    select = next(query for query in queries if query.startswith("SELECT "))
    assert "phlo_masked" not in select
    (copy,) = copies(tmp_path)
    assert copy.on_purpose


def test_policies_for_another_engine_stop_publishing(monkeypatch) -> None:
    config = {**_POLICY_CONFIG, "capabilities": {"defaults": {"query_engine": "duckdb"}}}
    monkeypatch.setattr("phlo.config.project.load_project_config", lambda *_args: config)
    with pytest.raises(ValueError, match="publishing reads through Trino"):
        publishing._publishing_policies()


def test_invalid_policies_stop_publishing(monkeypatch) -> None:
    monkeypatch.setattr(
        "phlo.config.project.load_project_config",
        lambda *_args: {"access_policies": [{"table": "x"}]},
    )
    with pytest.raises(ValueError, match="access_policies.0"):
        publishing._publishing_policies()


def test_a_published_copy_hides_what_any_policy_on_the_table_hides() -> None:
    policies = _policies(
        {
            "access_policies": [
                {"table": "silver.orders", "users": ["ana"], "column_masks": {"email": "'***'"}},
                {"table": "silver.orders", "users": ["bob"], "column_masks": {"card": "NULL"}},
                {
                    "table": "silver.orders",
                    "catalog": "lake",
                    "roles": ["viewer"],
                    "row_filter": "n < 5",
                },
                {"table": "gold.orders", "users": ["ana"], "column_masks": {"phone": "NULL"}},
            ]
        }
    )

    def hidden(table: str) -> tuple[set[str], str | None]:
        policy = publishing._protecting_policy(policies, table)
        assert policy is not None
        return set(policy.column_masks), policy.row_filter

    assert hidden("lake.silver.orders") == ({"email", "card"}, "n < 5")
    assert hidden("lake_dev.silver.orders") == ({"email", "card"}, "n < 5")
    assert hidden("other.silver.orders") == ({"email", "card"}, None)
    assert hidden("orders") == ({"email", "card", "phone"}, "n < 5")


def test_binary_columns_are_published_as_bytes() -> None:
    assert publishing._TRINO_TO_PG_SIMPLE["varbinary"] == "bytea"


@pytest.mark.parametrize("same_columns", [True, False])
def test_a_published_table_keeps_its_views_or_says_which_are_in_the_way(
    monkeypatch, same_columns: bool
) -> None:
    from types import SimpleNamespace

    import psycopg2

    class _InTheWay(psycopg2.Error):
        pgcode = "2BP01"
        diag = SimpleNamespace(message_detail="view marts.v depends on table marts.orders")

    ran: list[str] = []

    class _Cursor:
        def execute(self, query) -> None:
            statement = query.as_string(None)
            if statement.startswith("DROP TABLE IF EXISTS"):
                raise _InTheWay()
            ran.append(statement.split(" ")[0])

    monkeypatch.setattr("psycopg2.extensions.quote_ident", lambda name, _connection: f'"{name}"')
    monkeypatch.setattr(
        publishing,
        "_published_columns",
        lambda _cursor, _schema, table: [
            ("id", "bigint" if same_columns or table == "staged" else "integer")
        ],
    )
    if same_columns:
        publishing._put_in_place(_Cursor(), "marts", "staged", "orders")
        assert ran == ["DELETE", "INSERT", "DROP"]
    else:
        with pytest.raises(RuntimeError, match="view marts.v depends.*generate-views"):
            publishing._put_in_place(_Cursor(), "marts", "staged", "orders")
        assert ran == []

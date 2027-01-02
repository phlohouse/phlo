"""Whole-run SQL sequence and masking checks for Trino-to-Postgres publishing.

Drives ``publish_marts_to_postgres`` against small in-memory Trino and Postgres
fakes that record every statement in order.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

import pytest
from psycopg2 import sql

from phlo_trino import publishing


@pytest.fixture(autouse=True)
def _project(tmp_path, monkeypatch) -> None:
    """Where the copies that were published are recorded."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))


def _render_sql(query: Any) -> str:
    if isinstance(query, sql.Composed):
        return "".join(_render_sql(part) for part in query.seq)
    if isinstance(query, sql.SQL):
        return query.string
    if isinstance(query, sql.Identifier):
        return ".".join(f'"{s}"' for s in query.strings)
    return str(query)


@dataclass
class _FakeTrino:
    columns: list[tuple[str, str]]
    rows: list[tuple[Any, ...]]
    queries: list[str] = field(default_factory=list)

    def cursor(self) -> Any:
        trino = self

        class _Cursor:
            def __enter__(self) -> _Cursor:
                return self

            def __exit__(self, *args: object) -> None:
                return None

            def execute(self, query: str) -> None:
                trino.queries.append(query)
                self._last = query

            def fetchall(self) -> list[tuple[Any, ...]]:
                if self._last.startswith("DESCRIBE"):
                    return list(trino.columns)
                return list(trino.rows)

            def fetchmany(self, size: int) -> list[tuple[Any, ...]]:
                if not getattr(self, "_drained", False):
                    self._drained = True
                    return list(trino.rows)
                return []

        return _Cursor()


@dataclass
class _FakePostgres:
    statements: list[str] = field(default_factory=list)
    commits: int = 0
    rollbacks: int = 0

    def cursor(self) -> Any:
        pg = self

        class _Cursor:
            def __enter__(self) -> _Cursor:
                return self

            def __exit__(self, *args: object) -> None:
                return None

            def execute(self, query: Any, params: Any = None) -> None:
                pg.statements.append(_render_sql(query))

            def executemany(self, query: Any, rows: Any) -> None:
                pg.statements.append(f"{_render_sql(query)} [{len(list(rows))} rows]")

        return _Cursor()

    def commit(self) -> None:
        self.commits += 1

    def rollback(self) -> None:
        self.rollbacks += 1


def test_publish_marts_creates_schema_and_applies_masking_policy(monkeypatch) -> None:
    trino = _FakeTrino(
        columns=[("id", "bigint"), ("email", "varchar")],
        rows=[(1, "redacted@example.com")],
    )
    postgres = _FakePostgres()

    class _FakePolicy:
        table = "marts.customers"
        column_masks = {"email": "'***'"}
        row_filter = "active = true"

        def select_sql(self, *, source_sql: str, column_names: list[str]) -> str:
            return f"SELECT id, '***' AS email FROM {source_sql} WHERE active = true"

    logged: list[tuple[str, dict[str, Any]]] = []
    monkeypatch.setattr(
        publishing.logger,
        "info",
        lambda event, **kw: logged.append((event, kw)),
    )
    seen_policies: list[Any] = []
    monkeypatch.setattr(publishing, "_protecting_policy", lambda policies, ref: _FakePolicy())
    monkeypatch.setattr(publishing, "_publishing_policies", lambda: [_FakePolicy()])
    monkeypatch.setattr(
        publishing,
        "_copy_table",
        lambda **kw: (
            seen_policies.append(kw["policy"])
            or (len(trino.rows), [name for name, *_ in trino.columns])
        ),
    )

    stats = publishing.publish_marts_to_postgres(
        context=SimpleNamespace(run_id="r1"),
        trino=trino,
        postgres=postgres,
        tables_to_publish={"customers": "iceberg.marts.customers"},
        target_schema="published",
        data_source="trino",
    )

    assert postgres.statements[0] == 'CREATE SCHEMA IF NOT EXISTS "published"'
    assert postgres.commits >= 1
    assert stats["customers"].row_count == 1
    assert stats["customers"].column_count == 2
    assert len(seen_policies) == 1
    assert seen_policies[0].table == "marts.customers"
    assert seen_policies[0].column_masks == {"email": "'***'"}
    masked_events = [kw for event, kw in logged if event == "trino_publish_table_masked"]
    assert len(masked_events) == 1
    assert masked_events[0]["masked_columns"] == ["email"]
    assert masked_events[0]["row_filter"] is True


def test_resolve_partition_and_asset_key_fallbacks() -> None:
    ctx_with = SimpleNamespace(
        partition_key="2026-12-01", asset_key=SimpleNamespace(path=["a", "b"])
    )
    assert publishing._resolve_partition_key(ctx_with) == "2026-12-01"
    assert publishing._resolve_asset_key(ctx_with, "fallback") == "a/b"

    ctx_empty = SimpleNamespace(partition_key="", asset_key=None)
    assert publishing._resolve_partition_key(ctx_empty) is None
    assert publishing._resolve_asset_key(ctx_empty, "fallback") == "publish_fallback_marts"


def test_trino_identifier_quoting_error_emission_and_retryable_errors(monkeypatch) -> None:
    import pytest

    # Identifier quoting preserves case when quoted, lowercases when unquoted, rejects empty.
    assert publishing._quote_trino_identifier("MixedCase", was_quoted=True) == '"MixedCase"'
    assert publishing._quote_trino_identifier("MixedCase", was_quoted=False) == '"mixedcase"'
    with pytest.raises(ValueError, match="empty"):
        publishing._quote_trino_identifier("", was_quoted=False)
    assert (
        publishing._quote_trino_qualified_name('iceberg."MixedSchema".Orders')
        == '"iceberg"."MixedSchema"."orders"'
    )
    with pytest.raises(ValueError, match="empty identifier part"):
        publishing._split_trino_qualified_name("iceberg..orders")

    # Failure during publish emits failure event and re-raises.
    events: list[tuple[str, str | None]] = []

    class FakeEmitter:
        def __init__(self, ctx: Any) -> None:
            pass

        def emit_start(self) -> None:
            events.append(("start", None))

        def emit_end(self, *, status: str, error: str | None = None, **kw: Any) -> None:
            events.append((status, error))

    monkeypatch.setattr(publishing, "PublishEventEmitter", FakeEmitter)
    monkeypatch.setattr(publishing, "_ensure_schema", lambda pg, s: None)
    monkeypatch.setattr(
        publishing,
        "_copy_table",
        lambda **kw: (_ for _ in ()).throw(RuntimeError("copy boom")),
    )
    with pytest.raises(RuntimeError, match="copy boom"):
        publishing.publish_marts_to_postgres(
            context=SimpleNamespace(run_id="r1"),
            trino=_FakeTrino([], []),
            postgres=_FakePostgres(),
            tables_to_publish={"orders": "iceberg.marts.orders"},
            target_schema="published",
            data_source="trino",
            apply_access_policies=False,
        )
    assert events == [("start", None), ("failure", "copy boom")]

    # Non-retryable exception with None error_name/error_type returns False.
    class NonRetryable(Exception):
        error_name = None
        error_type = None

    assert publishing._is_retryable_introspection_error(NonRetryable("syntax error")) is False

    class RetryableByType(Exception):
        error_name = None
        error_type = "INSUFFICIENT_RESOURCES"

    assert publishing._is_retryable_introspection_error(RetryableByType("busy")) is True

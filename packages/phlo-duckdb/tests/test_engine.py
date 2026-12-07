"""DuckDB query engine: attaches table stores, runs SQL, and writes dbt profiles."""

from __future__ import annotations

from typing import Any

import pytest

from phlo.capabilities.interfaces import EngineAttachment
from phlo.exceptions import PhloConfigError
from phlo_duckdb import engine
from phlo_duckdb.engine import DuckDBEngine, attach_sql


def test_attach_sql_quotes_values_and_skips_false_options() -> None:
    sql = attach_sql(
        EngineAttachment(
            alias='my"lake',
            path="ducklake:sqlite:/tmp/it's.sqlite",
            options={"data_path": "/data/", "read_only": False, "override_data_path": True},
        )
    )
    assert sql == (
        "ATTACH 'ducklake:sqlite:/tmp/it''s.sqlite' AS \"my\"\"lake\" "
        "(DATA_PATH '/data/', OVERRIDE_DATA_PATH)"
    )


def test_query_resolves_tables_without_the_catalog(attachment: EngineAttachment) -> None:
    rows = DuckDBEngine().query("SELECT id, name FROM raw.events ORDER BY id")
    assert rows.columns == ["id", "name"]
    assert rows.column_types == ["INTEGER", "VARCHAR"]
    assert rows.rows == [(1, "a"), (2, "b"), (3, "c")]
    assert DuckDBEngine().query("SELECT count(*) FROM lake.raw.events").rows == [(3,)]


def test_is_nan_and_execute(attachment: EngineAttachment) -> None:
    db = DuckDBEngine()
    assert db.execute(f"SELECT count(*) FROM events WHERE {db.is_nan('score')}", schema="raw") == [
        (1,)
    ]
    assert db.execute("INSERT INTO raw.events VALUES (4, 'd', 4.0)") == [(1,)]
    assert db.query("SELECT max(id) FROM raw.events").rows == [(4,)]


def test_query_opens_the_store_read_only(attachment: EngineAttachment) -> None:
    with pytest.raises(Exception, match="read-only"):
        DuckDBEngine().query("INSERT INTO raw.events VALUES (9, 'z', 0)")


def test_preview_pages(attachment: EngineAttachment) -> None:
    page = DuckDBEngine().preview("events", limit=2, schema="raw")
    assert page.columns == ["id", "name", "score"]
    assert [row["id"] for row in page.rows] == [1, 2]
    assert page.has_more is True
    last = DuckDBEngine().preview("raw.events", limit=2, offset=2)
    assert [row["id"] for row in last.rows] == [3]
    assert last.has_more is False


def test_dbt_profile_output_attaches_the_store(attachment: EngineAttachment) -> None:
    output = DuckDBEngine().dbt_profile_output(schema="analytics")
    assert output["type"] == "duckdb"
    assert output["path"] == ":memory:"
    assert output["database"] == "lake"
    assert output["schema"] == "analytics"
    assert output["threads"] == 1
    assert output["settings"]["TimeZone"] == "UTC"
    # read_only=False is dropped rather than rendered.
    assert output["attach"] == [{"path": attachment.path, "alias": "lake"}]


class _Resolution:
    def __init__(self, provider: Any, name: str) -> None:
        self.provider = provider
        self.name = name


def test_table_store_that_cannot_attach_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    import phlo.capabilities as capabilities

    class IcebergLike:
        def engine_attachment(self, engine: str, *, read_only: bool = False) -> None:
            return None

    monkeypatch.setattr(
        capabilities, "resolve_capability", lambda *a, **k: _Resolution(IcebergLike(), "iceberg")
    )
    with pytest.raises(PhloConfigError, match="'iceberg' table store cannot be attached"):
        engine.table_store_attachment(read_only=True)


def test_missing_table_store_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    import phlo.application.discovery as discovery
    import phlo.capabilities as capabilities

    monkeypatch.setattr(capabilities, "resolve_capability", lambda *a, **k: None)
    monkeypatch.setattr(discovery, "discover_capabilities", lambda *a, **k: None)
    with pytest.raises(PhloConfigError, match="no table store"):
        engine.table_store_attachment(read_only=True)

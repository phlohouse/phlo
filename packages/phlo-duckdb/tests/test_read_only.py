"""DuckDB read-only query path used by notebooks and asset preview."""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import threading
from typing import TYPE_CHECKING

import duckdb
import pytest
from phlo.capabilities.interfaces import EngineAttachment
from phlo.capabilities.read_only_query import (
    ReadOnlyQueryBudget,
    ReadOnlyQueryInvalid,
    ReadOnlyQueryLimitExceeded,
    ReadOnlyQueryRejected,
    ReadOnlyQueryUnavailable,
)

from phlo_duckdb import engine
from phlo_duckdb.engine import load_extensions
from phlo_duckdb.read_only import DuckDBReadOnlyQuery
from phlo_duckdb.sessions import lock_down
from phlo_duckdb.settings import get_settings

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

QUERY = DuckDBReadOnlyQuery()


def _budget(**overrides: int) -> ReadOnlyQueryBudget:
    values = {"rows": 100, "seconds": 10, "response_bytes": 1_000_000}
    values.update(overrides)
    return ReadOnlyQueryBudget(**values)


def test_scope_is_the_default_environment_on_main(attachment: EngineAttachment) -> None:
    assert QUERY.scope("dev", "main") == "lake"
    with pytest.raises(ReadOnlyQueryUnavailable, match="one environment"):
        QUERY.scope("prod", "main")
    with pytest.raises(ReadOnlyQueryUnavailable, match="no refs"):
        QUERY.scope("dev", "feature")


def test_secrets_a_person_saved_for_duckdb_stay_out(
    attachment: EngineAttachment, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    folder = get_settings().extension_directory()
    with duckdb.connect(config={"extension_directory": folder}) as theirs:
        load_extensions(theirs, ("httpfs",))
        theirs.execute("CREATE PERSISTENT SECRET mine (TYPE s3, KEY_ID 'k', SECRET 's')")
    with duckdb.connect() as anyone:
        assert anyone.execute("SELECT count(*) FROM duckdb_secrets()").fetchall() == [(1,)]
    with contextlib.closing(engine.start_duckdb(attachment, folder)) as conn:
        assert conn.execute("SELECT count(*) FROM duckdb_secrets()").fetchall() == [(0,)]


def test_a_ducklake_catalogue_in_postgres_is_reached(tmp_path: Path) -> None:
    # DuckLake looks for a secret first, and with saved secrets turned off that search fails.
    lake = EngineAttachment(
        alias="lake",
        path="ducklake:postgres:postgresql://nobody@127.0.0.1:1/none",
        options={"data_path": str(tmp_path)},
        extensions=("ducklake", "postgres"),
    )
    with (
        contextlib.closing(engine.start_duckdb(lake)) as conn,
        pytest.raises(duckdb.Error, match="Unable to connect to Postgres"),
    ):
        conn.execute(f"ATTACH '{lake.path}' AS lake (DATA_PATH '{tmp_path}')")


@pytest.mark.parametrize(
    ("sql", "message"),
    [
        ("", "non-empty"),
        ("SELECT 1; SELECT 2", "one read-only"),
        ("DELETE FROM raw.events", "one read-only"),
        ("CREATE TABLE x AS SELECT 1", "one read-only"),
        ("SELECT * FROM read_csv('/etc/passwd')", "Table functions"),
        ("SELECT * FROM '/etc/passwd.csv'", "files"),
        ("SELECT * FROM other.raw.events", "outside this environment"),
    ],
)
def test_validate_refuses(sql: str, message: str) -> None:
    with pytest.raises(ReadOnlyQueryInvalid, match=message):
        QUERY.validate(sql, "lake")


def test_validate_allows_ctes_and_the_scope_catalog() -> None:
    sql = QUERY.validate(
        "WITH t AS (SELECT * FROM lake.raw.events) SELECT id FROM t JOIN raw.events USING (id)",
        "lake",
    )
    assert sql.startswith("WITH t AS")


def test_run_returns_bounded_rows(attachment: EngineAttachment) -> None:
    result = asyncio.run(
        QUERY.run(
            "SELECT id, name FROM raw.events ORDER BY id", scope="lake", limit=2, budget=_budget()
        )
    )
    assert result["columns"] == [
        {"name": "id", "type": "integer"},
        {"name": "name", "type": "varchar"},
    ]
    assert result["rows"] == [{"id": 1, "name": "a"}, {"id": 2, "name": "b"}]
    assert result["has_more"] is True


def test_a_time_zone_is_part_of_the_type(attachment: EngineAttachment) -> None:
    result = asyncio.run(
        QUERY.run(
            "SELECT now() AS at, localtimestamp AS here", scope="lake", limit=1, budget=_budget()
        )
    )
    assert [column["type"] for column in result["columns"]] == [
        "timestamp with time zone",
        "timestamp",
    ]


def test_run_has_no_file_access(attachment: EngineAttachment, tmp_path) -> None:
    secret = tmp_path / "secret.csv"
    secret.write_text("a\n1\n")
    # The validator refuses this; the connection refuses it again on its own.
    with pytest.raises(ReadOnlyQueryRejected):
        asyncio.run(
            QUERY.run(
                f"SELECT * FROM read_csv('{secret}')", scope="lake", limit=5, budget=_budget()
            )
        )


def test_a_bucket_is_checked_against_the_machines_certificates(tmp_path: Path) -> None:
    lake = EngineAttachment(alias="lake", path=":memory:", locations=(f"{tmp_path}/",))
    with duckdb.connect() as conn:
        lock_down(conn, lake)
        [(allowed,)] = conn.execute("SELECT current_setting('allowed_paths')").fetchall()
        assert "/etc/ssl/certs/ca-certificates.crt" in allowed
        with pytest.raises(duckdb.PermissionException):
            conn.execute("SELECT * FROM read_text('/etc/hostname')")


def test_run_enforces_the_response_budget(attachment: EngineAttachment) -> None:
    with pytest.raises(ReadOnlyQueryLimitExceeded):
        asyncio.run(
            QUERY.run(
                "SELECT * FROM raw.events", scope="lake", limit=3, budget=_budget(response_bytes=10)
            )
        )


def test_run_can_be_cancelled(attachment: EngineAttachment) -> None:
    slow = "SELECT count(*) FROM range(1000000000) a, range(1000) b"
    with pytest.raises(ReadOnlyQueryUnavailable, match="cancelled"):
        asyncio.run(
            QUERY.run(slow, scope="lake", limit=1, budget=_budget(), should_cancel=lambda: True)
        )
    # It was cancelled before it began, and left a thread that tried to stop it for ever.
    assert "duckdb-stop" not in {thread.name for thread in threading.enumerate()}


def _rows(sql: str, limit: int = 100) -> list[dict]:
    return asyncio.run(QUERY.run(sql, scope="lake", limit=limit, budget=_budget()))["rows"]


def test_catalog_relations_list_only_the_lake(attachment: EngineAttachment) -> None:
    import duckdb

    with duckdb.connect(attachment.path) as conn:
        conn.execute("CREATE VIEW raw.recent AS SELECT id FROM raw.events")
    relations = QUERY.catalog_relations("lake")
    schemas = _rows(f"SELECT schema_name FROM ({relations.schemas}) AS c ORDER BY 1")
    assert {row["schema_name"] for row in schemas} >= {"raw"}
    tables = _rows(
        f"SELECT table_name, table_type FROM ({relations.tables}) AS c "
        "WHERE table_schema = 'raw' ORDER BY table_name OFFSET 0 LIMIT 101"
    )
    assert tables == [
        {"table_name": "events", "table_type": "BASE TABLE"},
        {"table_name": "recent", "table_type": "VIEW"},
    ]
    columns = _rows(
        f"SELECT column_name, data_type, is_nullable FROM ({relations.columns}) AS c "
        "WHERE table_schema = 'raw' AND table_name = 'events' ORDER BY ordinal_position"
    )
    assert [row["column_name"] for row in columns] == ["id", "name", "score"]
    assert columns[0]["is_nullable"] == "YES"


def test_describe_table_reads_definition_comments_and_size(attachment: EngineAttachment) -> None:
    import duckdb

    with duckdb.connect(attachment.path) as conn:
        conn.execute("COMMENT ON TABLE raw.events IS 'Events'")
        conn.execute("COMMENT ON COLUMN raw.events.id IS 'Event id'")
        conn.execute("CREATE VIEW raw.recent AS SELECT id FROM raw.events")
    table = asyncio.run(QUERY.describe_table("lake", "raw", "events", "table", []))
    assert table.ddl is not None and table.ddl.startswith("CREATE TABLE")
    assert table.comment == "Events"
    assert table.column_comments == {"id": "Event id"}
    assert table.row_count == 3
    view = asyncio.run(QUERY.describe_table("lake", "raw", "recent", "view", []))
    assert view.ddl is not None and view.ddl.startswith("CREATE VIEW")
    assert view.row_count is None


def test_explain_returns_the_plan(attachment: EngineAttachment) -> None:
    plan = asyncio.run(QUERY.explain("SELECT id FROM raw.events", scope="lake", budget=_budget()))
    assert [column["name"] for column in plan["columns"]] == ["explain_key", "explain_value"]
    assert plan["rows"]


def test_explain_stays_read_only(attachment: EngineAttachment) -> None:
    # EXPLAIN ANALYZE would execute; the connection is still read-only and file-less.
    with pytest.raises(ReadOnlyQueryRejected):
        asyncio.run(
            QUERY.explain("SELECT * FROM read_csv('/etc/passwd')", scope="lake", budget=_budget())
        )


def _run(sql: str = "SELECT 1 AS one") -> list[dict]:
    return asyncio.run(QUERY.run(sql, scope="lake", limit=1, budget=_budget()))["rows"]


def test_a_store_prepares_itself_and_gives_a_turn_before_it_is_attached(
    attachment: EngineAttachment, monkeypatch: pytest.MonkeyPatch
) -> None:
    order: list[str] = []

    @contextlib.contextmanager
    def turn() -> Iterator[None]:
        order.append("turn")
        yield
        order.append("over")

    store = dataclasses.replace(attachment, prepare=lambda: order.append("prepare"), turn=turn)
    monkeypatch.setattr(engine, "table_store_attachment", lambda **_: store)
    assert _run() == [{"one": 1}]
    assert order == ["prepare", "turn", "over"]


def test_the_reason_a_lake_does_not_open_is_shown_without_its_password(
    attachment: EngineAttachment, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken() -> None:
        raise OSError("cannot reach postgresql://me:hunter2@db/lake")

    store = dataclasses.replace(attachment, prepare=broken)
    monkeypatch.setattr(engine, "table_store_attachment", lambda **_: store)
    with pytest.raises(ReadOnlyQueryUnavailable, match="cannot reach") as refused:
        _run()
    assert "hunter2" not in str(refused.value)

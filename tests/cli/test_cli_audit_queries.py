"""`phlo audit queries` reads the opt-in Trino query audit log."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest
from click.testing import CliRunner

from phlo.cli.commands.audit import audit_group

if TYPE_CHECKING:
    from pathlib import Path


def _record(when: datetime, user: str, sql: str, *, failed: bool = False, ms: int = 1200) -> dict:
    return {
        "timestamp": when.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "engine": "trino",
        "query_id": f"q-{user}-{when.timestamp()}",
        "user": user,
        "status": "error" if failed else "ok",
        "error_name": "TABLE_NOT_FOUND" if failed else None,
        "error_message": "Table 'x' does not exist" if failed else None,
        "sql": sql,
        "duration_ms": ms,
        "rows": 3,
        "bytes": 99,
    }


@pytest.fixture
def audit_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    directory = tmp_path / ".phlo" / "audit" / "trino"
    directory.mkdir(parents=True)
    now = datetime.now(UTC)
    records = [
        _record(now - timedelta(days=3), "alice", "SELECT old"),
        _record(now - timedelta(minutes=30), "alice", "SELECT 1"),
        _record(now - timedelta(minutes=20), "bob", "SELECT * FROM nope", failed=True, ms=40),
        _record(now - timedelta(minutes=10), "bob", "SELECT 2", ms=2500),
    ]
    for record in records:
        day = record["timestamp"][:10]
        with (directory / f"queries-{day}.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record) + "\n")
    return directory


def _run(*args: str):
    return CliRunner().invoke(audit_group, ["queries", *args])


def _items(*args: str) -> list[dict]:
    result = _run("--json", *args)
    assert result.exit_code == 0, result.output
    return json.loads(result.output)["data"]["items"]


def test_lists_recent_queries_oldest_first(audit_dir: Path) -> None:
    items = _items()
    assert [item["sql"] for item in items] == [
        "SELECT old",
        "SELECT 1",
        "SELECT * FROM nope",
        "SELECT 2",
    ]


def test_filters_by_user_since_status_and_limit(audit_dir: Path) -> None:
    assert [i["user"] for i in _items("--user", "bob")] == ["bob", "bob"]
    assert [i["sql"] for i in _items("--since", "1h")] == [
        "SELECT 1",
        "SELECT * FROM nope",
        "SELECT 2",
    ]
    assert [i["sql"] for i in _items("--status", "error")] == ["SELECT * FROM nope"]
    assert [i["sql"] for i in _items("--limit", "1")] == ["SELECT 2"]


def test_table_shows_user_sql_duration_and_failure(audit_dir: Path) -> None:
    result = _run("--since", "1h")
    assert result.exit_code == 0
    assert "alice" in result.output and "SELECT 1" in result.output
    assert "2.50s" in result.output and "40ms" in result.output
    assert "TABLE_NOT_FOUND: Table 'x' does not exist" in result.output


def test_empty_result_and_missing_log_are_explained(audit_dir: Path, tmp_path: Path) -> None:
    assert "No queries recorded" in _run("--user", "nobody").output
    for path in audit_dir.iterdir():
        path.unlink()
    audit_dir.rmdir()
    result = _run()
    assert result.exit_code != 0
    assert "trino: {audit_log: true}" in result.output


def test_malformed_lines_are_kept(audit_dir: Path) -> None:
    today = audit_dir / f"queries-{datetime.now(UTC).date().isoformat()}.jsonl"
    with today.open("a", encoding="utf-8") as handle:
        handle.write("garbage\n")
    assert any(item.get("malformed") == "garbage" for item in _items())


def test_rejects_non_positive_limit(audit_dir: Path) -> None:
    assert _run("--limit", "0").exit_code != 0

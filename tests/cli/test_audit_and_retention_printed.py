"""Everything `phlo audit` and `phlo retention` print, compared whole."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import click
import pytest

from phlo.cli.commands import audit, in_service, retention
from phlo.cli.commands.audit import audit_group
from phlo.cli.commands.retention import retention_group
from phlo.cli.output import json_envelope

Shown = Callable[..., str]
UTC_MIN = datetime.min.replace(tzinfo=UTC)


def table(name: str, **more: Any) -> dict[str, Any]:
    return {"table": name, "status": "deleted", "cutoff": "Monday", "column": "ts", **more}


def saying(report: dict[str, Any]) -> click.Command:
    return click.Command("say", callback=lambda: retention._print(report))


def test_a_retention_report(shown: Shown) -> None:
    report = {
        "dry_run": False,
        "enforcer": "iceberg",
        "rows": 5,
        "tables": [
            table("raw.a", rows=5),
            table("raw.b", detail="nothing to do"),
            table("raw.c", snapshot_status="expired", snapshots_expired=2, files_removed=0),
            table("raw.d", snapshot_status="skipped", detail="no snapshots"),
        ],
    }
    assert (
        shown(saying(report))
        == """\
[0]
Table  State    Rows  Older than    Snapshots            Unused files  Note
raw.a  deleted     5  Monday on ts  -                               -  -
raw.b  deleted     0  Monday on ts  -                               -  nothing to do
raw.c  deleted     0  Monday on ts  expired (2 expired)             0  -
raw.d  deleted     0  Monday on ts  skipped (0 expired)             -  no snapshots

✓ 5 rows deleted in 4 tables

  By   iceberg
"""
    )
    planned = {
        "dry_run": True,
        "rows": 1,
        "tables": [table("raw.a", rows=1, snapshot_status="planned", files_removed=3)],
    }
    assert (
        shown(saying(planned))
        == """\
[0]
Table  State    Rows  Older than    Snapshots            Unused files
raw.a  deleted     1  Monday on ts  planned (0 expired)             3

This would delete 1 row in 1 table.

  phlo retention run   delete them
"""
    )


@pytest.fixture
def container(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    state = SimpleNamespace(asked=[], stdout="deleted\n", stderr="", returncode=0, here=[])

    def run(command: list[str], **_options: Any) -> SimpleNamespace:
        state.asked.append(command)
        return state

    monkeypatch.setattr(in_service, "orchestrator_command", lambda child: ["docker", *child])
    monkeypatch.setattr(retention.subprocess, "run", run)
    monkeypatch.setattr(
        retention, "run_local", lambda dry_run, output_json: state.here.append(dry_run) or 3
    )
    return state


def test_retention_runs_where_the_project_does(shown: Shown, container: SimpleNamespace) -> None:
    assert shown(retention_group, "run") == "[0]\ndeleted\n"
    container.stdout = json_envelope(data={"rows": 1})
    assert "data.rows = 1\n" in shown(retention_group, "run", "--dry-run", "--json")
    container.stdout, container.returncode = "", 4
    assert shown(retention_group, "run") == "[4]\n"
    here = ["docker", "phlo", "retention", "run", "--local"]
    assert container.asked == [here, [*here, "--dry-run", "--json"], here]
    assert container.here == []


def test_retention_runs_here_when_asked_or_without_a_stack(
    shown: Shown, container: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert shown(retention_group, "run", "--local") == "[3]\n"
    monkeypatch.setattr(in_service, "orchestrator_command", lambda _child: None)
    assert shown(retention_group, "run", "--dry-run") == "[3]\n"
    assert (container.asked, container.here) == ([], [False, True])


def test_retention_without_docker(
    shown: Shown, container: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    def missing(*_args: Any, **_options: Any) -> None:
        raise FileNotFoundError

    monkeypatch.setattr(retention.subprocess, "run", missing)
    assert (
        shown(retention_group, "run")
        == """\
[1]
! ✗ The docker program is not installed
"""
    )


OPERATIONS = [
    {"operation": "backup.create", "timestamp": "2026-12-01T00:00:00Z"},
    {"operation": "secrets.get", "timestamp": "2026-12-02T00:00:00Z"},
    {"operation": "backup.create", "timestamp": "2026-12-03T00:00:00Z"},
    {"operation": "undated"},
]


@pytest.fixture
def operations(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    records = list(OPERATIONS)
    monkeypatch.setattr(audit, "read_operations", lambda _path: records)
    return records


def test_audit_tail(shown: Shown, operations: list[dict[str, Any]]) -> None:
    lines = [json.dumps(record, sort_keys=True) + "\n" for record in operations]
    assert shown(audit_group, "tail") == "[0]\n" + "".join(lines)
    assert shown(audit_group, "tail", "--limit", "1") == "[0]\n" + lines[3]
    since = ("--since", "2026-12-02T00:00:00Z")
    assert shown(audit_group, "tail", *since) == "[0]\n" + lines[1] + lines[2]
    assert shown(audit_group, "tail", *since, "--limit", "1") == "[0]\n" + lines[2]
    said = shown(audit_group, "tail", *since, "--json")
    assert f"data.items = {json.dumps(OPERATIONS[1:3])}\n" in said
    assert 'data.since = "2026-12-02T00:00:00Z"\n' in said
    assert "--limit: must be greater than 0" in shown(audit_group, "tail", "--limit", "0")
    operations.clear()
    assert shown(audit_group, "tail") == "[0]\n! No records found.\n"


def test_audit_query(shown: Shown, operations: list[dict[str, Any]]) -> None:
    lines = [json.dumps(record, sort_keys=True) + "\n" for record in operations]
    assert shown(audit_group, "query") == "[0]\n" + "".join(lines)
    backups = ("query", "--operation", "backup.create")
    assert shown(audit_group, *backups) == "[0]\n" + lines[0] + lines[2]
    said = shown(audit_group, *backups, "--since", "2026-12-02", "--json")
    assert f"data.items = {json.dumps(OPERATIONS[2:3])}\n" in said


@pytest.mark.parametrize(
    ("since", "ago"),
    [("15m", timedelta(minutes=15)), (" 2h ", timedelta(hours=2)), ("7d", timedelta(days=7))],
)
def test_a_time_ago(since: str, ago: timedelta) -> None:
    before = datetime.now(UTC)
    found = audit._parse_since(since)
    assert before - ago <= found <= datetime.now(UTC) - ago


@pytest.mark.parametrize(
    ("said", "moment"),
    [
        ("2026-12-02", datetime(2026, 12, 2, tzinfo=UTC)),
        ("2026-12-02T10:00:00Z", datetime(2026, 12, 2, 10, tzinfo=UTC)),
        ("2026-12-02T10:00:00+02:00", datetime(2026, 12, 2, 8, tzinfo=UTC)),
        ("soon", UTC_MIN),
        ("", UTC_MIN),
        (None, UTC_MIN),
    ],
)
def test_a_moment(said: str | None, moment: datetime) -> None:
    found = audit._record_timestamp({"timestamp": said})
    assert (found, found.utcoffset()) == (moment, timedelta(0))
    if moment != UTC_MIN:
        assert audit._parse_since(str(said)) == moment


@pytest.mark.parametrize("since", ["soon", "m", "xd", "1w", "-1h"])
def test_what_is_no_time(since: str) -> None:
    with pytest.raises(click.ClickException, match="ISO-8601 or a relative duration"):
        audit._parse_since(since)


def test_audit_queries(shown: Shown, tmp_path: Path) -> None:
    folder = tmp_path / ".phlo" / "audit" / "trino"
    assert (
        shown(audit_group, "queries")
        == """\
[1]
! Error: No query audit log here. Add `trino: {audit_log: true}` to phlo.yaml, regenerate the stack and restart the services to start recording queries.
!
! Run: phlo services init
"""
    )
    folder.mkdir(parents=True)
    assert shown(audit_group, "queries") == "[0]\nNo queries recorded for these filters.\n"
    old = [
        {"timestamp": "2026-12-01T09:00:00.123Z", "user": "ana", "sql": "SELECT\n  1"},
        {
            "timestamp": "2026-12-01T08:00:00Z",
            "status": "ok",
            "duration_ms": 999.9,
            "rows": 0,
            "sql": 1,
        },
    ]
    new = [
        {
            "timestamp": "2026-12-02T07:00:00Z",
            "user": "a" * 27,
            "status": "ok",
            "duration_ms": 1000,
            "rows": 12345,
            "written_rows": 0,
            "sql": "x" * 101,
        },
        {
            "timestamp": "2026-12-02T08:00:00Z",
            "user": "b" * 26,
            "status": "error",
            "duration_ms": 61234,
            "written_rows": 1,
            "rows": 9,
            "sql": "y" * 100,
            "error_name": "SYNTAX_ERROR",
            "error_message": "line 1\nline 2",
        },
        {
            "timestamp": "2026-12-02T09:00:00Z",
            "status": "error",
            "sql": "z",
            "error_message": "gone",
        },
    ]
    for day, records in (("2026-12-01", old), ("2026-12-02", new)):
        text = "".join(json.dumps(record) + "\n" for record in records)
        (folder / f"queries-{day}.jsonl").write_text(text)
    assert (
        shown(audit_group, "queries")
        == """\
[0]
When                  Who                         State  Took      Rows  Query
2026-12-01T08:00:00Z  -                           ok     999ms        0  1
2026-12-01T09:00:00Z  ana                         -      -            -  SELECT 1
2026-12-02T07:00:00Z  aaaaaaaaaaaaaaaaaaaaaaaaa…  ok     1.00s   12,345  xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx…
2026-12-02T08:00:00Z  bbbbbbbbbbbbbbbbbbbbbbbbbb  error  61.23s       1  yyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyy  SYNTAX_ERROR: line 1 line 2
2026-12-02T09:00:00Z  -                           error  -            -  z  FAILED: gone
"""
    )
    failed = shown(audit_group, "queries", "--status", "error", "--limit", "1", "--json")
    assert f"data.items = {json.dumps(new[2:], sort_keys=True)}\n" in failed
    ana = shown(audit_group, "queries", "--user", "ana", "--since", "2026-12-01T09:00:00Z")
    assert re.findall(r"^\d.*", ana, re.MULTILINE) == ["2026-12-01T09:00:00Z  ana  SELECT 1"]
    assert "--limit: must be greater than 0" in shown(audit_group, "queries", "--limit", "0")

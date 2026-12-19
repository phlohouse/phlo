"""Audit log commands.

Reads the local operations.jsonl audit log under .phlo/audit, filtered by
operation and by an ISO-8601 timestamp or relative duration such as 15m or
7d. Plain mode prints one JSON record per line; --json emits a single
envelope with all matching records.

``phlo audit queries`` reads the opt-in Trino query audit log (trino.audit_log
in phlo.yaml) from the JSON lines the trino-audit service keeps under
.phlo/audit/trino.

Wired into the phlo CLI command tree by src/phlo/cli/main.py.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import click

from phlo.cli.output import json_envelope, user_error


@click.group(name="audit")
def audit_group() -> None:
    """Inspect local Phlo audit records."""


def _audit_path() -> Path:
    return Path(".phlo") / "audit" / "operations.jsonl"


def _read_records(limit: int | None = None, since: str | None = None) -> list[dict[str, Any]]:
    path = _audit_path()
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    records = []
    # Malformed lines are kept as records instead of being dropped; an audit
    # trail must not lose entries it cannot parse.
    for line in lines:
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError:
            records.append({"malformed": line})
    if since:
        threshold = _parse_since(since)
        records = [record for record in records if _record_timestamp(record) >= threshold]
    if limit is not None:
        records = records[-limit:]
    return records


def _record_timestamp(record: dict[str, Any]) -> datetime:
    value = str(record.get("timestamp") or "")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        # Sorts before every real timestamp, so `--since` filters out
        # records lacking a valid one.
        return datetime.min.replace(tzinfo=UTC)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _parse_since(value: str) -> datetime:
    now = datetime.now(UTC)
    value = value.strip()
    if value.endswith("m") and value[:-1].isdigit():
        return now - timedelta(minutes=int(value[:-1]))
    if value.endswith("h") and value[:-1].isdigit():
        return now - timedelta(hours=int(value[:-1]))
    if value.endswith("d") and value[:-1].isdigit():
        return now - timedelta(days=int(value[:-1]))
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise click.ClickException(
            "--since must be ISO-8601 or a relative duration like 15m, 1h, or 7d"
        ) from exc
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


@audit_group.command("tail")
@click.option("--limit", default=20, show_default=True)
@click.option("--since", help="ISO-8601 timestamp or relative duration like 15m, 1h, or 7d.")
@click.option("--json", "output_json", is_flag=True, help="Emit machine-readable JSON.")
def tail_cmd(limit: int, since: str | None, output_json: bool) -> None:
    """Tail recent audit records."""
    if limit <= 0:
        raise click.BadParameter("must be greater than 0", param_hint="--limit")
    records = _read_records(limit=limit, since=since)
    if output_json:
        click.echo(json_envelope(data={"items": records, "since": since}))
        return
    for record in records:
        click.echo(json.dumps(record, sort_keys=True))


@audit_group.command("query")
@click.option("--operation")
@click.option("--since", help="ISO-8601 timestamp or relative duration like 15m, 1h, or 7d.")
@click.option("--json", "output_json", is_flag=True, help="Emit machine-readable JSON.")
def query_cmd(operation: str | None, since: str | None, output_json: bool) -> None:
    """Query audit records."""
    records = _read_records(since=since)
    if operation:
        records = [record for record in records if record.get("operation") == operation]
    if output_json:
        click.echo(json_envelope(data={"items": records}))
        return
    for record in records:
        click.echo(json.dumps(record, sort_keys=True))


def _query_audit_dir() -> Path:
    return Path(".phlo") / "audit" / "trino"


def _read_query_records(since: datetime | None) -> list[dict[str, Any]]:
    directory = _query_audit_dir()
    records: list[dict[str, Any]] = []
    for path in sorted(directory.glob("queries-*.jsonl")):
        # Daily files: a file whose day ended before the threshold cannot match.
        if since is not None and path.stem.removeprefix("queries-") < since.date().isoformat():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                # Never drop an entry that cannot be parsed.
                record = {"malformed": line}
            if since is None or _record_timestamp(record) >= since:
                records.append(record)
    return records


def _one_line(text: object, width: int) -> str:
    flat = " ".join(str(text or "").split())
    return flat if len(flat) <= width else flat[: width - 1] + "…"


def _format_duration(record: dict[str, Any]) -> str:
    value = record.get("duration_ms")
    if not isinstance(value, int | float):
        return "-"
    return f"{value / 1000:.2f}s" if value >= 1000 else f"{int(value)}ms"


def _format_rows(record: dict[str, Any]) -> str:
    """Rows written by a write query, otherwise rows read."""
    written, read = record.get("written_rows"), record.get("rows")
    value = written if isinstance(written, int) and written > 0 else read
    return f"{value:,}" if isinstance(value, int) else "-"


@audit_group.command("queries")
@click.option("--user", "user", help="Only queries run by this Trino user.")
@click.option("--since", help="ISO-8601 timestamp or relative duration like 15m, 1h, or 7d.")
@click.option("--limit", default=50, show_default=True, help="Most recent queries to show.")
@click.option(
    "--status",
    type=click.Choice(["ok", "error"]),
    help="Only successful (ok) or failed (error) queries.",
)
@click.option("--json", "output_json", is_flag=True, help="Emit machine-readable JSON.")
def queries_cmd(
    user: str | None, since: str | None, limit: int, status: str | None, output_json: bool
) -> None:
    """Show the Trino query audit log: who ran which SQL, when, how long, and the outcome.

    Needs `trino.audit_log` in phlo.yaml (then `phlo services init`).
    """
    if limit <= 0:
        raise click.BadParameter("must be greater than 0", param_hint="--limit")
    threshold = _parse_since(since) if since else None
    if not _query_audit_dir().is_dir():
        raise user_error(
            "No query audit log here. Add `trino: {audit_log: true}` to phlo.yaml, "
            "regenerate the stack and restart the services to start recording queries.",
            run="phlo services init",
            reason_code="audit_log_missing",
        )
    records = _read_query_records(threshold)
    if user:
        records = [record for record in records if record.get("user") == user]
    if status:
        records = [record for record in records if record.get("status") == status]
    records = sorted(records, key=_record_timestamp)[-limit:]
    if output_json:
        click.echo(json_envelope(data={"items": records, "since": since}))
        return
    if not records:
        click.echo("No queries recorded for these filters.")
        return
    for record in records:
        click.echo(
            f"{str(record.get('timestamp', '-'))[:19]}Z  "
            f"{_one_line(record.get('user') or '-', 26):<26}  "
            f"{record.get('status', '-'):<5}  {_format_duration(record):>8}  "
            f"{_format_rows(record):>8} rows  {_one_line(record.get('sql'), 100)}"
        )
        if record.get("status") == "error":
            click.echo(
                f"    {record.get('error_name') or 'FAILED'}: "
                f"{_one_line(record.get('error_message'), 140)}"
            )


__all__ = ["audit_group"]

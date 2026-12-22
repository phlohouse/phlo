"""Print what a launch does, for a person at a terminal or reading the worker's log."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import click


class LaunchPrinter:
    """Turns a launch's events into lines."""

    def __init__(self, write: Callable[[str], None] = click.echo, prefix: str = "") -> None:
        self._write = write
        self._prefix = prefix

    def __call__(self, record: dict[str, Any]) -> None:
        for line in self._lines(record):
            self._write(f"{self._prefix}{line}")

    def _lines(self, record: dict[str, Any]) -> list[str]:
        kind = record["event"]
        if kind == "run_started":
            from phlo.runs.journal import short_run_id

            where = f" for {record['partition']}" if record["partition"] else ""
            count = len(record["assets"])
            return [f"Run {short_run_id(record['run_id'])}{where}: {_count(count, 'asset')}"]
        if kind == "resumed":
            return ["Resuming: finished steps are kept"]
        if kind == "started":
            return [f"  {record['unit']}: started"]
        if kind == "waiting":
            return [
                f"  {record['unit']}: waiting for another run that is writing {record['asset']}"
            ]
        if kind == "attempt_failed" and record["attempt"] > 0:
            return [f"  {record['unit']}: attempt {record['attempt']} failed: {record['message']}"]
        if kind == "check" and not record["passed"]:
            effect = "failed" if record["blocked"] else "failed (not blocking)"
            why = f": {record['message']}" if record["message"] else ""
            return [f"  {record['asset']}: check {record['check']} {effect}{why}"]
        if kind == "finished":
            return [_finished(record)]
        if kind == "stopping":
            return ["Stopping..."]
        if kind == "stopped":
            return ["Cancelled" if record["cancelled"] else "Stopped; the launch can be resumed"]
        return []


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}" + ("" if number == 1 else "s")


def _finished(record: dict[str, Any]) -> str:
    if record["state"] == "success":
        results = record.get("results") or []
        rows = [
            write["metadata"].get("rows_inserted")
            for result in results
            for write in result["materializations"]
        ]
        checks = sum(len(result["checks"]) for result in results)
        notes = []
        if rows and all(isinstance(count, int) for count in rows):
            notes.append(_count(sum(rows), "row"))
        if checks:
            notes.append(_count(checks, "check"))
        if record.get("skipped"):
            notes.append(f"skipped: {', '.join(record['skipped'])}")
        return f"  {record['unit']}: done" + (f" ({', '.join(notes)})" if notes else "")
    # The failed attempt was printed with its message when it happened.
    if record["state"] == "skipped":
        return f"  {record['unit']}: skipped, {record['message']}"
    return f"  {record['unit']}: failed"

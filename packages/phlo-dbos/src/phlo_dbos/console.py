"""Print what a launch does, for a person at a terminal or reading the worker's log."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import click
from phlo.orchestrators.execution import failure_detail

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping


class LaunchPrinter:
    """Turns a launch's events into lines."""

    def __init__(self, write: Callable[[str], None] = click.echo, prefix: str = "") -> None:
        self._write = write
        self._prefix = prefix
        # A check that is its own function is printed when it ends, not again with its asset.
        self._printed: set[tuple[str, str]] = set()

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
            self._printed.add((record["asset"], record["check"]))
            return [_check(record, blocked=record["blocked"], message=record["message"])]
        if kind == "finished":
            return [*self._failed_checks(record), _finished(record)]
        if kind == "wap_waiting":
            return [f"Waiting for earlier runs of these assets: {', '.join(record['waiting_for'])}"]
        if kind == "wap_staged":
            return [f"Writing to a private copy, the branch {record['ref']}"]
        if kind == "wap_outcome":
            return outcome_lines(record["outcome"])
        if kind == "stopping":
            return ["Stopping..."]
        if kind == "stopped":
            return ["Cancelled" if record["cancelled"] else "Stopped; the launch can be resumed"]
        return []

    def _failed_checks(self, record: dict[str, Any]) -> list[str]:
        """The checks that ran with the step and failed. They block nothing, or it had failed."""
        lines = []
        for result in record.get("results") or []:
            for check in result["checks"]:
                key = (check["asset"], check["check"])
                if key in self._printed:
                    self._printed.remove(key)
                elif not check["passed"]:
                    why = failure_detail(check["metadata"])
                    lines.append(_check(check, blocked=False, message=why))
        return lines


def outcome_lines(outcome: dict[str, Any] | None) -> list[str]:
    """What became of a staged launch."""
    if outcome is None:
        return ["On a private copy, not live yet: phlo worker puts it live"]
    if outcome["published"]:
        return [f"Live on {outcome['target_ref']} at {outcome['commit_hash']}"]
    name = outcome["logical_run_id"]
    if outcome["reason_code"].startswith("approval"):
        return [
            f"On a private copy, waiting for approval ({outcome['reason_code']})",
            f"  Next: phlo wap approve {name}",
        ]
    message = f": {outcome['message']}" if outcome.get("message") else ""
    return [
        f"Not live: {outcome['reason_code']}{message}",
        f"  More: .phlo/wap-reports/{name}.json",
    ]


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}" + ("" if number == 1 else "s")


def _check(check: Mapping[str, Any], *, blocked: bool, message: str | None) -> str:
    effect = "failed" if blocked else "failed (not blocking)"
    why = f": {message}" if message else ""
    return f"  {check['asset']}: check {check['check']} {effect}{why}"


def _finished(record: dict[str, Any]) -> str:
    if record["state"] == "success":
        results = record.get("results") or []
        rows = [
            write["metadata"].get("rows_inserted")
            for result in results
            for write in result["materializations"]
        ]
        checks = [check for result in results for check in result["checks"]]
        notes = []
        if rows and all(isinstance(count, int) for count in rows):
            notes.append(_count(sum(rows), "row"))
        if checks:
            notes.append(_count(len(checks), "check"))
        # A blocking check that failed would have failed the asset.
        if failed := [check["check"] for check in checks if not check["passed"]]:
            notes.append(f"{len(failed)} failed, not blocking: {', '.join(failed)}")
        if record.get("skipped"):
            notes.append(f"skipped: {', '.join(record['skipped'])}")
        return f"  {record['unit']}: done" + (f" ({', '.join(notes)})" if notes else "")
    # The failed attempt was printed with its message when it happened.
    if record["state"] == "skipped":
        return f"  {record['unit']}: skipped, {record['message']}"
    return f"  {record['unit']}: failed"

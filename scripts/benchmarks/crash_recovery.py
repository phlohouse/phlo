#!/usr/bin/env python3
"""Kill Phlo's services mid-write and mid-publish on a live stack and check the data.

The crash test scaffolds a fresh ``phlo init`` project, writes a generated
daily ingestion asset into it, starts the project's own stack and then, one
scenario at a time, kills a service at a key point:

- the orchestrator, the catalog, the object store or the query engine while
  an ingestion writes straight to its table;
- the orchestrator or the object store while a Write-Audit-Publish (WAP)
  run writes its audit branch;
- the orchestrator, the catalog, the object store or the query engine while
  the promotion sensor publishes an audited branch;
- every service while a run is held for approval, then the orchestrator
  while the approved candidate is published.

After each crash it restarts the killed services and checks three things:
the table shows either everything it showed before or the complete new
partition, never part of it (no partial publish); a resumed run ends with
exactly the partition's rows, each key once (no lost or duplicated data);
and WAP runs reach ``promoted`` on their own once the stack is back, having
published exactly the audited candidate (clean resume).

A scenario's crash can land a little earlier or later than intended; the
checks hold wherever it lands, and the result records where it did. Results
are written as JSON and, under GitHub Actions, as a step summary table.
"""

from __future__ import annotations

import argparse
import contextlib
import importlib
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

BENCHMARKS_DIR = Path(__file__).resolve().parent
SCRIPTS_DIR = BENCHMARKS_DIR.parent
sys.path.insert(0, str(BENCHMARKS_DIR))

envelope = importlib.import_module("scale_envelope")

TABLE = "crash_events"
APPROVED_TABLE = "crash_approved"
GROUP = "crash"
DEFAULT_ROWS = 1_000_000
# Stage each load as several files, as DLT does when it rotates files, so a
# crash between per-file commits would show up as a partial partition.
FILE_MAX_ITEMS = 200_000
WRITE_MARKERS = ("Merging data to destination table", "Appending data to destination table")
ORCHESTRATOR = ("dagster", "dagster-code", "dagster-daemon")
CATALOG = ("nessie",)
OBJECT_STORE = ("minio",)
QUERY_ENGINE = ("trino",)
ALL_SERVICES = (*CATALOG, *OBJECT_STORE, *QUERY_ENGINE, *ORCHESTRATOR)
WAP_TIMEOUT = 900


class CrashRecoveryError(RuntimeError):
    """A scenario found partial, lost or duplicated data, or did not recover."""


@dataclass
class Outcome:
    """What one scenario did and found."""

    name: str
    stage: str
    killed: list[str]
    crash_point: str = ""
    after_crash: str = ""
    resumed: str = ""
    seconds: float = 0.0
    error: str | None = None

    @property
    def passed(self) -> bool:
        """Return whether the scenario's checks all held."""
        return self.error is None


@dataclass
class Report:
    """Every scenario's outcome, serialized as the result file."""

    rows: int
    outcomes: list[Outcome] = field(default_factory=list)
    error: str | None = None

    @property
    def passed(self) -> bool:
        """Return whether the stack started and every scenario passed."""
        return self.error is None and bool(self.outcomes) and all(o.passed for o in self.outcomes)

    def to_json(self) -> dict[str, Any]:
        """Return the machine-readable result."""
        return {
            "schema_version": 1,
            "status": "pass" if self.passed else "fail",
            "error": self.error,
            "rows_per_partition": self.rows,
            "observed_host": envelope.observed_host(),
            "scenarios": [{**asdict(o), "passed": o.passed} for o in self.outcomes],
        }

    def to_markdown(self) -> str:
        """Return a summary table for the CI step summary."""
        lines = [
            f"## Crash recovery: {'pass' if self.passed else 'FAIL'}",
            "",
            f"{self.rows:,} rows per partition, default lakehouse stack.",
            "",
            "| Scenario | Killed | Crash point | After restart | Resumed | Result |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
        for o in self.outcomes:
            result = "ok" if o.passed else f"FAIL: {o.error}"
            lines.append(
                f"| {o.name} | {', '.join(o.killed)} | {o.crash_point} | {o.after_crash} "
                f"| {o.resumed} | {result} |"
            )
        if self.error:
            lines.extend(["", f"Error: {self.error}"])
        return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Generated workload


def expected_range(partition: str, rows: int) -> tuple[int, int]:
    """Return the first and last ``event_id`` of a partition's generated rows."""
    day = date.fromisoformat(partition)
    base = (day - date(2000, 1, 1)).days * rows
    return base, base + rows - 1


def schema_module() -> str:
    """Return the Pandera contract for the generated events."""
    return '''"""Contract for the crash test's generated events."""

from __future__ import annotations

from datetime import datetime

import pandera.pandas as pa
from pandera.typing import Series


class CrashEventSchema(pa.DataFrameModel):
    """One generated event; ``event_id`` is unique within and across partitions."""

    event_id: Series[int] = pa.Field(ge=0)
    account_id: Series[int] = pa.Field(ge=0)
    amount: Series[float] = pa.Field(ge=0.0, le=1000.0)
    event_ts: Series[datetime]

    class Config:
        strict = False
        coerce = True
'''


def events_module(rows: int) -> str:
    """Return two generated daily ingestion assets: one plain, one held for approval.

    Rows are generated in Arrow batches from the partition date, so a replay
    of a partition produces identical keys and must merge, not append.
    """
    return f'''"""Daily ingestion assets generated by the crash test."""

from __future__ import annotations

from datetime import datetime, timezone

import dlt
import numpy as np
import phlo
import pyarrow as pa

from workflows.schemas.crash import CrashEventSchema

ROWS_PER_PARTITION = {rows}
BATCH_ROWS = 100_000


def _batches(partition_date: str):
    day = datetime.fromisoformat(partition_date).replace(tzinfo=timezone.utc)
    base = (day - datetime(2000, 1, 1, tzinfo=timezone.utc)).days * ROWS_PER_PARTITION
    start_ms = int(day.timestamp() * 1000)
    for offset in range(0, ROWS_PER_PARTITION, BATCH_ROWS):
        index = np.arange(offset, min(offset + BATCH_ROWS, ROWS_PER_PARTITION), dtype=np.int64)
        yield pa.table(
            {{
                "event_id": base + index,
                "account_id": index % 10_007,
                "amount": (index * 7_919 % 100_000) / 100.0,
                "event_ts": pa.array(
                    start_ms + index * 86_400_000 // ROWS_PER_PARTITION, pa.timestamp("ms", "UTC")
                ),
            }}
        )


@phlo.ingest.dlt(
    table_name="{TABLE}",
    unique_key="event_id",
    validation_schema=CrashEventSchema,
    group="{GROUP}",
    merge_strategy="merge",
    max_retries=0,
)
def {TABLE}(partition_date: str) -> object:
    """Generate one day of events."""
    return dlt.resource(_batches(partition_date), name="{TABLE}")


@phlo.ingest.dlt(
    table_name="{APPROVED_TABLE}",
    unique_key="event_id",
    validation_schema=CrashEventSchema,
    group="{GROUP}",
    merge_strategy="merge",
    max_retries=0,
    approve=True,
)
def {APPROVED_TABLE}(partition_date: str) -> object:
    """Generate one day of events that a person approves before they publish."""
    return dlt.resource(_batches(partition_date), name="{APPROVED_TABLE}")
'''


def write_workload(project_dir: Path, rows: int) -> None:
    """Write the schema, the ingestion assets and the query probe into a project."""
    workflows = project_dir / "workflows"
    write = envelope._write_text
    write(workflows / "schemas" / "crash.py", schema_module())
    package = workflows / "ingestion" / "crash"
    write(package / "__init__.py", '"""Crash test ingestion assets."""\n')
    write(package / f"{TABLE}.py", events_module(rows))
    write(project_dir / envelope.PROBE_PATH, envelope.PROBE)


def wap_config(location: str, repository: str) -> str:
    """Return the phlo.yaml block that turns on Write-Audit-Publish."""
    return (
        "\nwap:\n"
        "  enabled: true\n"
        "  job_name: __ASSET_JOB\n"
        f"  repository_location_name: {location}\n"
        f"  repository_name: {repository}\n"
    )


def classify(observed: tuple[int, int, int, int], before: int, partition: str, rows: int) -> str:
    """Name a partition's state after a crash, or raise when it is partial or duplicated.

    ``observed`` is ``(count, distinct keys, min key, max key)``. Only the
    state before the write or the complete partition is acceptable.
    """
    count, distinct, low, high = observed
    if count != distinct:
        raise CrashRecoveryError(f"{count - distinct} duplicated keys after the crash")
    if count == before:
        return "unchanged"
    if (count, low, high) == (rows, *expected_range(partition, rows)):
        return "complete"
    raise CrashRecoveryError(
        f"partial publish: {count} of {rows} rows visible (before the write: {before})"
    )


def require_complete(observed: tuple[int, int, int, int], partition: str, rows: int) -> None:
    """Raise unless the partition holds exactly its generated rows, each once."""
    count, distinct, low, high = observed
    first, last = expected_range(partition, rows)
    if (count, distinct, low, high) != (rows, rows, first, last):
        raise CrashRecoveryError(
            f"after resuming the partition holds {count} rows ({distinct} distinct, keys "
            f"{low}..{high}); expected {rows} rows with keys {first}..{last}"
        )


# ---------------------------------------------------------------------------
# Live stack


def _now() -> float:
    return time.monotonic()


class Stack:
    """A golden-path project under test: its containers, CLI, catalog and reports."""

    def __init__(self, run: Any) -> None:
        self.run = run
        self.project_dir = Path(run.project_dir)
        self.compose_project = self.project_dir.name

    # Containers -----------------------------------------------------------

    def container(self, service: str) -> str:
        """Return the container ID of one Compose service of this project."""
        result = subprocess.run(
            [
                "docker",
                "ps",
                "-a",
                "-q",
                "--filter",
                f"label=com.docker.compose.project={self.compose_project}",
                "--filter",
                f"label=com.docker.compose.service={service}",
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        ids = result.stdout.split()
        if len(ids) != 1:
            raise CrashRecoveryError(f"expected one {service} container, found {ids}")
        return ids[0]

    def kill(self, *services: str) -> None:
        """SIGKILL services, as a crash or power loss would."""
        for service in services:
            subprocess.run(["docker", "kill", self.container(service)], capture_output=True)

    def freeze_and_kill(self, service: str) -> None:
        """Freeze a service at once, then kill it, so it cannot finish its current step."""
        container = self.container(service)
        subprocess.run(["docker", "pause", container], capture_output=True)
        subprocess.run(["docker", "kill", container], capture_output=True)
        # A killed paused container can stay paused in some runtimes.
        subprocess.run(["docker", "unpause", container], capture_output=True)

    def restart(self, *services: str, timeout: int = 300) -> None:
        """Start killed services again and wait until each reports healthy."""
        for service in services:
            subprocess.run(["docker", "start", self.container(service)], capture_output=True)
        deadline = _now() + timeout
        for service in services:
            while True:
                state = subprocess.run(
                    [
                        "docker",
                        "inspect",
                        "-f",
                        "{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{end}}",
                        self.container(service),
                    ],
                    capture_output=True,
                    text=True,
                ).stdout.split()
                if state and state[0] == "running" and (len(state) == 1 or state[1] == "healthy"):
                    break
                if _now() > deadline:
                    raise CrashRecoveryError(f"{service} did not become healthy: {state}")
                time.sleep(2)

    # Phlo -----------------------------------------------------------------

    def phlo(self, args: Sequence[str], *, timeout: int = 900) -> subprocess.CompletedProcess[str]:
        """Run a phlo command in the project, raising with its output on failure."""
        result = self.run.phlo(list(args), timeout=timeout, check=False, stream_output=False)
        if result.returncode != 0:
            errors = "\n".join(envelope.recent_errors(self.project_dir))
            raise CrashRecoveryError(
                f"phlo {' '.join(args)} failed ({result.returncode}):\n"
                f"{(result.stdout or '')[-2000:]}\n{(result.stderr or '')[-2000:]}"
                + (f"\nRecent errors in the project logs:\n{errors}" if errors else "")
            )
        return result

    def observe(self, table: str, partition: str) -> tuple[int, int, int, int]:
        """Return ``(count, distinct keys, min key, max key)`` of a partition on main."""
        sql = (
            "select count(*), count(distinct event_id), coalesce(min(event_id), -1), "
            f"coalesce(max(event_id), -1) from raw.{table} "
            f"where cast(event_ts as date) = date '{partition}'"
        )
        deadline = _now() + 300
        while True:
            try:
                result = self.phlo(
                    [
                        "services",
                        "exec",
                        "dagster-code",
                        "--",
                        "python",
                        f"/app/{envelope.PROBE_PATH}",
                        "query",
                        sql,
                    ],
                    timeout=300,
                )
                rows = envelope.parse_probe((result.stdout or "") + "\n" + (result.stderr or ""))
                count, distinct, low, high = (int(v) for v in rows["rows"][0])
                return count, distinct, low, high
            except (CrashRecoveryError, envelope.ScaleBenchmarkError) as exc:
                if f"raw.{table}' does not exist" in str(exc) or (
                    "Schema 'raw' does not exist" in str(exc)
                ):
                    # Nothing ever published this table to main.
                    return 0, 0, -1, -1
                if _now() > deadline:
                    raise
                time.sleep(5)

    def ingest_argv(self, table: str, partition: str) -> list[str]:
        """Return the exact command ``phlo materialize`` runs, with file rotation on."""
        result = self.phlo(
            ["materialize", f"dlt_{table}", "--partition", partition, "--dry-run", "--json"],
            timeout=120,
        )
        argv = json.loads(result.stdout)["data"]["argv"]
        position = argv.index("exec") + 1
        return [
            *argv[:position],
            "-e",
            f"DATA_WRITER__FILE_MAX_ITEMS={FILE_MAX_ITEMS}",
            *argv[position:],
        ]

    def ingest(
        self,
        table: str,
        partition: str,
        *,
        crash: Callable[[], None] | None = None,
        marker: Sequence[str] = WRITE_MARKERS,
        delay: float = 1.0,
    ) -> tuple[int, str]:
        """Materialize one partition, calling ``crash`` ``delay`` seconds after ``marker``.

        Returns the command's exit code and where the crash was aimed.
        """
        process = subprocess.Popen(
            self.ingest_argv(table, partition),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        fired = threading.Event()
        last_line = [""]
        lines: list[str] = []

        def fire(action: Callable[[], None]) -> None:
            time.sleep(delay)
            action()

        assert process.stdout is not None
        for line in process.stdout:
            lines.append(line)
            hit = next((m for m in marker if m in line), None)
            if crash is not None and not fired.is_set() and hit:
                last_line[0] = f"{delay:g}s after '{hit}'"
                fired.set()
                threading.Thread(target=fire, args=(crash,), daemon=True).start()
        code = process.wait(timeout=1800)
        if crash is None and code != 0:
            raise CrashRecoveryError(f"ingest failed ({code}):\n{''.join(lines)[-3000:]}")
        if crash is not None and not fired.is_set():
            raise CrashRecoveryError(f"ingest never reached {marker}:\n{''.join(lines)[-3000:]}")
        return code, last_line[0]

    # WAP ------------------------------------------------------------------

    def runtime_user(self) -> str | None:
        """Return the Dagster container's runtime UID:GID, as the CLI runs commands."""
        result = subprocess.run(
            [
                "docker",
                "inspect",
                "-f",
                "{{range .Config.Env}}{{println .}}{{end}}",
                self.container("dagster"),
            ],
            capture_output=True,
            text=True,
        )
        values = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
        uid, gid = values.get("PHLO_RUNTIME_UID"), values.get("PHLO_RUNTIME_GID")
        return f"{uid}:{gid}" if uid and gid else None

    def launch_wap(self, table: str, partition: str) -> tuple[str, str]:
        """Launch a WAP run as ``phlo materialize`` does in the orchestration container.

        Returns its logical run ID and audit branch.
        """
        user = self.runtime_user()
        command = ["docker", "exec", "-w", "/app"]
        if user:
            command.extend(["--user", user])
        command.extend(
            [
                "-e",
                "PHLO_OPERATIONS_JOURNAL_DIR=/app/.phlo/operations-journal",
                "-e",
                f"DATA_WRITER__FILE_MAX_ITEMS={FILE_MAX_ITEMS}",
                self.container("dagster"),
                "phlo",
                "materialize",
                f"dlt_{table}",
                "--partition",
                partition,
                "--json",
            ]
        )
        result = subprocess.run(command, capture_output=True, text=True, timeout=300)
        try:
            data = json.loads(result.stdout[result.stdout.index("{") :])["data"]
            return str(data["logical_run_id"]), str(data["branch"])
        except (ValueError, KeyError) as exc:
            raise CrashRecoveryError(
                f"WAP launch failed ({result.returncode}): {result.stdout[-2000:]}\n{result.stderr[-2000:]}"
            ) from exc

    def report(self, logical_run_id: str) -> dict[str, Any]:
        """Return a WAP run's lifecycle report, or an empty dict before it exists."""
        path = self.project_dir / ".phlo" / "wap-reports" / f"{logical_run_id}.json"
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def wait_report(
        self,
        logical_run_id: str,
        done: Callable[[dict[str, Any]], bool],
        *,
        what: str,
        timeout: float = WAP_TIMEOUT,
        poll: float = 1.0,
    ) -> dict[str, Any]:
        """Poll a WAP report until ``done`` holds, failing on terminal failures."""
        deadline = _now() + timeout
        report: dict[str, Any] = {}
        while _now() < deadline:
            report = self.report(logical_run_id)
            if done(report):
                return report
            if report.get("status") in {"promotion_failed", "rejected", "launch_failed"}:
                raise CrashRecoveryError(
                    f"WAP run {logical_run_id} failed waiting for {what}: {_brief(report)}"
                )
            time.sleep(poll)
        raise CrashRecoveryError(f"WAP run {logical_run_id} never reached {what}: {_brief(report)}")

    def nessie(self, path: str) -> Any:
        """GET a Nessie REST path on the project's catalog."""
        port = self.run.reload_env().get("NESSIE_PORT", "19120")
        with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=10) as response:
            return json.loads(response.read())

    def ref_hash(self, ref: str) -> str | None:
        """Return a catalog ref's head, or None when it does not exist."""
        try:
            return str(self.nessie(f"/api/v2/trees/{ref}")["reference"]["hash"])
        except Exception:
            return None

    def published_source(self, ref: str) -> str | None:
        """Return the candidate a ref's head publishes.

        WAP publishes by moving the target to a merge commit whose second
        parent is the audited candidate, and which names it in its
        properties; a head that is not such a commit publishes itself.
        """
        head = self.ref_hash(ref)
        try:
            history = self.nessie(f"/api/v2/trees/{ref}/history?max-records=1")
            meta = history["logEntries"][0]["commitMeta"]
        except Exception:
            return head
        recorded = (meta.get("allProperties") or {}).get("phlo.published_source_hash")
        parents = meta.get("parentCommitHashes") or []
        if meta.get("hash") == head and recorded and parents[1:] == recorded:
            return str(recorded[0])
        return head

    def wait_ref_moves(self, ref: str, timeout: float = 600) -> None:
        """Wait until a ref's head first changes: the first commit of a write."""
        deadline = _now() + timeout
        start = None
        while _now() < deadline:
            current = self.ref_hash(ref)
            if start is None:
                start = current
            elif current and current != start:
                return
            time.sleep(0.05)
        raise CrashRecoveryError(f"{ref} never received a commit")


def _brief(report: dict[str, Any]) -> dict[str, Any]:
    keys = ("status", "merge_state", "failure_reason", "version")
    return {key: report.get(key) for key in keys}


def promoted(report: dict[str, Any]) -> bool:
    """Return whether a WAP report records a finished publication."""
    return report.get("status") == "promoted"


def publication_started(report: dict[str, Any]) -> bool:
    """Return whether the promotion sensor recorded its intent to publish."""
    return report.get("merge_state") in {"merge_started", "merged"}


def awaiting_approval(report: dict[str, Any]) -> bool:
    """Return whether a WAP run is held for a decision."""
    from phlo.wap_approval import awaiting_candidate

    return awaiting_candidate(report) is not None


# ---------------------------------------------------------------------------
# Scenarios


class Scenarios:
    """The crash scenarios, run one after another on one stack."""

    def __init__(self, stack: Stack, rows: int, first_partition: date) -> None:
        self.stack = stack
        self.rows = rows
        self._next = first_partition

    def partition(self) -> str:
        """Return a fresh partition so each scenario starts from a known state."""
        value = self._next.isoformat()
        self._next -= timedelta(days=1)
        return value

    # Ingest straight to main ------------------------------------------------

    def ingest_crash(self, outcome: Outcome, *, replay: bool = False) -> None:
        """Kill services while an ingestion writes to main, restart them and resume."""
        stack, rows = self.stack, self.rows
        partition = self.partition()
        if replay:
            stack.ingest(TABLE, partition)
        before = stack.observe(TABLE, partition)[0]
        marker = WRITE_MARKERS if outcome.killed != list(QUERY_ENGINE) else ("STEP_START",)
        code, point = stack.ingest(
            TABLE, partition, crash=lambda: stack.kill(*outcome.killed), marker=marker
        )
        outcome.crash_point = f"{point}; run exited {code}"
        stack.restart(*outcome.killed)
        outcome.after_crash = classify(stack.observe(TABLE, partition), before, partition, rows)
        stack.ingest(TABLE, partition)
        require_complete(stack.observe(TABLE, partition), partition, rows)
        outcome.resumed = "rerun: complete"

    # WAP ----------------------------------------------------------------------

    def wap_write_crash(self, outcome: Outcome) -> None:
        """Kill services while a WAP run writes its audit branch; main must not change."""
        stack, rows = self.stack, self.rows
        partition = self.partition()
        logical, branch = stack.launch_wap(TABLE, partition)
        stack.wait_ref_moves(branch)
        time.sleep(1)
        stack.kill(*outcome.killed)
        outcome.crash_point = "audit branch written, run in progress"
        stack.restart(*outcome.killed)
        outcome.after_crash = classify(stack.observe(TABLE, partition), 0, partition, rows)
        if outcome.after_crash == "complete" and not publication_started(stack.report(logical)):
            raise CrashRecoveryError("an interrupted WAP run reached main without being promoted")
        # The interrupted run either recovers and publishes by itself, or is
        # marked failed (its worker died) without publishing anything.
        settled = stack.wait_report(
            logical, lambda r: r.get("status") in {"promoted", "failed"}, what="a final state"
        )
        if settled["status"] == "promoted":
            require_complete(stack.observe(TABLE, partition), partition, rows)
            outcome.resumed = "original run: promoted"
            return
        if classify(stack.observe(TABLE, partition), 0, partition, rows) != "unchanged":
            raise CrashRecoveryError("a failed WAP run published to main")
        retry, _ = stack.launch_wap(TABLE, partition)
        stack.wait_report(retry, promoted, what="promotion of the relaunched run")
        require_complete(stack.observe(TABLE, partition), partition, rows)
        outcome.resumed = "original run failed; relaunch: promoted"

    def wap_publish_crash(
        self,
        outcome: Outcome,
        *,
        table: str = TABLE,
        logical: str | None = None,
        partition: str | None = None,
    ) -> None:
        """Kill services as the promotion sensor publishes; it must finish once on its own."""
        stack, rows = self.stack, self.rows
        if logical is None:
            partition = self.partition()
            logical, _ = stack.launch_wap(table, partition)
        assert partition is not None
        report = stack.wait_report(logical, publication_started, what="publication", poll=0.002)
        if outcome.killed == ["dagster-code"]:
            stack.freeze_and_kill("dagster-code")
        else:
            stack.kill(*outcome.killed)
        outcome.crash_point = f"publication {report.get('merge_state')}"
        source_hash = report.get("source_hash")
        stack.restart(*outcome.killed)
        outcome.after_crash = classify(stack.observe(table, partition), 0, partition, rows)
        final = stack.wait_report(logical, promoted, what="promotion after the crash")
        require_complete(stack.observe(table, partition), partition, rows)
        if source_hash and final.get("source_hash") != source_hash:
            raise CrashRecoveryError(
                f"published {final.get('source_hash')}, not the audited candidate {source_hash}"
            )
        target = final.get("target_branch") or "main"
        if source_hash and stack.published_source(target) != source_hash:
            # Later scenarios have not run yet, so main must publish exactly the candidate.
            raise CrashRecoveryError(
                f"{target} is {stack.ref_hash(target)}, not the published candidate {source_hash}"
            )
        outcome.resumed = "sensor: promoted once"

    def approval_crash(self, outcome: Outcome) -> None:
        """Kill everything while a run waits for approval, approve it, then crash its publish."""
        stack, rows = self.stack, self.rows
        partition = self.partition()
        logical, _ = stack.launch_wap(APPROVED_TABLE, partition)
        held = stack.wait_report(logical, awaiting_approval, what="the approval hold")
        candidate = held["approval"]["candidate"]
        stack.kill(*ALL_SERVICES)
        stack.restart(*ALL_SERVICES)
        if classify(stack.observe(APPROVED_TABLE, partition), 0, partition, rows) != "unchanged":
            raise CrashRecoveryError("a run held for approval published to main")
        pending = json.loads(stack.phlo(["wap", "list", "--json"]).stdout)["data"]["items"]
        mine = [item for item in pending if item["run_id"] == logical]
        if not mine or mine[0]["candidate"] != candidate:
            raise CrashRecoveryError(f"approval hold not intact after a full restart: {pending!r}")
        stack.phlo(
            [
                "wap",
                "approve",
                logical,
                "--candidate",
                candidate,
                "--reason",
                "Crash recovery test: candidate checked after a full restart",
            ]
        )
        publish = Outcome(outcome.name, outcome.stage, ["dagster-code"])
        self.wap_publish_crash(publish, table=APPROVED_TABLE, logical=logical, partition=partition)
        final = stack.report(logical)
        if not (final.get("approval") or {}).get("decided_by"):
            raise CrashRecoveryError("the published run carries no approval evidence")
        outcome.crash_point = f"held for approval; then {publish.crash_point}"
        outcome.after_crash = f"held, candidate intact; {publish.after_crash}"
        outcome.resumed = publish.resumed
        outcome.killed = [*ALL_SERVICES, "then dagster-code"]


def enable_wap(stack: Stack) -> None:
    """Turn on Write-Audit-Publish in phlo.yaml and start the sensors' daemon."""
    config = stack.project_dir / "phlo.yaml"
    if "\nwap:\n" not in config.read_text(encoding="utf-8"):
        with config.open("a", encoding="utf-8") as handle:
            handle.write(wap_config("phlo_dagster.framework.definitions", "__repository__"))
    stack.phlo(["services", "start", "--service", "dagster-daemon"], timeout=600)
    stack.restart("dagster-daemon")


SCENARIOS: list[tuple[str, str, tuple[str, ...], str]] = [
    # name, stage, killed services, scenario method
    ("ingest: orchestrator", "ingest", ("dagster",), "ingest_crash"),
    ("ingest replay: orchestrator", "ingest", ("dagster",), "ingest_replay"),
    ("ingest: catalog", "ingest", CATALOG, "ingest_crash"),
    ("ingest: object store", "ingest", OBJECT_STORE, "ingest_crash"),
    ("ingest: query engine", "ingest", QUERY_ENGINE, "ingest_crash"),
    ("WAP write: orchestrator", "wap-write", ("dagster-code",), "wap_write_crash"),
    ("WAP write: object store", "wap-write", OBJECT_STORE, "wap_write_crash"),
    ("WAP publish: orchestrator", "wap-publish", ("dagster-code",), "wap_publish_crash"),
    ("WAP publish: catalog", "wap-publish", CATALOG, "wap_publish_crash"),
    ("WAP publish: object store", "wap-publish", OBJECT_STORE, "wap_publish_crash"),
    ("WAP publish: query engine", "wap-publish", QUERY_ENGINE, "wap_publish_crash"),
    ("approval: everything, then orchestrator", "approval", ALL_SERVICES, "approval_crash"),
]


def run_scenarios(
    stack: Stack,
    report: Report,
    scenarios: Sequence[tuple[str, str, tuple[str, ...], str]],
    first_partition: date,
) -> None:
    """Run each scenario, recording its outcome; a failure does not stop the rest."""
    runner = Scenarios(stack, report.rows, first_partition)
    wap_enabled = False
    for name, stage, killed, method in scenarios:
        outcome = Outcome(name, stage, list(killed))
        report.outcomes.append(outcome)
        started = _now()
        try:
            if stage != "ingest" and not wap_enabled:
                enable_wap(stack)
                wap_enabled = True
            if method == "ingest_replay":
                runner.ingest_crash(outcome, replay=True)
            else:
                getattr(runner, method)(outcome)
        except Exception as exc:
            outcome.error = f"{type(exc).__name__}: {exc}"[:2000]
            # Leave the stack running for the next scenario.
            for service in ALL_SERVICES:
                with contextlib.suppress(Exception):
                    stack.restart(service)
        outcome.seconds = round(_now() - started, 1)
        print(f"[crash-recovery] {name}: {'ok' if outcome.passed else outcome.error}", flush=True)


def with_object_store(
    scenarios: Sequence[tuple[str, str, tuple[str, ...], str]], services: tuple[str, ...]
) -> list[tuple[str, str, tuple[str, ...], str]]:
    """Return the scenarios with the object store's services in place of MinIO's."""
    swapped: list[tuple[str, str, tuple[str, ...], str]] = []
    for name, stage, killed, method in scenarios:
        if OBJECT_STORE[0] in killed:
            killed = tuple(s for s in killed if s not in OBJECT_STORE) + services
        swapped.append((name, stage, killed, method))
    return swapped


def _use_object_store(services: tuple[str, ...]) -> None:
    """Restart the object store's services, not MinIO's, after every crash."""
    # reason: every scenario reads the stack's service set from this module global.
    global ALL_SERVICES  # noqa: PLW0603
    ALL_SERVICES = (*CATALOG, *services, *QUERY_ENGINE, *ORCHESTRATOR)


def _swap_object_store(run: Any, golden: Any, object_store: str) -> None:
    """Move a fresh project from MinIO to ``object_store``, as a user would in phlo.yaml."""
    store = golden.OBJECT_STORES[object_store]
    run.object_store = object_store
    subprocess.run(
        [
            "uv",
            "pip",
            "install",
            "--python",
            str(run.project_python),
            "-e",
            str(run.phlo_source / "packages" / store.package),
        ],
        check=True,
        cwd=run.project_dir,
    )
    config = run.project_dir / "phlo.yaml"
    with config.open("a", encoding="utf-8") as handle:
        handle.write(f"\nservices:\n  enabled: [{store.services[0]}]\n  disabled: [minio]\n")
    run.phlo(
        ["services", "init", "--dev", "--phlo-source", str(run.phlo_source), "--force"],
        timeout=180,
    )
    run.reload_env()


def start_stack(
    project_dir: Path, rows: int, *, skip_preflight: bool, object_store: str = "minio"
) -> Any:
    """Scaffold a fresh project, write the workload into it and start its core stack."""
    sys.path.insert(0, str(SCRIPTS_DIR))
    import run_golden_path as golden

    argv = ["--mode", "dev", "--project-dir", str(project_dir), "--auto-cleanup"]
    if skip_preflight:
        argv.append("--skip-preflight")
    run = golden._new_run(golden.parse_args(argv))
    os.environ["PHLO_PROJECT_PATH"] = str(run.project_dir)
    if not golden._prepare_host(run):
        raise CrashRecoveryError("host preflight failed")
    golden._init_project(run)
    if object_store != "minio":
        _swap_object_store(run, golden, object_store)
    golden._resolve_ports(run)
    write_workload(run.project_dir, rows)
    golden._start_core_services(run)
    return run


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse command-line options."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--project-dir",
        type=Path,
        default=Path.home() / "tmp" / "phlo-crash-recovery",
        help="Disposable project directory (replaced if it exists).",
    )
    parser.add_argument("--rows", type=int, default=DEFAULT_ROWS, help="Rows per partition.")
    parser.add_argument("--output", type=Path, help="Write the JSON result here.")
    parser.add_argument(
        "--only", action="append", default=[], help="Run only scenarios whose name contains this."
    )
    parser.add_argument(
        "--object-store",
        choices=("minio", "seaweedfs"),
        default="minio",
        help="Object store the stack runs on (default: minio, the default stack's).",
    )
    parser.add_argument("--keep-running", action="store_true")
    parser.add_argument("--skip-preflight", action="store_true")
    args = parser.parse_args(argv)
    if args.rows < FILE_MAX_ITEMS * 2:
        parser.error(
            f"--rows must be at least {FILE_MAX_ITEMS * 2} so each load spans several files"
        )
    return args


def selected(only: Sequence[str]) -> list[tuple[str, str, tuple[str, ...], str]]:
    """Return the scenarios to run, in order."""
    if not only:
        return list(SCENARIOS)
    return [s for s in SCENARIOS if any(term.lower() in s[0].lower() for term in only)]


def main(argv: Sequence[str] | None = None) -> int:
    """Run the crash scenarios and return 0 only when every one recovered correctly."""
    args = parse_args(argv)
    report = Report(rows=args.rows)
    scenarios = selected(args.only)
    run = None
    try:
        if not scenarios:
            raise CrashRecoveryError(f"no scenario matches {args.only}")
        run = start_stack(
            args.project_dir.expanduser(),
            args.rows,
            skip_preflight=args.skip_preflight,
            object_store=args.object_store,
        )
        if args.object_store != "minio":
            import run_golden_path as golden

            services = golden.OBJECT_STORES[args.object_store].services
            scenarios = with_object_store(scenarios, services)
            _use_object_store(services)
        first = datetime.now(UTC).date() - timedelta(days=1)
        run_scenarios(Stack(run), report, scenarios, first)
    except Exception as exc:
        report.error = f"{type(exc).__name__}: {exc}"
    finally:
        if run is not None and not args.keep_running:
            envelope.stop_stack(run)

    result = report.to_json()
    text = json.dumps(result, indent=2)
    print(text)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text + "\n", encoding="utf-8")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with Path(summary).open("a", encoding="utf-8") as handle:
            handle.write(report.to_markdown())
    return 0 if report.passed else 1


if __name__ == "__main__":
    sys.exit(main())

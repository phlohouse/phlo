#!/usr/bin/env python3
"""Run every Write-Audit-Publish path a real lakehouse uses, live, and check the data.

The WAP matrix scaffolds a fresh ``phlo init`` lakehouse (csv-batch template,
Dagster or Airflow), adds a fixture that touches every kind of asset WAP
publishes and starts the project's own stack with ``wap.enabled: true``.
Then it runs one scenario at a time:

- a manual ``phlo materialize --wait`` of one partitioned table;
- a mixed selection (partitioned dlt table, unpartitioned dlt table, dbt
  seed, dbt table and incremental models, an export) as one run, checking
  that dbt and the export read the run's branch and that the export only
  becomes current once the run is published;
- the incremental dbt model again, now that it exists on main;
- a blocking quality check that fails (nothing may be published);
- a source that fails its first attempt and succeeds on retry;
- an asset held for approval, then approved;
- two overlapping runs of the same table and partition;
- a cron schedule and a watched folder, which launch WAP runs themselves;
- a backfill over several partitions.

Each scenario checks the WAP report (published or, where it must not be,
not published), the published data and that run evidence is complete. At
the end no report may be left unsettled. Results are written as JSON and,
under GitHub Actions, as a step summary table. A failing scenario does not
stop the others.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
SETTLED = {"promoted", "failed", "promotion_blocked", "rejected", "discarded"}
WAP_TIMEOUT = 900
# Promotion reconciles run evidence after publishing, retrying a few times.
EVIDENCE_TIMEOUT = 180


class MatrixError(RuntimeError):
    """A scenario found wrong data, a wrong outcome, or did not settle."""


@dataclass
class Outcome:
    """What one scenario did and found."""

    name: str
    seconds: float = 0.0
    reports: list[str] = field(default_factory=list)
    error: str = ""

    @property
    def passed(self) -> bool:
        return not self.error


@dataclass
class Report:
    """Every scenario's outcome, for one orchestrator."""

    orchestrator: str
    outcomes: list[Outcome] = field(default_factory=list)
    error: str = ""

    @property
    def passed(self) -> bool:
        return not self.error and all(outcome.passed for outcome in self.outcomes)

    def to_json(self) -> dict[str, Any]:
        return {
            "orchestrator": self.orchestrator,
            "passed": self.passed,
            "error": self.error,
            "outcomes": [{**asdict(o), "passed": o.passed} for o in self.outcomes],
        }

    def to_markdown(self) -> str:
        lines = [
            f"## WAP matrix ({self.orchestrator}): {'passed' if self.passed else 'FAILED'}",
            "",
        ]
        if self.error:
            lines += [f"Setup failed: `{self.error[:500]}`", ""]
        lines += ["| Scenario | Result | Seconds |", "| --- | --- | --- |"]
        for outcome in self.outcomes:
            result = "ok" if outcome.passed else outcome.error.replace("|", "/")[:300]
            lines.append(f"| {outcome.name} | {result} | {outcome.seconds} |")
        return "\n".join(lines) + "\n"


# The fixture ----------------------------------------------------------------

FIXTURE: dict[str, str] = {
    "workflows/ingestion/csv/regions.py": '''"""Unpartitioned reference table, rebuilt whole by every run that selects it."""

from __future__ import annotations

import dlt
import pandera.pandas as pa
import phlo


class RegionsSchema(pa.DataFrameModel):
    region_id: int
    name: str


@phlo.ingest.dlt(
    table_name="regions",
    unique_key="region_id",
    validation_schema=RegionsSchema,
    group="csv",
    partitioned=False,
)
def csv_regions() -> object:
    rows = [{"region_id": 1, "name": "north"}, {"region_id": 2, "name": "south"}]
    return dlt.resource(rows, name="regions")
''',
    "workflows/ingestion/csv/gated.py": '''"""A table a person approves before WAP publishes it."""

from __future__ import annotations

import dlt
import pandera.pandas as pa
import phlo


class GatedSchema(pa.DataFrameModel):
    order_id: str
    amount: int


@phlo.ingest.dlt(
    table_name="gated_orders",
    unique_key="order_id",
    validation_schema=GatedSchema,
    group="gated",
    approve=True,
)
def gated_orders(partition_date: str) -> object:
    rows = [{"order_id": f"{partition_date}-{n}", "amount": n * 10} for n in range(3)]
    return dlt.resource(rows, name="gated_orders")
''',
    "workflows/ingestion/csv/bad.py": '''"""A table whose blocking quality check always fails, so WAP must not publish it."""

from __future__ import annotations

import dlt
import pandas as pd
import pandera.pandas as pa
import phlo


class BadSchema(pa.DataFrameModel):
    row_id: str
    value: int


def no_negative_values(frame: pd.DataFrame) -> str | None:
    if (frame["value"] < 0).any():
        return "value must not be negative"
    return None


@phlo.ingest.dlt(
    table_name="bad_rows",
    unique_key="row_id",
    validation_schema=BadSchema,
    group="bad",
    quality_checks=[no_negative_values],
    max_retries=0,
)
def bad_rows(partition_date: str) -> object:
    rows = [{"row_id": f"{partition_date}-1", "value": -1}]
    return dlt.resource(rows, name="bad_rows")
''',
    "workflows/ingestion/csv/flaky.py": '''"""A source that fails its first attempt per partition, then succeeds on retry."""

from __future__ import annotations

from pathlib import Path

import dlt
import pandera.pandas as pa
import phlo


class FlakySchema(pa.DataFrameModel):
    row_id: str
    attempt: int


@phlo.ingest.dlt(
    table_name="flaky_rows",
    unique_key="row_id",
    validation_schema=FlakySchema,
    group="flaky",
    max_retries=2,
    retry_delay_seconds=5,
)
def flaky_rows(partition_date: str) -> object:
    marker = Path("data") / f".flaky-{partition_date}"
    attempts = int(marker.read_text()) if marker.exists() else 0
    marker.write_text(str(attempts + 1))
    if attempts == 0:
        raise ConnectionError("source timed out (first attempt fails on purpose)")
    rows = [{"row_id": f"{partition_date}-1", "attempt": attempts + 1}]
    return dlt.resource(rows, name="flaky_rows")
''',
    "workflows/ingestion/csv/ticks.py": '''"""A partitioned table refreshed by cron every two minutes."""

from __future__ import annotations

from datetime import datetime, timezone

import dlt
import pandera.pandas as pa
import phlo


class TickSchema(pa.DataFrameModel):
    tick_id: str
    seen_at: str


@phlo.ingest.dlt(
    table_name="ticks",
    unique_key="tick_id",
    validation_schema=TickSchema,
    group="ticks",
    cron="*/2 * * * *",
)
def ticks(partition_date: str) -> object:
    now = datetime.now(timezone.utc).isoformat()
    return dlt.resource([{"tick_id": now, "seen_at": now}], name="ticks")
''',
    "workflows/ingestion/inbox.py": '''"""Files dropped into inbox/ are catalogued by a watch sensor."""

from __future__ import annotations

import phlo


@phlo.ingest.files(name="inbox", location="inbox", watch=15, group="inbox")
def inbox() -> None:
    return None
''',
    "workflows/exports/__init__.py": "",
    "workflows/exports/events_export.py": '''"""An export downstream of a partitioned and an unpartitioned table.

It records the row counts it read at the run's ref, so the matrix can check it
read the audit branch (new rows) and not the published target.
"""

from __future__ import annotations

import json

import phlo
from phlo.exports import ExportContext
from phlo.helpers.io import query_scalar


@phlo.export(
    name="events_export",
    destination=".phlo/exports",
    outputs={"summary": "summary.json"},
    depends_on=["dlt_events", "dlt_regions"],
)
def events_export(context: ExportContext) -> None:
    runtime = context.runtime
    events = query_scalar("select count(*) from raw.events", runtime=runtime)
    regions = query_scalar("select count(*) from raw.regions", runtime=runtime)
    (context.staging_dir / "summary.json").write_text(
        json.dumps({"events": int(events), "regions": int(regions)}), encoding="utf-8"
    )
''',
    "workflows/transforms/dbt/dbt_project.yml": """name: wapmatrix
version: 1.0.0
config-version: 2

profile: phlo

model-paths: ["models"]
seed-paths: ["seeds"]

flags:
  require_certificate_validation: true

models:
  wapmatrix:
    +materialized: table
""",
    # Sources name the lakehouse catalogue, as most dbt projects do; WAP runs
    # must still read them from the run's branch.
    "workflows/transforms/dbt/models/sources.yml": """version: 2

sources:
  - name: raw
    database: iceberg
    schema: raw
    tables:
      - name: events
        meta:
          phlo_asset_key: dlt_events
      - name: regions
        meta:
          phlo_asset_key: dlt_regions
""",
    "workflows/transforms/dbt/models/staging/stg_events.sql": """{{ config(materialized='table') }}

select event_id, name, cast(value as integer) as value
from {{ source('raw', 'events') }}
""",
    "workflows/transforms/dbt/models/staging/region_names.sql": """{{ config(materialized='table') }}

select r.region_id, r.name, c.code
from {{ source('raw', 'regions') }} r
left join {{ ref('region_codes') }} c on c.region_id = r.region_id
""",
    "workflows/transforms/dbt/models/staging/events_incremental.sql": """{{ config(
    materialized='incremental', unique_key='event_id', incremental_strategy='merge'
) }}

select event_id, name, value
from {{ ref('stg_events') }}
{% if is_incremental() %}
where event_id not in (select event_id from {{ this }})
{% endif %}
""",
    "workflows/transforms/dbt/seeds/region_codes.csv": "region_id,code\n1,N\n2,S\n",
    "inbox/.keep": "",
}

EXTRA_DEPENDENCIES = ("phlo-dbt", "phlo-files")


def write_fixture(project_dir: Path) -> None:
    """Add the fixture's assets, its dbt project and its dependencies to the project."""
    for relative, text in FIXTURE.items():
        path = project_dir / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    (project_dir / "data").mkdir(exist_ok=True)
    pyproject = project_dir / "pyproject.toml"
    text = pyproject.read_text(encoding="utf-8")
    marker = "dependencies = ["
    added = "".join(f'\n    "{name}",' for name in EXTRA_DEPENDENCIES if f'"{name}"' not in text)
    pyproject.write_text(text.replace(marker, marker + added, 1), encoding="utf-8")
    with (project_dir / "phlo.yaml").open("a", encoding="utf-8") as handle:
        handle.write("\nwap:\n  enabled: true\n")


# The lakehouse ----------------------------------------------------------------


class Lakehouse:
    """A fresh project under test: its CLI, its reports and its published tables."""

    def __init__(self, project_dir: Path, orchestrator: str) -> None:
        self.project_dir = project_dir
        self.orchestrator = orchestrator
        self.phlo_bin = os.environ.get("PHLO_BIN") or shutil.which("phlo") or "phlo"

    @property
    def reports_dir(self) -> Path:
        return self.project_dir / ".phlo" / "wap-reports"

    def phlo(
        self, args: Sequence[str], *, timeout: int = 900, check: bool = True
    ) -> subprocess.CompletedProcess[str]:
        """Run a phlo command in the project; raise with its output when it fails."""
        result = subprocess.run(
            [self.phlo_bin, *args],
            cwd=self.project_dir,
            capture_output=True,
            text=True,
            timeout=timeout,
            env={**os.environ, "PHLO_PROJECT_PATH": str(self.project_dir)},
        )
        if check and result.returncode != 0:
            raise MatrixError(
                f"phlo {' '.join(args)} failed ({result.returncode}):\n"
                f"{result.stdout[-2000:]}\n{result.stderr[-2000:]}"
            )
        return result

    def query(self, sql: str) -> list[list[str]]:
        """Rows of a query on the published target (main), as text."""
        result = self.phlo(
            ["trino", "--execute", sql, "--output-format", "TSV"], timeout=300, check=False
        )
        if result.returncode != 0:
            raise MatrixError(f"query failed: {sql}\n{result.stdout[-800:]}{result.stderr[-800:]}")
        return [line.split("\t") for line in result.stdout.splitlines() if line.strip()]

    def scalar(self, sql: str) -> int:
        rows = self.query(sql)
        if not rows:
            raise MatrixError(f"no rows from {sql}")
        return int(rows[-1][0])

    def table_exists(self, schema: str, table: str) -> bool:
        rows = self.query(
            "select count(*) from iceberg.information_schema.tables "
            f"where table_schema = '{schema}' and table_name = '{table}'"
        )
        return bool(rows) and rows[-1][0] == "1"

    # Reports ----------------------------------------------------------------

    def reports(self) -> dict[str, dict[str, Any]]:
        """Every WAP report, by logical run ID."""
        found: dict[str, dict[str, Any]] = {}
        for path in sorted(self.reports_dir.glob("*.json")):
            try:
                found[path.stem] = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
        return found

    def new_reports(
        self, before: set[str], *, selecting: str, excluding: Sequence[str] = ()
    ) -> list[tuple[str, dict[str, Any]]]:
        """Reports created since ``before`` whose run selected ``selecting``."""
        return [
            (logical, report)
            for logical, report in self.reports().items()
            if logical not in before
            and selecting in _selection(report)
            and not set(excluding) & set(_selection(report))
        ]

    def wait_for(
        self,
        predicate: Callable[[dict[str, dict[str, Any]]], list[tuple[str, dict[str, Any]]]],
        *,
        timeout: float,
        what: str,
    ) -> list[tuple[str, dict[str, Any]]]:
        """Poll the reports until ``predicate`` returns some; raise after ``timeout``."""
        deadline = time.monotonic() + timeout
        while True:
            found = predicate(self.reports())
            if found:
                return found
            if time.monotonic() > deadline:
                raise MatrixError(f"timed out after {timeout:.0f}s waiting for {what}")
            time.sleep(10)


def _selection(report: dict[str, Any]) -> list[str]:
    return list(report.get("asset_selection") or report.get("airflow_batch_assets") or [])


def _trigger(logical: str, report: dict[str, Any]) -> str | None:
    """``cron`` or ``watch`` for a scheduled or watched run, else None."""
    trigger = (report.get("airflow_batch_tags") or {}).get("phlo/trigger")
    if trigger:
        return str(trigger)
    # Dagster's logical run IDs say what started them.
    kind = logical.split("-", 1)[0]
    return kind if kind in {"cron", "watch"} else None


def require_published(lake: Lakehouse, logical: str, report: dict[str, Any]) -> None:
    """A published run: promoted, with complete run evidence.

    Promotion marks the run published first and reconciles its evidence after
    (retrying a few times), so wait for that verdict rather than read it early.
    """
    if report.get("status") != "promoted":
        raise MatrixError(
            f"{logical} was not published: {report.get('status')} ({report.get('failure_reason')})"
        )
    deadline = time.monotonic() + EVIDENCE_TIMEOUT
    while report.get("evidence_completeness") is None and time.monotonic() < deadline:
        time.sleep(5)
        report = lake.reports().get(logical, report)
    if report.get("evidence_completeness") != "complete":
        raise MatrixError(
            f"{logical} was published with {report.get('evidence_completeness')} evidence: "
            f"missing {report.get('missing_evidence')}"
        )


# Scenarios ------------------------------------------------------------------


class Scenarios:
    """Each WAP path, run against one lakehouse."""

    def __init__(self, lake: Lakehouse, first_day: date) -> None:
        self.lake = lake
        self.day = first_day

    def partition(self, offset: int) -> str:
        return (self.day - timedelta(days=offset)).isoformat()

    def _materialize(
        self, args: Sequence[str], *, selecting: str, outcome: Outcome
    ) -> list[tuple[str, dict[str, Any]]]:
        before = set(self.lake.reports())
        self.lake.phlo(["materialize", *args, "--wait"], timeout=WAP_TIMEOUT + 300)
        runs = self.lake.new_reports(before, selecting=selecting)
        outcome.reports += [logical for logical, _ in runs]
        if not runs:
            raise MatrixError(f"no WAP report for {' '.join(args)}")
        for logical, report in runs:
            require_published(self.lake, logical, report)
        return runs

    def manual(self, outcome: Outcome) -> None:
        self._materialize(
            ["dlt_events", "--partition", self.partition(10)],
            selecting="dlt_events",
            outcome=outcome,
        )
        if self.lake.scalar("select count(*) from iceberg.raw.events") == 0:
            raise MatrixError("raw.events is empty on main after a published run")

    def mixed_selection(self, outcome: Outcome) -> None:
        exports = self.lake.project_dir / ".phlo" / "exports" / "events_export"
        current_before = _current_manifest(exports)
        self._materialize(
            [
                "--select",
                "+events_export,+region_names,+events_incremental",
                "--partition",
                self.partition(9),
            ],
            selecting="events_export",
            outcome=outcome,
        )
        events = self.lake.scalar("select count(*) from iceberg.raw.events")
        staged = self.lake.scalar("select count(*) from iceberg.raw.stg_events")
        if staged != events:
            raise MatrixError(
                f"dbt read the published target, not the run's branch: stg_events has "
                f"{staged} rows, raw.events {events}"
            )
        if self.lake.scalar("select count(*) from iceberg.raw.region_names") != 2:
            raise MatrixError("region_names was not built from the seed and regions")
        manifest = _current_manifest(exports)
        if manifest is None or manifest == current_before:
            raise MatrixError("the published run's export set did not become current")
        summary = json.loads((exports / Path(manifest).parent / "summary.json").read_text())
        if summary["events"] != events or summary["regions"] != 2:
            raise MatrixError(f"the export read the published target, not the branch: {summary}")

    def incremental_again(self, outcome: Outcome) -> None:
        self._materialize(
            ["--select", "+events_incremental", "--partition", self.partition(8)],
            selecting="events_incremental",
            outcome=outcome,
        )
        events = self.lake.scalar("select count(distinct event_id) from iceberg.raw.events")
        merged = self.lake.scalar("select count(*) from iceberg.raw.events_incremental")
        if merged != events:
            raise MatrixError(f"events_incremental has {merged} rows, raw.events {events} keys")

    def failing_check(self, outcome: Outcome) -> None:
        before = set(self.lake.reports())
        result = self.lake.phlo(
            ["materialize", "dlt_bad_rows", "--partition", self.partition(10), "--wait"],
            timeout=WAP_TIMEOUT,
            check=False,
        )
        runs = self.lake.new_reports(before, selecting="dlt_bad_rows")
        outcome.reports += [logical for logical, _ in runs]
        if result.returncode == 0:
            raise MatrixError("a run whose blocking check failed reported success")
        if not runs or any(report.get("status") == "promoted" for _, report in runs):
            raise MatrixError(f"a failed check was published or not reported: {runs}")
        if self.lake.table_exists("raw", "bad_rows"):
            raise MatrixError("raw.bad_rows reached main although its check failed")

    def retried_source(self, outcome: Outcome) -> None:
        self._materialize(
            ["dlt_flaky_rows", "--partition", self.partition(10)],
            selecting="dlt_flaky_rows",
            outcome=outcome,
        )

    def approval(self, outcome: Outcome) -> None:
        before = set(self.lake.reports())
        held = self.lake.phlo(
            [
                "materialize",
                "dlt_gated_orders",
                "--partition",
                self.partition(10),
                "--wait",
                "--timeout",
                "600",
            ],
            timeout=900,
            check=False,
        )
        if held.returncode == 0:
            raise MatrixError("a run held for approval reported it was published")
        runs = self.lake.new_reports(before, selecting="dlt_gated_orders")
        if len(runs) != 1:
            raise MatrixError(f"expected one held run, found {runs}")
        logical, report = runs[0]
        outcome.reports.append(logical)
        if report.get("status") != "promotion_blocked":
            raise MatrixError(f"{logical} was not held: {report.get('status')}")
        if self.lake.table_exists("raw", "gated_orders"):
            raise MatrixError("raw.gated_orders reached main before approval")
        self.lake.phlo(["wap", "approve", logical], timeout=120)
        self.lake.wait_for(
            lambda reports: (
                [(logical, reports[logical])]
                if reports.get(logical, {}).get("status") == "promoted"
                else []
            ),
            timeout=300,
            what=f"{logical} to publish after approval",
        )
        require_published(self.lake, logical, self.lake.reports()[logical])
        if self.lake.scalar("select count(*) from iceberg.raw.gated_orders") != 3:
            raise MatrixError("the approved candidate was not published whole")

    def overlap(self, outcome: Outcome) -> None:
        before = set(self.lake.reports())
        partition = self.partition(7)
        argv = [self.lake.phlo_bin, "materialize", "dlt_events", "--partition", partition, "--wait"]
        env = {**os.environ, "PHLO_PROJECT_PATH": str(self.lake.project_dir)}
        processes = []
        for _ in range(2):
            processes.append(
                subprocess.Popen(
                    argv,
                    cwd=self.lake.project_dir,
                    env=env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                )
            )
            time.sleep(3)
        outputs = [process.communicate(timeout=WAP_TIMEOUT * 2)[0] for process in processes]
        failed = [o[-1500:] for p, o in zip(processes, outputs, strict=True) if p.returncode]
        if failed:
            raise MatrixError("an overlapping run failed:\n" + "\n---\n".join(failed))
        runs = self.lake.new_reports(before, selecting="dlt_events")
        outcome.reports += [logical for logical, _ in runs]
        if len(runs) != 2:
            raise MatrixError(f"expected two published runs, found {len(runs)}")
        for logical, report in runs:
            require_published(self.lake, logical, report)
        rows = self.lake.query(
            "select count(*), count(distinct event_id) from iceberg.raw.events "
            f"where _phlo_partition_date = '{partition}'"
        )
        count, distinct = (int(value) for value in rows[-1])
        if count != distinct:
            raise MatrixError(f"overlapping runs duplicated rows: {count} rows, {distinct} keys")

    def cron(self, outcome: Outcome) -> None:
        runs = self.lake.wait_for(
            lambda reports: [
                (logical, report)
                for logical, report in reports.items()
                if "dlt_ticks" in _selection(report) and report.get("status") == "promoted"
            ],
            timeout=600,
            what="a cron tick to publish dlt_ticks",
        )
        outcome.reports += [logical for logical, _ in runs]
        unsettled = [
            logical
            for logical, report in self.lake.reports().items()
            if "dlt_ticks" in _selection(report) and report.get("status") == "promotion_blocked"
        ]
        if unsettled:
            raise MatrixError(f"cron runs blocked: {unsettled}")
        for logical, report in runs:
            require_published(self.lake, logical, report)

    def watch(self, outcome: Outcome) -> None:
        before = set(self.lake.reports())
        (self.lake.project_dir / "inbox" / f"drop-{int(time.time())}.txt").write_text("hello\n")
        runs = self.lake.wait_for(
            lambda reports: [
                (logical, report)
                for logical, report in reports.items()
                if logical not in before
                and _trigger(logical, report) == "watch"
                and report.get("status") in SETTLED
            ],
            timeout=600,
            what="the watch sensor to publish the new file",
        )
        outcome.reports += [logical for logical, _ in runs]
        for logical, report in runs:
            require_published(self.lake, logical, report)

    def backfill(self, outcome: Outcome) -> None:
        start, end = self.partition(5), self.partition(4)
        before = set(self.lake.reports())
        if self.lake.orchestrator == "airflow":
            args = [
                "materialize",
                "--select",
                "+events_export,+region_names",
                "--partition-range",
                f"{start}..{end}",
                "--wait",
            ]
        else:
            args = [
                "backfill",
                "--select",
                "+events_export,+region_names",
                "--start-date",
                start,
                "--end-date",
                end,
            ]
        self.lake.phlo(args, timeout=WAP_TIMEOUT * 3)
        runs = self.lake.wait_for(
            lambda reports: (
                [
                    (logical, report)
                    for logical, report in reports.items()
                    if logical not in before and "events_export" in _selection(report)
                ]
                if all(
                    report.get("status") in SETTLED
                    for logical, report in reports.items()
                    if logical not in before and "events_export" in _selection(report)
                )
                else []
            ),
            timeout=600,
            what="the backfill's runs to settle",
        )
        outcome.reports += [logical for logical, _ in runs]
        for logical, report in runs:
            require_published(self.lake, logical, report)
        published = {
            row[0]
            for row in self.lake.query(
                "select distinct _phlo_partition_date from iceberg.raw.events"
            )
        }
        if not {start, end} <= published:
            raise MatrixError(f"backfilled partitions missing on main: {sorted(published)}")

    def nothing_left_unsettled(self, outcome: Outcome) -> None:
        """Every run settles; none waits for ever.

        A cron tick or watched change may have launched a run just before this
        check, so runs still going get time to settle first.
        """

        def unsettled_now() -> dict[str, Any]:
            return {
                logical: report.get("status")
                for logical, report in self.lake.reports().items()
                if report.get("status") not in SETTLED
            }

        deadline = time.monotonic() + WAP_TIMEOUT
        unsettled = unsettled_now()
        while unsettled and time.monotonic() < deadline:
            time.sleep(15)
            unsettled = unsettled_now()
        if unsettled:
            raise MatrixError(f"runs left unsettled: {unsettled}")
        queue = self.lake.project_dir / ".phlo" / "wap-queue"
        waiting = sorted(path.name for path in queue.glob("*.json")) if queue.is_dir() else []
        if waiting:
            raise MatrixError(f"launches left waiting in the queue: {waiting}")


def _current_manifest(exports: Path) -> str | None:
    current = exports / "current.json"
    if not current.exists():
        return None
    return str(json.loads(current.read_text(encoding="utf-8"))["manifest"])


SCENARIOS: list[tuple[str, str]] = [
    ("manual materialize", "manual"),
    ("mixed selection: dlt + dbt + seed + export", "mixed_selection"),
    ("dbt incremental model on its second run", "incremental_again"),
    ("failing blocking check publishes nothing", "failing_check"),
    ("retried source", "retried_source"),
    ("approval", "approval"),
    ("overlapping runs of one table", "overlap"),
    ("cron schedule", "cron"),
    ("watched folder", "watch"),
    ("backfill", "backfill"),
    ("nothing left unsettled", "nothing_left_unsettled"),
]


# Setup and main ---------------------------------------------------------------


def start_lakehouse(args: argparse.Namespace) -> Lakehouse:
    """Scaffold a fresh project with the fixture and start its stack."""
    project_dir: Path = args.project_dir.expanduser().resolve()
    if args.reuse and (project_dir / "phlo.yaml").exists():
        lake = Lakehouse(project_dir, args.orchestrator)
        lake.phlo(["services", "start"], timeout=2400, check=False)
        return lake
    if project_dir.exists():
        shutil.rmtree(project_dir)
    project_dir.parent.mkdir(parents=True, exist_ok=True)
    lake = Lakehouse(project_dir, args.orchestrator)
    init = ["init", project_dir.name, "--template", "csv-batch"]
    if args.orchestrator != "dagster":
        init += ["--orchestrator", args.orchestrator]
    subprocess.run([lake.phlo_bin, *init], cwd=project_dir.parent, check=True, timeout=300)
    write_fixture(project_dir)
    for certificate in args.extra_ca:
        target = project_dir / ".phlo" / "certs" / Path(certificate).name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(certificate, target)
    services = ["services", "init", "--dev", "--phlo-source", str(args.phlo_source)]
    if args.secure:
        services.append("--secure")
    lake.phlo(services, timeout=900)
    bundle = project_dir / ".phlo" / "certs" / "ca-bundle.crt"
    if args.extra_ca and bundle.exists():
        # A TLS stack's containers trust only this bundle (SSL_CERT_FILE).
        with bundle.open("a", encoding="utf-8") as handle:
            for certificate in args.extra_ca:
                handle.write("\n" + Path(certificate).read_text(encoding="utf-8"))
    secrets = project_dir / ".phlo" / "secrets" / ".env"
    secrets.parent.mkdir(parents=True, exist_ok=True)
    with secrets.open("a", encoding="utf-8") as handle:
        # Publish within seconds of a run ending, so the matrix runs in minutes.
        handle.write("\nPHLO_WAP_PROMOTION_INTERVAL_SECONDS=15\n")
    lake.phlo(["services", "start"], timeout=2400, check=False)
    return lake


def require_running(lake: Lakehouse, timeout: float = 900) -> None:
    """Fail setup, not every scenario, when the orchestrator never came up."""
    service = "airflow-scheduler" if lake.orchestrator == "airflow" else "dagster"
    deadline = time.monotonic() + timeout
    while True:
        running = subprocess.run(
            [
                "docker",
                "ps",
                "-q",
                "--filter",
                f"label=com.docker.compose.project={lake.project_dir.name}",
                "--filter",
                f"label=com.docker.compose.service={service}",
                "--filter",
                "status=running",
            ],
            capture_output=True,
            text=True,
        ).stdout.strip()
        if running:
            return
        if time.monotonic() > deadline:
            raise MatrixError(f"the stack's {service} service is not running")
        time.sleep(10)


def run_scenarios(lake: Lakehouse, report: Report, names: Sequence[tuple[str, str]]) -> None:
    runner = Scenarios(lake, datetime.now(UTC).date() - timedelta(days=1))
    for name, method in names:
        outcome = Outcome(name)
        report.outcomes.append(outcome)
        started = time.monotonic()
        try:
            getattr(runner, method)(outcome)
        except Exception as exc:
            outcome.error = f"{type(exc).__name__}: {exc}"[:3000]
        outcome.seconds = round(time.monotonic() - started, 1)
        print(f"[wap-matrix] {name}: {'ok' if outcome.passed else outcome.error}", flush=True)


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--orchestrator", choices=("dagster", "airflow"), default="dagster")
    parser.add_argument(
        "--project-dir",
        type=Path,
        default=Path.home() / "tmp" / "wapmatrix",
        help="Disposable project directory (replaced if it exists).",
    )
    parser.add_argument("--phlo-source", type=Path, default=REPO)
    parser.add_argument("--secure", action="store_true", help="Run the stack with TLS.")
    parser.add_argument(
        "--extra-ca",
        action="append",
        default=[],
        help="A CA certificate the stack's images must trust (behind a TLS proxy).",
    )
    parser.add_argument("--only", action="append", default=[], help="Run only matching scenarios.")
    parser.add_argument("--output", type=Path, help="Write the JSON result here.")
    parser.add_argument("--keep-running", action="store_true")
    parser.add_argument(
        "--reuse", action="store_true", help="Reuse a project an earlier --keep-running left."
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    """Run the matrix and return 0 only when every scenario passed."""
    args = parse_args(argv)
    report = Report(orchestrator=args.orchestrator)
    names = [
        scenario
        for scenario in SCENARIOS
        if not args.only or any(term.lower() in scenario[0].lower() for term in args.only)
    ]
    lake = None
    try:
        lake = start_lakehouse(args)
        require_running(lake)
        run_scenarios(lake, report, names)
    except Exception as exc:
        report.error = f"{type(exc).__name__}: {exc}"[:3000]
    finally:
        if lake is not None and not args.keep_running:
            lake.phlo(["services", "stop"], timeout=600, check=False)
    text = json.dumps(report.to_json(), indent=2)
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

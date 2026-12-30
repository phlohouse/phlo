"""phlo-transform mode of the golden path (``run_golden_path.py --transform phlo-transform``).

Proves a fresh ``phlo init --transform phlo-transform`` project end to end on
either stack: the images copy the pinned engine image in, dlt ingests the
csv-batch events, Dagster materialises a phlo-transform model through the real
binary (Trino on Iceberg/Nessie, or DuckDB on DuckLake), the workspace tests
run as asset checks, a re-run is skipped as unchanged, the mart is read back
through the API's query endpoint, a model reads another in the default
namespace, a daily-partitioned model rebuilds one day at a time, and a backup restores the tables together with the engine's state.
"""

from __future__ import annotations

import json
import re
import textwrap
import time
import urllib.request
from typing import TYPE_CHECKING, Any

# run_golden_path.py puts this directory on sys.path before importing this module.
from golden_path_common import (
    log_info,
    log_step,
    log_success,
    run_command,
    run_phlo,
    wait_for_http,
    write_file,
)
from golden_path_ducklake import stack_extra_packages

if TYPE_CHECKING:
    from pathlib import Path

    from run_golden_path import GoldenPathRun

PARTITION = "2025-01-15"
# In a domain's folder; the two staging models are in transforms/, for no domain.
MARTS = "domains/events/transform/marts"
MART = "marts.events_summary"
# data/events.csv of the csv-batch template, summarised by the model.
EXPECTED_MART = [
    {"name": "alpha", "events": 1, "total_value": 10},
    {"name": "beta", "events": 1, "total_value": 20},
]
EXPECTED_CHECKS = {"events_summary_name_present", "events_summary_name_unique"}
SECOND_PARTITION = "2025-01-16"
DAILY = "marts.events_daily"
# One row per name and day: the csv-batch ingest stamps each row's event_id
# with its partition date.
DAILY_SQL = """
-- @incremental partition=event_date
select cast(substr(event_id, length(event_id) - 9) as date) as event_date,
       name, count(*) as events
from raw.events
group by 1, 2
"""
# Two models at the top of transforms/, one reading the other. They land in the
# namespace ``default``, a reserved word in DuckDB, so this only runs when the
# engine quotes the reference it writes.
STAGING_SQL = f"select name, value from raw.events where event_id like '%-{PARTITION}'\n"
CONTRACT = """
[model."marts.events_summary"]
contract = { enforced = true }

[model."marts.events_summary".columns]
name = { type = "varchar" }
"""
CHAINED_SQL = "select name, sum(value) as total_value from stg_events group by name\n"
CHAINED = '"default".events_by_name'
EXPECTED_CHAINED = [("alpha", 10), ("beta", 20)]
# The mart after the restore check changes its SQL: values doubled.
CHANGED_MART = [{**row, "total_value": row["total_value"] * 2} for row in EXPECTED_MART]
SUMMARY_SQL = """
select name, count(*) as events, sum(value){factor} as total_value
from raw.events
where event_id like '%-{partition}'
group by name
"""
# The stack's phlo extras on Dagster, the query engine the API answers with, and the
# services that must not run on it.
STACKS = {
    "puddle": {
        "extras": ("puddle", "dagster"),
        "engine": "duckdb",
        "absent": {"trino", "nessie", "minio"},
    },
    "lake": {"extras": ("defaults",), "engine": "trino", "absent": set()},
}
# Services built from the Dagster and API Dockerfiles: they carry the engine.
ENGINE_SERVICES = ("dagster", "dagster-code", "dagster-daemon", "phlo-api")


class TransformGoldenPathFailure(RuntimeError):
    """A phlo-transform golden path step did not produce the expected result."""


def _expect(condition: bool, message: str) -> None:
    if not condition:
        raise TransformGoldenPathFailure(message)


def _stack(run: GoldenPathRun) -> dict[str, Any]:
    return STACKS[run.args.stack]


# ---------------------------------------------------------------------------
# Project setup
# ---------------------------------------------------------------------------


def _setup_venv(run: GoldenPathRun) -> Path:
    project_dir = run.project_dir
    python = project_dir / ".venv" / "bin" / "python"
    run_command(["uv", "venv", "--python", "3.12", str(project_dir / ".venv")], cwd=project_dir)
    install = ["uv", "pip", "install", "--python", str(python), "-e", str(run.phlo_source)]
    for extra in (*_stack(run)["extras"], "transform"):
        for spec in stack_extra_packages(run.phlo_source, extra):
            install.extend(["-e", spec])
    run_command(install, cwd=project_dir, timeout=900)
    return python


def _write_workspace(project_dir: Path) -> None:
    """Add a phlo-transform model with two workspace tests over the ingested events."""
    _write_summary(project_dir, factor="")
    write_file(project_dir / MARTS / "events_daily.sql", DAILY_SQL.lstrip())
    write_file(project_dir / "transforms" / "stg_events.sql", STAGING_SQL)
    write_file(project_dir / "transforms" / "events_by_name.sql", CHAINED_SQL)
    # A contract in a file of its own, and settings that phlo.toml includes.
    write_file(project_dir / "contracts" / "events_summary.toml", CONTRACT)
    settings = project_dir / "phlo.toml"
    write_file(settings, 'include = ["config/*.toml"]\n' + settings.read_text(encoding="utf-8"))
    write_file(project_dir / "config" / "seeds.toml", '[seeds]\nschema = "seeds"\n')
    write_file(
        project_dir / "tests" / "events_summary_name_present.sql",
        "select * from marts.events_summary where name is null\n",
    )
    write_file(
        project_dir / "tests" / "events_summary_name_unique.sql",
        "select name from marts.events_summary group by name having count(*) > 1\n",
    )


def _write_summary(project_dir: Path, *, factor: str) -> None:
    """Write the summary mart over the first partition's events, scaled by ``factor``."""
    write_file(
        project_dir / MARTS / "events_summary.sql",
        textwrap.dedent(SUMMARY_SQL.format(factor=factor, partition=PARTITION)).lstrip(),
    )


def _compose(project_dir: Path) -> dict[str, Any]:
    import yaml

    document = yaml.safe_load((project_dir / ".phlo" / "docker-compose.yml").read_text())
    return (document or {}).get("services") or {}


def _init_project(run: GoldenPathRun) -> None:
    stack = run.args.stack
    log_step(f"Step 1: Initialize a {stack} project with phlo-transform")
    run_phlo(
        [
            "init",
            run.project_name,
            "--stack",
            stack,
            "--orchestrator",
            "dagster",
            "--transform",
            "phlo-transform",
            "--template",
            "csv-batch",
            "--force",
        ],
        cwd=run.project_dir.parent,
        timeout=120,
    )
    _expect((run.project_dir / "phlo.toml").is_file(), "phlo init wrote no phlo.toml workspace")
    pyproject = (run.project_dir / "pyproject.toml").read_text(encoding="utf-8")
    _expect(",transform]" in pyproject, "phlo init did not add the phlo[transform] extra")

    extras = ",".join((*_stack(run)["extras"], "transform"))
    log_step(f"Step 2: Install phlo[{extras}] from this checkout")
    run.project_python = _setup_venv(run)

    log_step("Step 3: Initialize services (the images copy the pinned engine in)")
    if run.args.mode == "dev":
        command = ["services", "init", "--dev", "--phlo-source", str(run.phlo_source), "--force"]
    else:
        command = ["services", "init", "--no-dev", "--force"]
    run.phlo(command, timeout=180)
    run.reload_env()
    services = _compose(run.project_dir)
    absent = _stack(run)["absent"] & set(services)
    _expect(not absent, f"{stack} stack rendered services it does not run: {sorted(absent)}")
    for name in ENGINE_SERVICES:
        if name in services:
            _expect(
                "build" in services[name] and services[name].get("pull_policy") == "never",
                f"{name} would pull its published image, which has no phlo-transform engine",
            )
            # Copying the pinned engine image needs no compile: the argument is empty.
            arg = str(services[name]["build"].get("args", {}).get("PHLO_TRANSFORM_REF", ""))
            _expect(
                arg == "${PHLO_TRANSFORM_REF:-}",
                f"{name} would compile the engine (PHLO_TRANSFORM_REF={arg!r})",
            )
    revision = ""
    for dockerfile in (".phlo/dagster/Dockerfile", ".phlo/phlo-api/Dockerfile"):
        path = run.project_dir / dockerfile
        if path.is_file():
            match = re.search(
                r"^FROM \S+:([0-9a-f]{40})@sha256:[0-9a-f]{64} AS phlo-transform-prebuilt$",
                path.read_text(encoding="utf-8"),
                re.MULTILINE,
            )
            _expect(match is not None, f"{dockerfile} does not copy the pinned engine image")
            revision = match.group(1) if match else ""
    log_success(f"Images copy phlo-transform {revision[:12]}")
    _write_workspace(run.project_dir)
    run.reload_env()


def _start_services(run: GoldenPathRun) -> None:
    log_step("Step 4: Start the stack (no --build: the engine images must build by themselves)")
    # A user runs a plain `phlo services start`. The Dagster and API images
    # build here because phlo-transform extends them; the rest are pulled.
    run.phlo(["services", "start", "--ready-timeout", "900"], timeout=5400)
    run.reload_env()
    _expect(
        wait_for_http(f"{_api_url(run)}/health", name="phlo-api", timeout=300),
        "phlo-api did not become ready",
    )
    version = run.phlo(
        ["services", "exec", "dagster-code", "--", "phlo-transform", "--version"],
        timeout=120,
        stream_output=False,
    )
    _expect("phlo-transform" in version.stdout, f"no engine in dagster-code: {version.stdout}")
    log_success(f"dagster-code runs {version.stdout.strip().splitlines()[-1]}")


# ---------------------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------------------


def _api_url(run: GoldenPathRun) -> str:
    return f"http://127.0.0.1:{run.env_vars.get('PHLO_API_PORT', '4000')}"


def _api(run: GoldenPathRun, path: str, payload: dict | None = None) -> dict[str, Any]:
    request = urllib.request.Request(
        _api_url(run) + path,
        data=json.dumps(payload).encode() if payload is not None else None,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.loads(response.read())


def _environment(run: GoldenPathRun) -> str:
    return str(_api(run, "/api/v1/environments")["default_environment"])


def _query(run: GoldenPathRun, env: str, sql: str) -> dict[str, Any]:
    session = _api(run, f"/api/v1/queries?env={env}", {"sql": sql})
    deadline = time.monotonic() + 180
    while session["status"] not in {"completed", "failed", "cancelled"}:
        _expect(time.monotonic() < deadline, f"API query did not finish within 180s: {sql}")
        time.sleep(1)
        session = _api(run, f"/api/v1/queries/{session['id']}?env={env}")
    _expect(session["status"] == "completed", f"API query ended {session['status']}: {session}")
    return session


def _mart_rows(run: GoldenPathRun, env: str) -> list[dict[str, Any]]:
    session = _query(run, env, f"SELECT name, events, total_value FROM {MART} ORDER BY name")
    engine = _stack(run)["engine"]
    _expect(session["engine"] == engine, f"API query ran on {session['engine']}, not {engine}")
    return [
        {key: int(value) if key != "name" else value for key, value in row.items()}
        for row in session["result"]["rows"]
    ]


def _materialize(run: GoldenPathRun, asset: str, *, partition: str | None = None) -> None:
    command = ["run", asset]
    if partition:
        command.extend(["--partition", partition])
    run.phlo(command, timeout=1500)


def _verify_checks(run: GoldenPathRun, env: str) -> None:
    body = _api(run, f"/api/v1/assets/events_summary/checks?env={env}")
    passed = {e["check_name"] for e in body.get("executions", []) if e.get("passed") is True}
    failed = {e["check_name"] for e in body.get("executions", []) if e.get("passed") is False}
    _expect(not failed, f"events_summary has failed checks: {sorted(failed)}")
    _expect(
        passed >= EXPECTED_CHECKS,
        f"workspace tests not passed: {sorted(EXPECTED_CHECKS - passed)} (passed: {sorted(passed)})",
    )


def _daily_rows(run: GoldenPathRun, env: str) -> list[tuple[str, str, int]]:
    session = _query(
        run, env, f"SELECT event_date, name, events FROM {DAILY} ORDER BY event_date, name"
    )
    return [
        (str(row["event_date"])[:10], row["name"], int(row["events"]))
        for row in session["result"]["rows"]
    ]


def _expected_daily(*days: str) -> list[tuple[str, str, int]]:
    return [(day, row["name"], 1) for day in days for row in EXPECTED_MART]


def _run_pipeline(run: GoldenPathRun) -> None:
    log_step("Step 5: Ingest the csv-batch events with dlt")
    _materialize(run, "dlt_events", partition=PARTITION)
    env = _environment(run)

    log_step(f"Step 6: Materialise {MART} through phlo-transform")
    _materialize(run, "events_summary")
    rows = _mart_rows(run, env)
    _expect(rows == EXPECTED_MART, f"{MART} is {rows}, expected {EXPECTED_MART}")
    log_success(f"{MART} built by phlo-transform and read back through the API")

    log_step("Step 7: Workspace tests ran as asset checks")
    _verify_checks(run, env)
    log_success(f"events_summary: {', '.join(sorted(EXPECTED_CHECKS))} passed")

    log_step("Step 8: Re-materialise: unchanged model, same rows")
    _materialize(run, "events_summary")
    rows = _mart_rows(run, env)
    _expect(rows == EXPECTED_MART, f"re-run left {MART} as {rows}")
    log_success("Re-run kept the mart unchanged")

    log_step("Step 9: A model reads another model in the default namespace")
    _materialize(run, "stg_events")
    _materialize(run, "events_by_name")
    session = _query(run, env, f"SELECT name, total_value FROM {CHAINED} ORDER BY name")
    chained = [(row["name"], int(row["total_value"])) for row in session["result"]["rows"]]
    _expect(chained == EXPECTED_CHAINED, f"{CHAINED} is {chained}, expected {EXPECTED_CHAINED}")
    log_success("events_by_name built from stg_events")

    log_step(f"Step 10: {DAILY} builds one day per partition run")
    _materialize(run, "events_daily", partition=PARTITION)
    rows = _daily_rows(run, env)
    _expect(rows == _expected_daily(PARTITION), f"{DAILY} after {PARTITION}: {rows}")
    _materialize(run, "dlt_events", partition=SECOND_PARTITION)
    _materialize(run, "events_daily", partition=SECOND_PARTITION)
    rows = _daily_rows(run, env)
    expected = _expected_daily(PARTITION, SECOND_PARTITION)
    _expect(rows == expected, f"{DAILY} after {SECOND_PARTITION}: {rows}, expected {expected}")
    log_success(f"{DAILY} holds both days, each built by its own partition run")

    _try_a_change(run, env)
    _backup_and_restore(run, env)


def _try_a_change(run: GoldenPathRun, env: str) -> None:
    """``phlo try`` says what an edited model would change, and changes nothing live."""
    log_step(f"Step 11: Try a change to {MART} on a private copy")
    _write_summary(run.project_dir, factor=" * 3")
    tried = run.phlo(
        ["try", "run", "events_summary", "--key", "name", "--json"],
        timeout=1500,
        stream_output=False,
    )
    _write_summary(run.project_dir, factor="")
    outcome = json.loads(tried.stdout)["data"]["try"]
    [mart] = [table for table in outcome["comparisons"] if table["table"] == MART]
    found = (mart["added"], mart["removed"], mart["changed"], mart["changed_columns"])
    expected = (0, 0, len(EXPECTED_MART), {"total_value": len(EXPECTED_MART)})
    _expect(found == expected, f"the try found {found}, expected {expected}")
    rows = _mart_rows(run, env)
    _expect(rows == EXPECTED_MART, f"the try changed the live {MART}: {rows}")
    run.phlo(["try", "discard", outcome["name"], "--yes"], timeout=600)
    log_success("The try compared both versions and left the live mart alone")


def _backup_and_restore(run: GoldenPathRun, env: str) -> None:
    """Restore must bring back the engine's state with the tables it describes.

    After the backup the mart's SQL changes and is rebuilt. The restore puts
    the old table back, and the engine must rebuild it again: had its state
    stayed at the newer version, it would skip the model as up to date.
    """
    log_step("Step 12: Back up, change the mart, restore, rebuild")
    created = run.phlo(
        ["backup", "create", "--reason", "golden-path", "--json"], timeout=1800, stream_output=False
    )
    envelope = json.loads(created.stdout)
    _expect(envelope.get("status") == "success", f"backup create failed: {envelope}")
    backup_id = str(envelope["data"]["backup_id"])
    _write_summary(run.project_dir, factor=" * 2")
    _materialize(run, "events_summary")
    rows = _mart_rows(run, env)
    _expect(rows == CHANGED_MART, f"changed {MART} is {rows}, expected {CHANGED_MART}")

    run.phlo(["restore", backup_id, "--confirm", backup_id, "--json"], timeout=1800)
    run.reload_env()
    _expect(
        wait_for_http(f"{_api_url(run)}/health", name="phlo-api", timeout=300),
        "phlo-api did not come back after the restore",
    )
    env = _environment(run)
    rows = _mart_rows(run, env)
    _expect(rows == EXPECTED_MART, f"restored {MART} is {rows}, expected {EXPECTED_MART}")
    _materialize(run, "events_summary")
    rows = _mart_rows(run, env)
    _expect(
        rows == CHANGED_MART,
        f"after the restore {MART} is {rows}: the engine kept newer state than the table",
    )
    log_success("Restore brought back the tables and the engine state together")


def run_transform_phases(run: GoldenPathRun) -> None:
    """Run the phlo-transform golden path from a fresh project to an API query."""
    log_info(f"Stack: {run.args.stack}, transforms: phlo-transform")
    _init_project(run)
    _start_services(run)
    _run_pipeline(run)
    log_step(f"=== phlo-transform golden path ({run.args.stack}) complete")

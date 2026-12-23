"""Puddle stack mode of the golden path (``run_golden_path.py --stack puddle``).

Proves a fresh puddle project end to end with Dagster and dbt, its two swaps from
the stack's own DBOS and phlo-transform (packages/phlo-dbos/tests/test_live_stacks.py
runs those): dlt ingestion
with its Pandera contract and neutral quality rules (evaluated on DuckDB), a dbt
model with dbt tests, a re-run that must not duplicate rows, then the same mart
queried through the DuckDB CLI, the API (``/api/v1/queries``) and the
Observatory Query page in a real browser.

``--ducklake-data bucket`` keeps the lake's Parquet data in an S3 bucket (an
S3 emulator run as an inline service, as a user points the lake at R2 or
AWS) with the keys as project secrets, and checks the files land there. The
emulator's name must resolve to this machine (``127.0.0.1 localstack`` in
/etc/hosts), so the host CLI and the containers use one endpoint.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import textwrap
import time
import tomllib
import urllib.request
from pathlib import Path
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

if TYPE_CHECKING:
    from run_golden_path import GoldenPathRun

PARTITION = "2025-01-15"
MART_SQL = "SELECT name, events, total_value FROM raw_marts.events_summary ORDER BY name"
# data/events.csv of the csv-batch template, summarised by the dbt model.
EXPECTED_MART = [
    {"name": "alpha", "events": 1, "total_value": 10},
    {"name": "beta", "events": 1, "total_value": 20},
]
EXPECTED_CHECKS = {
    "dlt_events": {"pandera_contract", "events_quality"},
    "events_summary": {
        "dbt__not_null__events_summary__not_null_events_summary_name",
        "dbt__unique__events_summary__unique_events_summary_name",
    },
}
BROWSER_INSTALL_HINT = (
    "Install the browser driver: npm install --global agent-browser@0.38.1 "
    "&& agent-browser install --with-deps"
)


# Current LocalStack releases need an account's auth token; 4.12 runs without one.
LOCALSTACK = (
    "localstack/localstack:4.12@sha256:"
    "0df3a97da57de03a588c05d9b8f390f15c7033fc7c4512f94619d344bc3cd317"
)
BUCKET_HOST = "localstack"
BUCKET_ENDPOINT = f"http://{BUCKET_HOST}:4566"
BUCKET_DATA_PATH = "s3://golden-lake/ducklake/"
# The emulator accepts any keys; they still travel as project secrets.
BUCKET_KEY_ID = "golden-key"
BUCKET_SECRET = "golden-secret"


class DuckLakeGoldenPathFailure(RuntimeError):
    """A DuckLake golden path step did not produce the expected result."""


def _expect(condition: bool, message: str) -> None:
    if not condition:
        raise DuckLakeGoldenPathFailure(message)


# ---------------------------------------------------------------------------
# Project setup
# ---------------------------------------------------------------------------


def stack_extra_packages(phlo_source: Path, extra: str = "puddle") -> list[str]:
    """Return the workspace package specs ``phlo[<extra>]`` installs, extras kept.

    Reading the extra keeps this lane installing exactly what a user's
    ``uv add "phlo[puddle]"`` would, from the checkout instead of PyPI.
    """
    pyproject = tomllib.loads((phlo_source / "pyproject.toml").read_text(encoding="utf-8"))
    specs = pyproject["project"]["optional-dependencies"][extra]
    packages = []
    for spec in specs:
        match = re.match(r"^([A-Za-z0-9_.-]+)(\[[^\]]+\])?", spec)
        if match is None:
            raise DuckLakeGoldenPathFailure(f"Unreadable dependency in phlo[{extra}]: {spec}")
        name, extras = match.group(1), match.group(2) or ""
        package_dir = phlo_source / "packages" / name
        if not package_dir.is_dir():
            raise DuckLakeGoldenPathFailure(f"phlo[{extra}] names {name}, not in packages/")
        packages.append(f"{package_dir}{extras}")
    return packages


def _setup_venv(run: GoldenPathRun) -> Path:
    project_dir = run.project_dir
    python = project_dir / ".venv" / "bin" / "python"
    run_command(["uv", "venv", "--python", "3.12", str(project_dir / ".venv")], cwd=project_dir)
    install = ["uv", "pip", "install", "--python", str(python), "-e", str(run.phlo_source)]
    for extra in ("puddle", "dagster"):
        for spec in stack_extra_packages(run.phlo_source, extra):
            install.extend(["-e", spec])
    run_command(install, cwd=project_dir, timeout=900)
    return python


def _write_workflow_files(project_dir: Path) -> None:
    """Add a dbt mart with dbt tests and neutral quality rules on the raw table."""
    dbt = project_dir / "workflows" / "transforms" / "dbt"
    write_file(
        dbt / "dbt_project.yml",
        'name: golden_path\nversion: "1.0.0"\nconfig-version: 2\nprofile: phlo\n'
        'model-paths: ["models"]\n',
    )
    write_file(
        dbt / "models" / "sources" / "raw.yml",
        "version: 2\nsources:\n  - name: raw\n    schema: raw\n    tables:\n      - name: events\n",
    )
    write_file(
        dbt / "models" / "marts" / "events_summary.sql",
        textwrap.dedent("""
            {{ config(materialized='table', schema='marts') }}
            select name, count(*) as events, sum(value) as total_value
            from {{ source('raw', 'events') }}
            group by name
        """).lstrip(),
    )
    write_file(
        dbt / "models" / "marts" / "schema.yml",
        textwrap.dedent("""
            version: 2
            models:
              - name: events_summary
                columns:
                  - name: name
                    data_tests: [not_null, unique]
        """).lstrip(),
    )
    write_file(project_dir / "workflows" / "quality" / "__init__.py", '"""Quality rules."""\n')
    write_file(
        project_dir / "workflows" / "quality" / "events.py",
        textwrap.dedent('''
            """Neutral quality rules on the ingested events, run on the project query engine."""

            import phlo
            from phlo.quality_rules import not_null, range_between, unique


            @phlo.quality.rules(
                table="raw.events",
                asset_key="dlt_events",
                rules=[
                    not_null("event_id"),
                    unique("event_id"),
                    range_between("value", min_value=0, max_value=1000),
                ],
            )
            def events_quality():
                return None
        ''').lstrip(),
    )


def _init_project(run: GoldenPathRun) -> None:
    log_step("Step 1: Initialize a puddle project")
    run_phlo(
        [
            "init",
            run.project_name,
            "--stack",
            "puddle",
            "--orchestrator",
            "dagster",
            "--transform",
            "dbt",
            "--template",
            "csv-batch",
            "--force",
        ],
        cwd=run.project_dir.parent,
        timeout=120,
    )
    phlo_yaml = (run.project_dir / "phlo.yaml").read_text(encoding="utf-8")
    for line in ("table_store: ducklake", "catalog: ducklake", "query_engine: duckdb"):
        _expect(line in phlo_yaml, f"phlo init --stack puddle did not write {line!r}")

    log_step("Step 2: Install phlo[puddle,dagster] from this checkout")
    run.project_python = _setup_venv(run)

    if _bucket_mode(run):
        _add_bucket_service(run)

    log_step("Step 3: Initialize services")
    if run.args.mode == "dev":
        command = ["services", "init", "--dev", "--phlo-source", str(run.phlo_source), "--force"]
    else:
        command = ["services", "init", "--no-dev", "--force"]
    run.phlo(command, timeout=180)
    services = _compose_services(run.project_dir)
    absent = {"trino", "nessie", "minio"} & services
    _expect(not absent, f"Puddle rendered services of the lake stack: {sorted(absent)}")
    _expect(
        {"postgres", "dagster", "phlo-api", "observatory"} <= services,
        f"Puddle on Dagster is missing core services: {sorted(services)}",
    )
    _write_workflow_files(run.project_dir)
    if _bucket_mode(run):
        _point_lake_at_bucket(run)
    run.reload_env()


def _bucket_mode(run: GoldenPathRun) -> bool:
    return getattr(run.args, "ducklake_data", "local") == "bucket"


def _add_bucket_service(run: GoldenPathRun) -> None:
    """Run an S3 emulator next to the stack, as a user's R2 or AWS bucket stands in."""
    import yaml

    log_step("Step 2b: Add an S3 bucket for the lake's data")
    try:
        address = socket.gethostbyname(BUCKET_HOST)
    except OSError:
        address = ""
    _expect(
        address.startswith("127."),
        f"{BUCKET_HOST} must resolve to this machine: add '127.0.0.1 {BUCKET_HOST}' to /etc/hosts",
    )
    path = run.project_dir / "phlo.yaml"
    config = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    config.setdefault("services", {})[BUCKET_HOST] = {
        "type": "inline",
        "image": LOCALSTACK,
        "environment": {"SERVICES": "s3"},
        "ports": ["4566:4566"],
    }
    # Settings that are not secret go in phlo.yaml, as the guide says.
    config.setdefault("env", {}).update(
        {
            "DUCKLAKE_DATA_PATH": BUCKET_DATA_PATH,
            "DUCKLAKE_S3_ENDPOINT": BUCKET_ENDPOINT,
            "DUCKLAKE_S3_REGION": "us-east-1",
        }
    )
    path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")


def _point_lake_at_bucket(run: GoldenPathRun) -> None:
    """Store the bucket's keys as project secrets."""
    for name, value in (
        ("DUCKLAKE_S3_ACCESS_KEY_ID", BUCKET_KEY_ID),
        ("DUCKLAKE_S3_SECRET_ACCESS_KEY", BUCKET_SECRET),
    ):
        # Emulator keys, so passing them as arguments leaks nothing.
        run.phlo(["secrets", "set", name, value], timeout=120)


def _create_bucket(run: GoldenPathRun) -> None:
    """Create the bucket: phlo never creates a user's bucket, the user brings it."""
    script = textwrap.dedent(f"""
        from pyarrow import fs
        store = fs.S3FileSystem(endpoint_override="{BUCKET_HOST}:4566", scheme="http",
            access_key="{BUCKET_KEY_ID}", secret_key="{BUCKET_SECRET}", region="us-east-1",
            allow_bucket_creation=True)
        store.create_dir("{BUCKET_DATA_PATH.removeprefix("s3://").split("/")[0]}")
    """)
    run_command([str(run.project_python), "-c", script], cwd=run.project_dir, timeout=120)


def _verify_bucket_files(run: GoldenPathRun) -> None:
    log_step("Step 7b: The lake's data files are in the bucket, not on disk")
    script = textwrap.dedent(f"""
        import json
        from pyarrow import fs
        store = fs.S3FileSystem(endpoint_override="{BUCKET_HOST}:4566", scheme="http",
            access_key="{BUCKET_KEY_ID}", secret_key="{BUCKET_SECRET}", region="us-east-1")
        infos = store.get_file_info(
            fs.FileSelector("{BUCKET_DATA_PATH.removeprefix("s3://")}", recursive=True))
        print(json.dumps([i.path for i in infos if i.type == fs.FileType.File]))
    """)
    result = run_command(
        [str(run.project_python), "-c", script],
        cwd=run.project_dir,
        timeout=120,
        stream_output=False,
    )
    files = json.loads(result.stdout.strip().splitlines()[-1])
    parquet = [path for path in files if path.endswith(".parquet")]
    _expect(bool(parquet), f"no Parquet files under {BUCKET_DATA_PATH}: {files}")
    local = run.project_dir / ".phlo" / "ducklake" / "data"
    _expect(not local.exists(), f"data was written to {local} as well")
    log_success(f"{len(parquet)} Parquet files under {BUCKET_DATA_PATH}")


def _compose_services(project_dir: Path) -> set[str]:
    import yaml

    document = yaml.safe_load((project_dir / ".phlo" / "docker-compose.yml").read_text())
    return set((document or {}).get("services") or {})


def _start_services(run: GoldenPathRun) -> None:
    log_step("Step 4: Start the services")
    # --build: every image comes from this checkout, Observatory included, so
    # the lane tests the code under test rather than the last published image.
    run.phlo(["services", "start", "--build", "--ready-timeout", "600"], timeout=2400)
    env = run.reload_env()
    if _bucket_mode(run):
        _create_bucket(run)
    run.dagster_port = int(env.get("DAGSTER_PORT", "3000"))
    run.postgres_port = int(env.get("POSTGRES_PORT", "5432"))
    _expect(
        wait_for_http(f"{_api_url(run)}/health", name="phlo-api", timeout=180),
        "phlo-api did not become ready",
    )
    _expect(
        wait_for_http(f"{_observatory_url(run)}/healthz", name="Observatory", timeout=180),
        "Observatory did not become ready",
    )
    status = run.phlo(["status", "--services", "--json"], timeout=120, stream_output=False)
    _expect(
        not ({"trino", "minio", "nessie"} & set(_json_tail(status.stdout).get("services", {}))),
        "phlo status reports services of the lake stack",
    )


# ---------------------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------------------


def _duckdb_rows(run: GoldenPathRun, sql: str) -> list[dict[str, Any]]:
    result = run.phlo(["duckdb", "query", sql, "--json"], timeout=300, stream_output=False)
    return json.loads(result.stdout)["data"]


def _materialize(run: GoldenPathRun, asset: str) -> None:
    run.phlo(["materialize", asset, "--partition", PARTITION], timeout=1500)


def _run_pipeline(run: GoldenPathRun) -> None:
    log_step("Step 5: Ingest with dlt into DuckLake")
    _materialize(run, "dlt_events")
    count = _duckdb_rows(run, "SELECT count(*) AS n FROM raw.events")[0]["n"]
    _expect(count == 2, f"raw.events has {count} rows, expected 2")
    log_success("raw.events has 2 rows")

    log_step("Step 6: Re-run the same partition (must merge, not append)")
    _materialize(run, "dlt_events")
    count = _duckdb_rows(run, "SELECT count(*) AS n FROM raw.events")[0]["n"]
    _expect(count == 2, f"re-ingest left {count} rows in raw.events, expected 2")
    log_success("Re-ingest kept 2 rows")

    log_step("Step 7: Transform with dbt on DuckDB")
    _materialize(run, "events_summary")
    rows = _normalise(_duckdb_rows(run, MART_SQL))
    _expect(rows == EXPECTED_MART, f"raw_marts.events_summary is {rows}")
    log_success("dbt mart verified through the DuckDB CLI")
    if _bucket_mode(run):
        # Ingested rows that fit in the catalogue stay inlined there; flush them
        # to Parquet so the files must reach the bucket.
        run.phlo(["duckdb", "query", "CALL ducklake_flush_inlined_data('lake')"], timeout=300)
        _verify_bucket_files(run)


def _normalise(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Make integer columns comparable whether they arrive as int or string."""
    return [
        {key: int(value) if key != "name" else value for key, value in row.items()} for row in rows
    ]


# ---------------------------------------------------------------------------
# API and Observatory
# ---------------------------------------------------------------------------


def _api_url(run: GoldenPathRun) -> str:
    return f"http://127.0.0.1:{run.env_vars.get('PHLO_API_PORT', '4000')}"


def _observatory_url(run: GoldenPathRun) -> str:
    return f"http://127.0.0.1:{run.env_vars.get('OBSERVATORY_PORT', '3001')}"


def _environment(run: GoldenPathRun) -> str:
    return str(_api(run, "/api/v1/environments")["default_environment"])


def _api(run: GoldenPathRun, path: str, payload: dict | None = None) -> dict[str, Any]:
    request = urllib.request.Request(
        _api_url(run) + path,
        data=json.dumps(payload).encode() if payload is not None else None,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.loads(response.read())


def _verify_checks(run: GoldenPathRun, env: str) -> None:
    log_step("Step 8: Quality checks passed (Pandera, neutral rules on DuckDB, dbt tests)")
    for asset, expected in EXPECTED_CHECKS.items():
        body = _api(run, f"/api/v1/assets/{asset}/checks?env={env}")
        passed = {e["check_name"] for e in body.get("executions", []) if e.get("passed") is True}
        failed = {e["check_name"] for e in body.get("executions", []) if e.get("passed") is False}
        _expect(not failed, f"{asset} has failed checks: {sorted(failed)}")
        _expect(expected <= passed, f"{asset} checks not passed: {sorted(expected - passed)}")
        log_success(f"{asset}: {', '.join(sorted(expected))} passed")


def _verify_api_query(run: GoldenPathRun, env: str) -> None:
    log_step("Step 9: Query the mart through the API")
    engines = _api(run, f"/api/v1/query/engines?env={env}")["items"]
    _expect(
        [engine["id"] for engine in engines] == ["duckdb"],
        f"API query engines are {engines}, expected only duckdb",
    )
    preview = _api(run, f"/api/v1/assets/events_summary/preview?env={env}")
    _expect(len(preview.get("rows", [])) == 2, f"asset preview returned {preview.get('rows')}")
    session = _api(run, f"/api/v1/queries?env={env}", {"sql": MART_SQL})
    deadline = time.monotonic() + 120
    while session["status"] not in {"completed", "failed", "cancelled"}:
        _expect(time.monotonic() < deadline, "API query did not finish within 120s")
        time.sleep(1)
        session = _api(run, f"/api/v1/queries/{session['id']}?env={env}")
    _expect(session["status"] == "completed", f"API query ended {session['status']}")
    _expect(session["engine"] == "duckdb", f"API query ran on {session['engine']}")
    rows = _normalise(session["result"]["rows"])
    _expect(rows == EXPECTED_MART, f"API query returned {rows}")
    log_success("API returned the mart rows from DuckDB")


def _browser(session: str, *args: str) -> dict[str, Any]:
    result = subprocess.run(
        ["agent-browser", "--session", session, *args, "--json"],
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )
    try:
        envelope = json.loads(result.stdout)
    except ValueError:
        envelope = {"success": False, "error": result.stderr.strip()}
    _expect(
        bool(envelope.get("success")),
        f"Browser step {args[0]} failed: {envelope.get('error')}",
    )
    return envelope.get("data") or {}


_RESULTS_TABLE_JS = (
    "(() => { const t=document.querySelector('table[aria-label=\"Query results\"]'); "
    "return {headers:[...t.querySelectorAll('thead th')].map(c=>c.textContent.trim()),"
    "rows:[...t.querySelectorAll('tbody tr')].map(r=>[...r.querySelectorAll('td')]"
    ".map(c=>c.textContent.trim()))}; })()"
)


def _verify_observatory_query(run: GoldenPathRun, env: str) -> None:
    log_step("Step 10: Query the mart on the Observatory Query page")
    _expect(shutil.which("agent-browser") is not None, BROWSER_INSTALL_HINT)
    session = f"ducklake-golden-path-{os.getpid()}"
    try:
        _browser(session, "open", f"{_observatory_url(run)}/query?env={env}")
        _browser(session, "wait", ".cm-content")
        # The bar above the answer starts with the engine's name.
        engine = _browser(
            session,
            "eval",
            "document.querySelector('[title^=\"Only reads\"]')?.textContent.split(',')[0].trim()",
        ).get("result")
        _expect(engine == "DuckDB", f"Query page engine is {engine!r}, expected DuckDB")
        _browser(session, "click", ".cm-content")
        _browser(session, "press", "Meta+A" if sys.platform == "darwin" else "Control+A")
        _browser(session, "press", "Backspace")
        _browser(session, "type", ".cm-content", MART_SQL)
        _browser(session, "press", "Escape")  # close the completion popup
        _browser(session, "find", "role", "button", "click", "--name", "Run", "--exact")
        _browser(session, "wait", 'table[aria-label="Query results"] tbody')
        table = _browser(session, "eval", _RESULTS_TABLE_JS).get("result") or {}
        expected_rows = [
            [str(i), row["name"], str(row["events"]), str(row["total_value"])]
            for i, row in enumerate(EXPECTED_MART, start=1)
        ]
        _expect(table.get("rows") == expected_rows, f"Query page showed {table}")
        screenshot = run.project_dir / "observatory-query.png"
        _browser(session, "screenshot", str(screenshot))
        log_success(f"Observatory Query page showed the mart rows ({screenshot})")
    finally:
        subprocess.run(
            ["agent-browser", "--session", session, "close"],
            capture_output=True,
            timeout=60,
            check=False,
        )


def _json_tail(stdout: str) -> dict[str, Any]:
    """Return the JSON document at the end of a command's output."""
    start = stdout.find("{")
    _expect(start >= 0, "command printed no JSON")
    payload = json.loads(stdout[start:])
    return payload.get("data", payload) if isinstance(payload, dict) else {}


def run_ducklake_phases(run: GoldenPathRun) -> None:
    """Run the DuckLake golden path from a fresh project to a browser query."""
    log_info("Stack: puddle on Dagster (DuckLake tables, DuckDB queries, no Trino/Nessie/MinIO)")
    if _bucket_mode(run):
        log_info(f"DuckLake data: {BUCKET_DATA_PATH} on an S3 emulator")
    _init_project(run)
    _start_services(run)
    _run_pipeline(run)
    env = _environment(run)
    _verify_checks(run, env)
    _verify_api_query(run, env)
    _verify_observatory_query(run, env)
    log_step("=== DuckLake golden path complete")

"""Live test: the puddle and pond stacks as ``phlo init`` writes them.

Each starts a fresh project with nothing but ``--stack``, loads data with dlt,
builds a phlo-transform model from it and reads the result back. A puddle does
that on this machine with no container running, and so do the Observatory and
the services it needs once they are added. A tool that only runs in a container
gets one there, beside them. A pond does it in its worker
container, and must leave the catalogue in the stack's PostgreSQL and the
tables' files in SeaweedFS, with nothing of the lakehouse on disk.
"""

from __future__ import annotations

import json
import subprocess
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import pytest
import requests
from phlo_testing.live import LiveProject, live_project, wait_until
from pyarrow import fs

if TYPE_CHECKING:
    from collections.abc import Iterator

pytestmark = [pytest.mark.integration, pytest.mark.live]

DAY = "2025-01-15"
MODEL = """select name, count(*) as events, sum(value) as total
from raw.events
group by name
"""
METRICS = """semantic_models:
  - name: names
    table: gold.by_name
    dimensions:
      - {name: name}
    measures:
      - {name: total_sum, agg: sum, expr: total}
metrics:
  - {name: revenue, type: simple, measure: total_sum}
"""
ROWS = [
    {"name": "alpha", "events": 1, "total": 10},
    {"name": "beta", "events": 1, "total": 20},
]

ORDERS = """import pandera.pandas as pa
import phlo


class Orders(pa.DataFrameModel):
    id: int
    status: str = pa.Field(isin=["paid", "open"])
    amount: float


@phlo.ingest.dlt(
    table_name="orders",
    unique_key="id",
    group="csv",
    validation_schema=Orders,
    rejected_rows={"max_percent": 60},
)
def orders(partition_date: str):
    return [
        {"id": 1, "status": "paid", "amount": 10.0},
        {"id": 2, "status": "stolen", "amount": 4.0},
        {"id": 3, "status": "open", "amount": "n/a"},
        {"id": 4, "status": "open", "amount": 2.5},
    ]
"""


def _build(project: LiveProject) -> None:
    project.write("domains/shared/transform/gold/by_name.sql", MODEL)
    project.write("phlo.toml", '[transform]\ndefault_materialization = "table"\n')
    project.phlo("run", "+by_name", "--partition", DAY, timeout=900)


def _rows(project: LiveProject, sql: str) -> list[dict[str, object]]:
    return project.phlo_json("duckdb", "query", sql)


def _try_a_change(project: LiveProject) -> None:
    """``phlo try`` shows what an edited model would do and leaves the live lakehouse alone."""
    history = project.phlo_json("status")
    project.write(
        "domains/shared/transform/gold/by_name.sql", MODEL.replace("sum(value)", "sum(value) * 2")
    )
    try:
        tried = project.phlo_json("try", "run", "by_name", "--key", "name", timeout=900)["try"]
    finally:
        project.write("domains/shared/transform/gold/by_name.sql", MODEL)
    assert tried["status"] == "success", tried
    [table] = tried["comparisons"]
    assert (table["table"], table["added"], table["removed"]) == ("gold.by_name", 0, 0)
    assert table["changed"] == len(ROWS)
    assert _rows(project, "select * from gold.by_name order by name") == ROWS
    assert project.phlo_json("status") == history
    project.phlo("try", "discard", tried["name"], "--yes")


def _deploys_and_goes_back(project: LiveProject) -> None:
    """``phlo deploy`` puts a tagged version live, runs are marked with it, and back again."""

    def git(*arguments: str) -> None:
        identity = ("-c", "user.name=t", "-c", "user.email=t@example.com")
        command = ["git", *identity, "-c", "commit.gpgsign=false", *arguments]
        subprocess.run(command, cwd=project.directory, check=True, capture_output=True)

    def rows() -> list[object]:
        project.phlo("run", "by_name", timeout=900)
        return [row["total"] for row in _rows(project, "select total from gold.by_name order by 1")]

    git("init", "--quiet")
    for tag, factor in (("v1", 1), ("v2", 3)):
        project.write(
            "domains/shared/transform/gold/by_name.sql",
            MODEL.replace("sum(value)", f"sum(value) * {factor}"),
        )
        git("add", "--all")
        git("commit", "--quiet", "--message", tag)
        git("tag", tag)
    git("checkout", "--quiet", "v1")

    project.phlo("deploy", "v2", "--yes", timeout=900)
    assert rows() == [30, 60]
    runs = project.phlo("logs", "--runs").stdout
    assert "on v2" in runs
    back = project.phlo("deploy", "--back", "--yes", timeout=900)
    assert "by_name  1 run" in back.stdout
    assert rows() == [10, 20]


def _query(project: LiveProject) -> None:
    """``phlo query`` reads tables and metrics the same way on every stack."""
    project.write("domains/shop/metrics/names.yml", METRICS)
    sql = "select name, events, total from gold.by_name order by name"
    assert project.phlo_json("query", sql)["rows"] == ROWS
    assert {"table_schema": "gold", "table_name": "by_name"} in project.phlo_json(
        "query", "--tables"
    )["rows"]
    metric = project.phlo_json("query", "select revenue from semantic.metrics")
    assert [int(row["revenue"]) for row in metric["rows"]] == [30]
    refused = project.phlo("query", "drop table gold.by_name", check=False)
    assert refused.returncode == 1 and "read-only" in refused.stderr


def _keeps_rejected_rows(project: LiveProject) -> None:
    """Good rows load and bad ones are kept, once however often the day is loaded."""
    project.write("domains/csv/ingest/orders.py", ORDERS)
    for _ in range(2):
        project.phlo("run", "dlt_orders", "--partition", "2025-01-15", timeout=300)
    loaded = project.phlo_json("query", "select id from raw.orders order by id")["rows"]
    assert loaded == [{"id": 1}, {"id": 4}]
    kept = project.phlo_json("query", "select reasons from raw.orders_rejected")["rows"]
    assert sorted(json.loads(row["reasons"])[0]["rule"] for row in kept) == [
        "has the wrong type",
        "is not one of 'paid', 'open'",
    ]


def test_a_puddle_needs_no_containers() -> None:
    with live_project("puddle", template="csv-batch", stack="puddle", services=False) as project:
        _build(project)
        _build(project)  # Loading a day again replaces it.
        assert _rows(project, "select * from gold.by_name order by name") == ROWS
        _try_a_change(project)
        _query(project)
        _keeps_rejected_rows(project)
        _deploys_and_goes_back(project)
        assert (project.phlo_dir / "ducklake" / "catalog.sqlite").is_file()
        assert not (project.phlo_dir / "docker-compose.yml").exists()


def _launch(api: str, query: dict[str, str], asset: str) -> str:
    """Launch an asset as the Observatory does: ask for the plan, then confirm it."""
    path, wanted = f"{api}/api/v1/assets/{asset}", {"mode": "latest"}
    plan = requests.get(
        f"{path}/materialization-estimate", params={**query, **wanted}, timeout=60
    ).json()
    launched = requests.post(
        f"{path}/run",
        params=query,
        json={
            **wanted,
            "dry_run": False,
            "confirmed": True,
            "plan_hash": plan["plan_hash"],
            "idempotency_key": str(uuid4()),
        },
        timeout=60,
    )
    assert launched.ok, launched.text
    result = launched.json()["result"]
    return result["run_ids"][0] if "run_ids" in result else result["run_id"]


def test_a_puddle_takes_an_observatory_without_containers() -> None:
    label = "puddle-observatory"
    with live_project(label, template="csv-batch", stack="puddle", services=False) as project:
        _build(project)
        try:
            # The API alone answers, without the page that usually comes with it.
            project.phlo("services", "add", "phlo-api", timeout=600)
            alone = requests.get(project.url("phlo-api", "/api/v1/environments"), timeout=30)
            assert alone.ok, alone.text
            project.phlo("services", "add", "observatory", timeout=600)
            running = {row["service"] for row in project.phlo_json("services", "status")}
            assert running == {"postgres", "phlo-api", "dbos-worker", "observatory"}
            page = requests.get(project.url("observatory", "/assets"), timeout=60)
            assert page.ok and "by_name" in page.text

            api = project.url("phlo-api")
            known = requests.get(f"{api}/api/v1/environments", timeout=30).json()
            query = {"env": known["default_environment"]}
            preview = requests.get(f"{api}/api/v1/assets/by_name/preview", params=query, timeout=60)
            assert len(preview.json()["rows"]) == len(ROWS)

            run = _launch(api, query, "by_name")
            wait_until(
                lambda: (
                    requests.get(f"{api}/api/v1/runs/{run}", params=query, timeout=30)
                    .json()["status"]
                    .lower()
                    == "success"
                ),
                describe="the launched run",
            )

            # A new password reaches PostgreSQL and everything that signs in to it.
            project.phlo("secrets", "rotate", "POSTGRES_PASSWORD", "--yes", timeout=300)
            incidents = requests.get(f"{api}/api/v1/incidents", params=query, timeout=30)
            assert incidents.ok, incidents.text
        finally:
            project.phlo("services", "stop", check=False)
        assert {row["state"] for row in project.phlo_json("services", "status")} == {"exited"}
        assert not (project.phlo_dir / "docker-compose.yml").exists()


def _count_in_a_notebook(project: LiveProject) -> str:
    """Run one Python cell as Observatory does, and return what it says."""
    empty = {"cells": [], "metadata": {}, "nbformat": 4, "nbformat_minor": 5}
    project.write("notebooks/sum.ipynb", json.dumps(empty))
    api = project.url("phlo-api")
    kernels = f"{api}/api/v1/notebooks/kernels"
    known = requests.get(f"{api}/api/v1/environments", timeout=30).json()
    query = {"env": known["default_environment"]}

    def kernel() -> dict[str, object]:
        [found] = requests.get(kernels, params=query, timeout=30).json()
        assert found["status"] == "idle", found
        return found

    started = requests.post(kernels, params=query, json={"path": "sum.ipynb"}, timeout=120)
    assert started.ok, started.text
    wait_until(kernel, describe="the notebook's kernel")
    runs = f"{kernels}/{started.json()['id']}/runs"
    cell = {"kind": "python", "source": "print(sum(range(10)))"}
    run = requests.post(runs, params=query, json=cell, timeout=60)
    assert run.ok, run.text

    def finished() -> dict[str, object]:
        seen = requests.get(f"{runs}/{run.json()['id']}", params=query, timeout=30).json()
        assert seen["status"] != "running", seen
        return seen

    done = wait_until(finished, describe="the cell")
    assert done["status"] == "ok", done
    return done["result"]["outputs"][0]["text"].strip()


def test_a_puddle_runs_only_added_tools_in_containers() -> None:
    def containers() -> list[str]:
        listed = subprocess.run(
            ["docker", "ps", "--filter", f"label=com.docker.compose.project={project.name}"]
            + ["--format", '{{.Label "com.docker.compose.service"}}'],
            check=True,
            capture_output=True,
            text=True,
        )
        return sorted(listed.stdout.split())

    def tables() -> list[str]:
        """What the tool sees in PostgreSQL, which is a process of this machine."""

        def ask() -> requests.Response:
            answer = requests.get(project.url("pgweb", "/api/objects"), timeout=30)
            assert answer.ok, answer.text
            return answer

        answer = wait_until(ask, describe="pgweb")
        return [table["name"] for table in answer.json()["phlo"]["table"]]

    with live_project(
        "puddle-tool", template="csv-batch", stack="puddle", services=False
    ) as project:
        try:
            project.phlo("services", "add", "phlo-api", timeout=600)
            assert containers() == []
            project.phlo("services", "add", "pgweb", timeout=600)
            running = {row["service"] for row in project.phlo_json("services", "status")}
            assert running == {"postgres", "phlo-api", "dbos-worker", "pgweb"}
            # The one called postgres only leads to the process.
            assert containers() == ["pgweb", "postgres"]
            seen = tables()

            project.phlo("secrets", "rotate", "POSTGRES_PASSWORD", "--yes", timeout=300)
            assert tables() == seen
            backup = project.phlo_json("backup", "create", timeout=600)["backup_id"]
            project.phlo("restore", backup, "--confirm", backup, timeout=600)
            assert tables() == seen

            # The API reaches the notebooks' container from outside of it. The kernels'
            # image is built from this checkout, as the released one can be older.
            project.phlo("services", "add", "notebooks", timeout=1800)
            build = ("--build", "--service", "phlo-notebook-kernels")
            project.phlo("services", "restart", *build, timeout=1800)
            assert _count_in_a_notebook(project) == "45"
            project.phlo("services", "remove", "notebooks", "--yes", timeout=300)
            project.phlo("services", "remove", "pgweb", "--yes", timeout=300)
            assert containers() == []
            assert not (project.phlo_dir / "docker-compose.yml").exists()
        finally:
            project.phlo("services", "stop", check=False)


def test_superset_charts_the_tables_of_a_puddle() -> None:
    """Superset asks the API, which hides from it what the project says."""

    def hide(config: dict[str, Any]) -> None:
        hidden = {"table": "gold.by_name", "users": ["superset"]}
        config["access_policies"] = [
            hidden | {"column_masks": {"total": "0"}, "row_filter": "name <> 'beta'"}
        ]

    with live_project(
        "puddle-charts", template="csv-batch", stack="puddle", configure=hide, services=False
    ) as project:
        try:
            _build(project)
            project.write("domains/shop/metrics/names.yml", METRICS)
            # The API runs already, and does not know Superset yet.
            project.phlo("services", "add", "phlo-api", timeout=600)
            project.phlo("services", "add", "superset", timeout=1800)
            superset = requests.Session()
            superset.headers["Referer"] = project.url("superset", "/")

            def ask(method: str, path: str, **asked: Any) -> requests.Response:
                url = project.url("superset", f"/api/v1/{path}")
                return superset.request(method, url, timeout=120, **asked)

            password = project.secret("SUPERSET_ADMIN_PASSWORD")
            person = {"username": "admin", "password": password, "provider": "db"}
            token = ask("POST", "security/login", json=person).json()["access_token"]
            superset.headers["Authorization"] = f"Bearer {token}"
            superset.headers["X-CSRFToken"] = ask("GET", "security/csrf_token/").json()["result"]
            (database,) = ask("GET", "database/").json()["result"]
            assert (database["database_name"], database["backend"]) == ("lake", "duckdb")

            def query(sql: str) -> requests.Response:
                asked = {"database_id": database["id"], "sql": sql, "runAsync": False}
                return ask("POST", "sqllab/execute/", json=asked)

            seen = query("select * from gold.by_name order by name")
            assert seen.ok, seen.text
            assert seen.json()["data"] == [
                row | {"total": 0} for row in ROWS if row["name"] != "beta"
            ]
            schemas = ask("GET", f"database/{database['id']}/schemas/").json()["result"]
            assert "gold" in schemas
            assert not query("delete from gold.by_name").ok
            (dataset,) = ask("GET", "dataset/").json()["result"]
            described = ask("GET", f"dataset/{dataset['id']}").json()["result"]
            assert "revenue" in {metric["metric_name"] for metric in described["metrics"]}
            assert _rows(project, "select * from gold.by_name order by name") == ROWS
        finally:
            project.phlo("services", "stop", check=False)


def test_a_puddle_serves_chosen_tables_over_rest() -> None:
    def publish(config: dict[str, Any]) -> None:
        table = {"table": "gold.by_name", "to": "postgres"}
        config["exports"] = {"tables": {"names": table}}
        hidden = {"table": "gold.by_name", "except_roles": ["admin"]}
        masks = {"column_masks": {"total": "0"}, "row_filter": "name <> 'beta'"}
        config["access_policies"] = [hidden | masks]

    with live_project(
        "puddle-rest", template="csv-batch", stack="puddle", configure=publish, services=False
    ) as project:
        try:
            _build(project)
            project.phlo("services", "add", "postgrest", timeout=600)
            project.phlo("run", "names", timeout=600)

            def served() -> list[dict[str, object]]:
                answer = requests.get(project.url("postgrest", "/names"), timeout=30)
                assert answer.ok, answer.text
                return answer.json()

            assert wait_until(served, describe="PostgREST to serve names") == [
                {"name": "alpha", "events": 1, "total": 0}
            ]
            described = requests.get(project.url("postgrest", "/"), timeout=30).json()
            assert sorted(described["paths"]) == ["/", "/names"]
        finally:
            project.phlo("services", "stop", check=False)


@pytest.fixture(scope="module")
def pond() -> Iterator[LiveProject]:
    with live_project("pond", template="csv-batch", stack="pond", dev=True) as project:
        # The workspace has every package installed; these are a pond's own services.
        project.start("seaweedfs", "dbos-worker", "phlo-api", build=True, ready_timeout=900)
        _build(project)
        yield project


def test_a_pond_is_read_from_this_machine_and_through_the_api(pond: LiveProject) -> None:
    sql = "select * from gold.by_name order by name"
    assert _rows(pond, sql) == ROWS

    api = pond.url("phlo-api")
    environments = requests.get(f"{api}/api/v1/environments", timeout=30).json()
    query = {"env": environments["default_environment"]}
    session = requests.post(f"{api}/api/v1/queries", params=query, json={"sql": sql}, timeout=30)
    path = f"{api}/api/v1/queries/{session.json()['id']}"

    def finished() -> dict:
        found = requests.get(path, params=query, timeout=30).json()
        return found if found["status"] in {"completed", "failed", "cancelled"} else {}

    assert wait_until(finished, describe="the query")["result"]["rows"] == ROWS
    preview = requests.get(f"{api}/api/v1/assets/by_name/preview", params=query, timeout=60)
    assert len(preview.json()["rows"]) == len(ROWS)


def test_a_pond_is_queried_from_the_command_line(pond: LiveProject) -> None:
    _query(pond)


def test_a_pond_keeps_its_lake_in_postgres_and_seaweedfs(pond: LiveProject) -> None:
    tables = pond.psql("select table_name from ducklake.ducklake_table order by 1")
    assert tables.split() == ["by_name", "events"]
    # Rows this few stay in the catalogue until they are flushed to files.
    pond.phlo("duckdb", "query", "CALL ducklake_flush_inlined_data('lake')")
    store = fs.S3FileSystem(
        endpoint_override=f"127.0.0.1:{pond.host_port('seaweedfs', 8333)}",
        scheme="http",
        access_key=pond.setting("SEAWEEDFS_ACCESS_KEY", "phloadmin"),
        secret_key=pond.secret("SEAWEEDFS_SECRET_KEY"),
        region="us-east-1",
    )
    files = store.get_file_info(fs.FileSelector("lake/ducklake", recursive=True))
    assert any(info.path.endswith(".parquet") for info in files)
    assert not (pond.phlo_dir / "ducklake").exists()


def test_a_model_change_can_be_tried_on_a_pond(pond: LiveProject) -> None:
    _try_a_change(pond)


def test_a_ponds_worker_is_running(pond: LiveProject) -> None:
    assert "Worker: running" in pond.phlo("status").stdout


def test_a_pond_keeps_rejected_rows(pond: LiveProject) -> None:
    _keeps_rejected_rows(pond)

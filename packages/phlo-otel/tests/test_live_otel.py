"""Live test: pipeline telemetry reaches ClickStack with no setup.

Creates a fresh project, adds ClickStack the way a user would, and runs the
template pipeline. Logs, traces and metrics from the run must be in
ClickStack without the project naming an endpoint, a key or an exporter.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
import requests
from phlo_testing.live import LiveProject, live_project, wait_until

if TYPE_CHECKING:
    from collections.abc import Iterator

pytestmark = [pytest.mark.integration, pytest.mark.live]


@pytest.fixture(scope="module")
def project() -> Iterator[LiveProject]:
    with live_project(
        "otel", template="csv-batch", dev=True, packages=["phlo-clickstack"]
    ) as project:
        project.add("clickstack")
        project.start(ready_timeout=900)
        project.phlo("run", "--select", "*", timeout=900)
        yield project


def _count(project: LiveProject, table: str, where: str = "1") -> int:
    sql = f"select count() from default.{table} where {where}"
    return int(project.phlo("clickstack", "query", sql).stdout.strip().splitlines()[-1])


def _arrived(project: LiveProject, table: str, where: str = "1") -> int:
    return wait_until(
        lambda: _count(project, table, where),
        timeout=90,
        describe=f"telemetry in {table}",
    )


def test_run_traces_reach_clickstack(project: LiveProject) -> None:
    assert _arrived(project, "otel_traces", "SpanName = 'ingestion.raw.events'")


def test_a_run_is_one_trace_from_its_start_to_its_end(project: LiveProject) -> None:
    assert _arrived(project, "otel_traces", "SpanName LIKE 'run %' AND ParentSpanId = ''")
    run = "SELECT TraceId FROM default.otel_traces WHERE SpanName LIKE 'run %'"
    load = f"SpanName = 'ingestion.raw.events' AND TraceId IN ({run})"
    assert _count(project, "otel_traces", load) == 1
    ended = f"Body LIKE 'dlt_events%finished in % rows' AND TraceId IN ({run})"
    assert _arrived(project, "otel_logs", ended)


def test_run_logs_reach_clickstack_with_their_trace(project: LiveProject) -> None:
    assert _arrived(project, "otel_logs", "ServiceName LIKE 'dagster%'")
    assert _arrived(project, "otel_logs", "TraceId != ''")


def test_metrics_reach_clickstack(project: LiveProject) -> None:
    assert _arrived(project, "otel_metrics_sum") + _arrived(project, "otel_metrics_gauge")


def test_the_project_declares_no_telemetry_settings(project: LiveProject) -> None:
    config = (project.directory / "phlo.yaml").read_text(encoding="utf-8")
    assert "OTEL_" not in config and "INGESTION" not in config
    key = project.secret("CLICKSTACK_INGESTION_API_KEY")
    assert len(key) >= 16


def test_the_api_serves_the_run_trace_from_clickstack(project: LiveProject) -> None:
    _arrived(project, "otel_traces", "SpanName = 'ingestion.raw.events'")
    response = requests.get(
        project.url("phlo-api", "/api/v1/observability/traces"),
        # The newest spans can all belong to other services; ask for the run's span.
        params={"span_name": "ingestion.raw.events", "limit": 50},
        timeout=30,
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    spans = payload["items"] if isinstance(payload, dict) else payload
    assert any(span.get("span_name") == "ingestion.raw.events" for span in spans), spans[:3]


def _api(project: LiveProject, path: str, **params: object) -> requests.Response:
    return requests.get(project.url("phlo-api", path), params=params, timeout=30)


def test_the_api_reads_the_run_logs_from_clickstack(project: LiveProject) -> None:
    """ClickStack is the project's only log store, so the API needs no store named."""
    _arrived(project, "otel_logs", "ServiceName LIKE 'dagster%'")

    connection = _api(project, "/api/v1/logs/connection")
    assert connection.status_code == 200, connection.text
    assert connection.json()["connected"] is True
    assert connection.json()["store"] == "clickstack"

    asset_logs = _api(project, "/api/v1/logs/assets/dlt_events", limit=50)
    assert asset_logs.status_code == 200, asset_logs.text
    entries = asset_logs.json()["entries"]
    assert entries, "no log entries for the ingestion asset"
    run_ids = {entry["metadata"].get("run_id") for entry in entries} - {None}
    assert run_ids, entries[:2]

    run_logs = _api(project, f"/api/v1/logs/runs/{sorted(run_ids)[0]}", limit=50)
    assert run_logs.status_code == 200, run_logs.text
    assert all(
        entry["metadata"].get("run_id") in run_ids or sorted(run_ids)[0] in entry["message"]
        for entry in run_logs.json()["entries"]
    )
    assert run_logs.json()["entries"]


def test_monitoring_links_point_at_clickstack_only(project: LiveProject) -> None:
    """Other monitoring packages are installed here but were never added to the project."""
    dashboards = _api(project, "/api/v1/observability/dashboards")
    assert dashboards.status_code == 200, dashboards.text
    assert [link["title"] for link in dashboards.json()] == ["ClickStack"]

    logs_link = _api(project, "/api/v1/observability/links/logs", service="dagster").json()["url"]
    assert logs_link.endswith("?service=dagster")
    assert logs_link.startswith(dashboards.json()[0]["url"])

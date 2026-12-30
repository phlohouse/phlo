"""Live test: lineage is captured in a fresh lakehouse with no lineage settings.

Adds the package to a new project, runs the template pipeline and reads the
captured lineage back with ``phlo lineage`` on the host. The lineage store
is the project's own PostgreSQL, found without any ``LINEAGE_DB_URL``.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
from phlo_testing.live import LiveProject, live_project

if TYPE_CHECKING:
    from collections.abc import Iterator

pytestmark = [pytest.mark.integration, pytest.mark.live]


@pytest.fixture(scope="module")
def project() -> Iterator[LiveProject]:
    with live_project(
        "lineage", template="csv-batch", dev=True, packages=["phlo-lineage"]
    ) as project:
        project.start(ready_timeout=900)
        project.phlo("run", "--select", "*", timeout=900)
        yield project


def test_pipeline_run_records_lineage_edges(project: LiveProject) -> None:
    edges = project.psql("select source_asset, target_asset from phlo.asset_lineage_edges")
    assert "raw.events" in edges, edges


def test_lineage_show_reads_the_project_store_from_the_host(project: LiveProject) -> None:
    shown = project.phlo("lineage", "inspect", "raw.events").stdout
    assert "raw.events" in shown
    assert "upstream" in shown


def test_lineage_status_counts_the_captured_assets(project: LiveProject) -> None:
    status = project.phlo("lineage", "status").stdout
    assert "Total Dependencies: 2" in status, status


def test_lineage_export_writes_the_graph(project: LiveProject) -> None:
    project.phlo("lineage", "export", "raw.events", "--format", "json", "--output", "lineage.json")
    graph = json.loads((project.directory / "lineage.json").read_text(encoding="utf-8"))
    assert "raw.events" in json.dumps(graph)

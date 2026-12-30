"""Live test: the template pipeline lands in ClickHouse from a fresh lakehouse.

Creates a fresh project, selects ClickHouse as the table store and query
engine in ``phlo.yaml``, adds the package the way a user would, and runs
the template pipeline. The rows must be queryable with ``phlo clickhouse``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest
from phlo_testing.live import LiveProject, live_project

if TYPE_CHECKING:
    from collections.abc import Iterator

pytestmark = [pytest.mark.integration, pytest.mark.live]


def _select_clickhouse(config: dict[str, Any]) -> None:
    defaults = config.setdefault("capabilities", {}).setdefault("defaults", {})
    defaults.update({"table_store": "clickhouse", "query_engine": "clickhouse"})


@pytest.fixture(scope="module")
def project() -> Iterator[LiveProject]:
    with live_project(
        "clickhouse",
        template="csv-batch",
        dev=True,
        configure=_select_clickhouse,
        packages=["phlo-clickhouse"],
    ) as project:
        project.add("clickhouse")
        project.start(ready_timeout=900)
        project.phlo("run", "--select", "*", timeout=900)
        yield project


def _query(project: LiveProject, sql: str) -> list[str]:
    return project.phlo("clickhouse", "query", sql).stdout.strip().splitlines()


def test_setup_creates_the_layer_databases(project: LiveProject) -> None:
    assert {"raw", "staging", "curated", "marts"} <= set(_query(project, "show databases"))


def test_ingested_rows_are_in_clickhouse(project: LiveProject) -> None:
    assert _query(project, "select count() from raw.events") == ["2"]
    engine = _query(
        project, "select engine from system.tables where database = 'raw' and name = 'events'"
    )
    assert engine and engine[0].endswith("MergeTree")


def test_a_second_run_does_not_duplicate_rows(project: LiveProject) -> None:
    project.phlo("run", "--select", "*", timeout=900)
    assert _query(project, "select count() from raw.events") == ["2"]


def test_status_reports_the_running_server(project: LiveProject) -> None:
    assert project.phlo("clickhouse", "status").returncode == 0

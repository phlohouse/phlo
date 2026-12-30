"""Live test: a lakehouse that stores its tables as Delta.

Creates a fresh project, selects Delta as the table store and proves that
ingested data is written as a Delta table and can be queried through the
query engine with no registration step by the user.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest
from phlo_testing.live import LiveProject, live_project

if TYPE_CHECKING:
    from collections.abc import Iterator

pytestmark = [pytest.mark.integration, pytest.mark.live]


def _store_tables_as_delta(config: dict[str, Any]) -> None:
    config.setdefault("capabilities", {}).setdefault("defaults", {})["table_store"] = "delta"


@pytest.fixture(scope="module")
def project() -> Iterator[LiveProject]:
    with live_project(
        "delta",
        template="csv-batch",
        dev=True,
        configure=_store_tables_as_delta,
        packages=["phlo-delta"],
    ) as project:
        project.start(ready_timeout=900)
        project.phlo("run", "--select", "*", timeout=900)
        yield project


def _query(project: LiveProject, sql: str) -> str:
    result = project.phlo("trino", "--", "--execute", sql)
    return result.stdout.strip().strip('"')


def test_ingested_table_is_queryable_without_registration(project: LiveProject) -> None:
    assert _query(project, "select count(*) from delta.raw.events") == "2"


def test_table_is_stored_in_delta_format(project: LiveProject) -> None:
    properties = _query(project, 'select count(*) from delta.raw."events$history"')
    assert int(properties) >= 1


def test_a_second_run_keeps_the_table_queryable(project: LiveProject) -> None:
    project.phlo("run", "--select", "*", timeout=900)
    assert int(_query(project, "select count(*) from delta.raw.events")) >= 2

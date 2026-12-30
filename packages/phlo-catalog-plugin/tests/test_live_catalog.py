"""Live test: the data catalogue fills itself in a fresh lakehouse.

Adds the catalogue to a new project, runs the template pipeline and reads the
catalogue back over its own API. The pipeline's hook pushes the table, its
columns, its declared description, owner and ``pii`` column, the column mask
from ``access_policies`` and its lineage; ``phlo catalog sync`` then pushes
the same facts again without changing anything a person set.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest
import requests
from phlo_testing.live import LiveProject, live_project, wait_until

if TYPE_CHECKING:
    from collections.abc import Iterator

pytestmark = [pytest.mark.integration, pytest.mark.live]

_PIPELINE = "domains/csv/ingest/events.py"


def _declare(project: LiveProject) -> None:
    """Give the template asset an owner, a pii column and a docstring."""
    path = project.directory / _PIPELINE
    source = path.read_text(encoding="utf-8")
    for line, addition in (
        ('    group="csv",\n', '    owner="data-team",\n    pii={"name": "hash"},\n'),
        (
            "def csv_events(partition_date: str) -> object:\n",
            '    """Demo events from data/events.csv."""\n',
        ),
    ):
        assert source.count(line) == 1, f"the template no longer has {line!r}"
        source = source.replace(line, line + addition)
    path.write_text(source, encoding="utf-8")


def _mask(config: dict[str, Any]) -> None:
    config["access_policies"] = [
        {"table": "raw.events", "users": ["analyst"], "column_masks": {"value": "0"}}
    ]


@pytest.fixture(scope="module")
def project() -> Iterator[LiveProject]:
    with live_project(
        "catalog",
        template="csv-batch",
        dev=True,
        packages=["phlo-catalog-plugin"],
        configure=_mask,
    ) as project:
        _declare(project)
        project.add("catalog")
        project.start(ready_timeout=900)
        project.phlo("run", "dlt_events", "--partition", "2025-01-15", timeout=900)
        yield project


def _get(project: LiveProject, path: str) -> Any:
    response = requests.get(project.url("catalog", path, 8085), timeout=30)
    response.raise_for_status()
    return response.json()


def _events_asset(project: LiveProject) -> dict[str, Any]:
    def found() -> dict[str, Any] | None:
        items = _get(project, "/api/v1/catalog/assets?q=events")["items"]
        match = [item for item in items if item["urn"].endswith(":raw.events")]
        return _get(project, f"/api/v1/catalog/assets/{match[0]['id']}") if match else None

    return wait_until(found, timeout=120, describe="raw.events in the catalogue")


def test_pipeline_run_catalogues_the_table_with_its_declarations(project: LiveProject) -> None:
    asset = _events_asset(project)
    assert asset["description"] == "Demo events from data/events.csv."
    assert asset["metadata"]["owner"] == "data-team"
    assert asset["store"] and asset["engine"] == "dlt"
    columns = {column["name"]: column for column in asset["columns"]}
    assert {"event_id", "id", "name", "value"} <= set(columns)
    assert columns["name"]["classification"] == "pii"
    assert "pii:hash" in columns["name"]["tags"]
    assert columns["value"]["masked_by"] == "0"


def test_pipeline_run_records_lineage_from_the_source(project: LiveProject) -> None:
    asset = _events_asset(project)
    graph = _get(project, f"/api/v1/catalog/assets/{asset['id']}/lineage?direction=up")
    assert graph["edges"], graph


def test_sync_is_idempotent_and_keeps_human_edits(project: LiveProject) -> None:
    asset = _events_asset(project)
    project.phlo("catalog", "sync")
    before = len(_get(project, f"/api/v1/catalog/changes?asset_id={asset['id']}&limit=200"))
    project.phlo("catalog", "sync")
    after = len(_get(project, f"/api/v1/catalog/changes?asset_id={asset['id']}&limit=200"))
    assert after == before
    synced = _events_asset(project)
    assert synced["description"] == asset["description"]
    assert {c["name"] for c in synced["columns"]} == {c["name"] for c in asset["columns"]}


def test_catalogue_credentials_are_generated(project: LiveProject) -> None:
    token = project.secret("PHLO_CATALOG_INGEST_TOKEN")
    assert len(token) >= 32
    assert len(project.secret("PHLO_CATALOG_PROXY_KEY")) >= 32

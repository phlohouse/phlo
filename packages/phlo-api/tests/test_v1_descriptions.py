"""Say what tables, columns and metrics are over HTTP."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from phlo.changes import live, records
from phlo.descriptions import read_descriptions
from phlo.hostjobs import store
from phlo.semantic.definitions import load_semantic_layer
from security_test_support import authenticated_client
from test_v1_changes import FILE, MODEL, _helper, root  # noqa: F401  # reason: a fixture

from phlo_api.api import v1_assets, v1_descriptions

_ASSET_NODES = v1_assets._asset_nodes

TABLE = "customer360.customer_dimension"
SHOP = """\
semantic_models:
  - name: customers
    table: customer360.customer_dimension
    measures:
      - {name: people, agg: count}
metrics:
  - {name: people, type: simple, measure: people}
"""


@pytest.fixture
def host(root: Path, monkeypatch: pytest.MonkeyPatch) -> Path:  # noqa: F811  # reason: the fixture
    """A project whose host does at once what it is asked to."""
    _helper(root)
    [node] = asyncio.run(v1_assets._asset_nodes(None, "dev"))  # ty: ignore[invalid-argument-type]  # reason: the stand-in needs no request
    table = {"__typename": "TextMetadataEntry", "label": "target_table", "text": TABLE}
    node["metadataEntries"].append(table)

    async def nodes(location: str) -> list[dict[str, Any]]:
        return [node]

    monkeypatch.setattr(v1_assets, "_asset_nodes", _ASSET_NODES)
    monkeypatch.setattr(v1_assets, "_read_asset_nodes", nodes)

    async def finished(job_id: str, **_: str) -> store.Job:
        [(name, request)] = store.requests(root)
        assert request is not None
        store.discard(root, name)
        change = records.get(root, request.details["change"])
        assert change is not None
        live.put_live(root, change, by="host")
        job = store.Job.model_validate({**request.model_dump(), "id": job_id, "state": "done"})
        store.keep(root, job)
        return job

    monkeypatch.setattr(v1_descriptions, "finished_on_host", finished)
    return root


def _say(client: TestClient, **said: object):
    return client.post("/api/v1/descriptions?env=dev", json={"asset_id": MODEL, **said})


def test_a_description_is_live_at_once(host: Path) -> None:
    client = authenticated_client("admin")
    saved = _say(client, description="One row per customer.")
    assert saved.status_code == 200, saved.text
    assert saved.json()["state"] == "live"
    (said,) = read_descriptions(host).values()
    assert said.description == "One row per customer."

    # The table shows it, and nothing was there to build.
    table = client.get(f"/api/v1/assets/{MODEL}?env=dev").json()
    assert table["description"] == "One row per customer."
    change = client.get(f"/api/v1/changes/{saved.json()['change']}?env=dev").json()
    assert (change["builds"], change["new_model"]) == (False, False)
    assert client.post(f"/api/v1/changes/{change['id']}/try?env=dev").status_code == 409

    assert _say(client, description="One row per customer.").status_code == 422
    assert _say(client, columns={"gone": "?"}).status_code == 422
    assert _say(client).status_code == 422
    assert _say(client, description="Two\nlines are \u0000 fine").status_code in (200, 422)


def test_a_description_waits_where_changes_are_reviewed(host: Path) -> None:
    (host / "phlo.yaml").write_text("name: shop\nchanges: {review: required}\n")
    saved = _say(authenticated_client("admin"), description="One row per customer.").json()
    assert saved["state"] == "waits_for_review"
    assert read_descriptions(host) == {}
    refused = _say(authenticated_client("viewer"), description="Mine.")
    assert refused.status_code == 403


def test_metrics_get_words_and_new_ones_wait(host: Path) -> None:
    (host / "semantic").mkdir()
    (host / "semantic/shop.yml").write_text(SHOP)
    client = authenticated_client("admin")
    items = [{"part": "measure", "model": "customers", "name": "people", "description": "Rows."}]
    saved = client.post("/api/v1/semantic/descriptions?env=dev", json={"items": items})
    assert saved.status_code == 200, saved.text
    layer = load_semantic_layer(host)
    assert layer is not None
    assert layer.models[0].measures[0].description == "Rows."

    new = {
        "asset_id": MODEL,
        "measures": [{"name": "cities", "agg": "count_distinct", "expr": "city"}],
        "metrics": [{"name": "cities", "type": "simple", "measure": "cities"}],
    }
    url = "/api/v1/semantic/metrics?env=dev"
    change = client.post(url, json=new)
    assert change.status_code == 201, change.text
    (file,) = change.json()["contents"]
    assert file["path"] == "semantic/shop.yml"
    assert "cities" in file["content"]
    assert "cities" not in (host / "semantic/shop.yml").read_text()
    wrong = client.post(url, json={**new, "metrics": [{"name": "Not a name"}]})
    assert wrong.status_code == 422


def test_a_change_can_have_several_models(host: Path) -> None:
    client = authenticated_client("operator")
    twice = {"model": MODEL, "sql": "select 2", "also": [{"model": MODEL, "sql": "select 3"}]}
    refused = client.post("/api/v1/changes?env=dev", json=twice)
    assert refused.status_code == 422
    assert "once" in json.dumps(refused.json())
    assert (host / FILE).exists()

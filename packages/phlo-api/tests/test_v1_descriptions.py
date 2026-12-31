"""Say what tables, columns and metrics are over HTTP."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from phlo.asks import AskStore
from phlo.changes import live, records
from phlo.descriptions import project_jobs, read_descriptions
from phlo.home_graphs import chosen_graphs
from phlo.hostjobs import store
from phlo.semantic.definitions import load_semantic_layer
from security_test_support import authenticated_client
from test_v1_changes import FILE, MODEL, _helper, root  # noqa: F401  # reason: a fixture

from phlo_api.api import v1_assets, v1_descriptions, v1_jobs
from phlo_api.api.v1_home import _revision as home_graphs_revision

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
    schema = {"columns": [{"name": "id", "type": "BIGINT", "description": None}]}
    node["metadataEntries"] += [table, {"label": "columns", "schema": schema}]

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


def test_an_owner_is_named_where_the_table_shows(host: Path) -> None:
    client = authenticated_client("admin")
    detail = f"/api/v1/assets/{MODEL}?env=dev"
    [node] = asyncio.run(v1_assets._read_asset_nodes("phlo"))
    node["metadataEntries"].append({"label": "owner", "text": "sales"})
    v1_assets.forget_assets()
    in_code = _say(client, owner="")
    assert in_code.status_code == 422
    assert "where the table is defined" in in_code.text

    saved = _say(client, owner=" finance ")
    assert saved.status_code == 200, saved.text
    assert saved.json()["state"] == "live"
    assert client.get(detail).json()["owner"] == "finance"
    change = client.get(f"/api/v1/changes/{saved.json()['change']}?env=dev").json()
    assert (change["builds"], change["note"]) == (False, f"Owner of {MODEL}: finance")

    # Taken off again, the code says who it is.
    assert _say(client, owner="").status_code == 200
    assert client.get(detail).json()["owner"] == "sales"
    assert _say(authenticated_client("viewer"), owner="mine").status_code == 403


def test_a_domain_is_said_where_the_table_shows(host: Path) -> None:
    client = authenticated_client("admin")
    detail = f"/api/v1/assets/{MODEL}?env=dev"
    [node] = asyncio.run(v1_assets._read_asset_nodes("phlo"))
    node["groupName"] = "gold"
    v1_assets.forget_assets()
    assert client.get(detail).json()["domain"] is None
    assert "has no domain" in _say(client, domain="").text
    node["groupName"] = "customer_care"
    v1_assets.forget_assets()
    assert client.get(detail).json()["domain"] == "Customer care"
    assert "Nobody set the domain" in _say(client, domain="").text
    assert _say(client, domain="No domain").status_code == 422

    saved = _say(client, domain=" Health ")
    assert saved.status_code == 200, saved.text
    table = client.get(detail).json()
    assert (table["domain"], table["domain_said"]) == ("Health", True)
    change = client.get(f"/api/v1/changes/{saved.json()['change']}?env=dev").json()
    assert (change["builds"], change["note"]) == (False, f"Domain of {MODEL}: Health")
    # A search for the domain finds it, and says it.
    [found] = client.get("/api/v1/search?env=dev&kind=asset&q=health").json()["items"]
    assert (found["id"], found["domain"]) == (MODEL, "Health")

    assert _say(client, domain="").status_code == 200
    assert client.get(detail).json()["domain"] == "Customer care"
    assert _say(authenticated_client("viewer"), domain="Mine").status_code == 403


def test_when_a_table_is_late_is_set_where_it_shows(
    host: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = authenticated_client("admin")

    def limit() -> tuple[float | None, str | None]:
        table = client.get(f"/api/v1/assets/{MODEL}?env=dev").json()
        return table["freshness_sla_seconds"], table["freshness_from"]

    assert limit() == (None, None)
    assert "has no limit" in _say(client, freshness_hours=0).text
    [node] = asyncio.run(v1_assets._read_asset_nodes("phlo"))
    node["metadataEntries"].append({"label": "sla", "jsonString": '{"freshness_hours": 6}'})
    v1_assets.forget_assets()
    assert limit() == (6 * 3600, "code")
    assert "not set here" in _say(client, freshness_hours=0).text

    # It wins over the code.
    saved = _say(client, freshness_hours=26)
    assert saved.status_code == 200, saved.text
    assert limit() == (26 * 3600, "descriptions")
    change = client.get(f"/api/v1/changes/{saved.json()['change']}?env=dev").json()
    assert (change["builds"], change["note"]) == (False, f"When {MODEL} is late: after 26 hours")

    assert _say(client, freshness_hours=0).status_code == 200
    assert limit()[1] != "descriptions"
    for wrong in (-1, 1.5, "6", 100_000):
        assert _say(client, freshness_hours=wrong).status_code == 422
    assert _say(authenticated_client("viewer"), freshness_hours=1).status_code == 403


def test_a_description_waits_where_changes_are_reviewed(host: Path) -> None:
    (host / "phlo.yaml").write_text("name: shop\nchanges: {review: required}\n")
    saved = _say(authenticated_client("admin"), description="One row per customer.").json()
    assert saved["state"] == "waits_for_review"
    assert read_descriptions(host) == {}
    refused = _say(authenticated_client("viewer"), description="Mine.")
    assert refused.status_code == 403


JOB = "schedule_0_6_*_*_*"


@pytest.fixture
def job(host: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    """The address of a job that phlo made from a schedule."""
    repository = {
        "name": "phlo",
        "location": {"name": "phlo"},
        "pipelines": [{"name": JOB, "phlo_name": "orders, every day at 06:00"}],
    }

    async def data(*_: object) -> tuple[object, list[dict[str, Any]], dict[Any, Any]]:
        return None, [repository], {}

    monkeypatch.setattr(v1_jobs, "_job_data", data)
    return f"/api/v1/jobs/{JOB}"


def test_a_job_gets_a_name_that_people_know(host: Path, job: str) -> None:
    client = authenticated_client("admin")
    where = f"{job}/description?env=dev"
    assert client.get(f"{job}?env=dev").json()["name"] == "orders, every day at 06:00"

    saved = client.post(where, json={"name": " Nightly load ", "description": "Loads it."})
    assert (saved.status_code, saved.json()["state"]) == (200, "live"), saved.text
    now = client.get(f"{job}?env=dev").json()
    assert (now["id"], now["name"], now["named"]) == (JOB, "Nightly load", True)
    assert (now["description"], now["described"]) == ("Loads it.", True)
    change = client.get(f"/api/v1/changes/{saved.json()['change']}?env=dev").json()
    assert (change["builds"], change["note"]) == (
        False,
        "Name a job: Nightly load (it was orders, every day at 06:00)",
    )

    # Taken off again, phlo's own name is back and what someone wrote stays.
    assert client.post(where, json={"name": ""}).status_code == 200
    now = client.get(f"{job}?env=dev").json()
    assert (now["name"], now["description"]) == ("orders, every day at 06:00", "Loads it.")
    assert client.post(where, json={"name": ""}).status_code == 422
    assert client.post(where, json={}).status_code == 422
    assert client.post(where, json={"name": "x" * 121}).status_code == 422


def test_naming_a_job_needs_the_job_and_the_right_to_write(host: Path, job: str) -> None:
    gone = authenticated_client("admin").post(
        "/api/v1/jobs/gone/description?env=dev", json={"name": "Any"}
    )
    assert gone.status_code == 404
    viewer = authenticated_client("viewer")
    assert viewer.post(f"{job}/description?env=dev", json={"name": "Mine"}).status_code == 403
    assert project_jobs(host) == {}


def test_metrics_get_words_and_new_ones_wait(host: Path) -> None:
    (host / "domains/shop/metrics").mkdir(parents=True, exist_ok=True)
    (host / "domains/shop/metrics/shop.yml").write_text(SHOP)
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
    assert file["path"] == "domains/shop/metrics/shop.yml"
    assert "cities" in file["content"]
    assert "cities" not in (host / "domains/shop/metrics/shop.yml").read_text()
    wrong = client.post(url, json={**new, "metrics": [{"name": "Not a name"}]})
    assert wrong.status_code == 422


def test_the_graphs_on_home_are_chosen_for_everyone(host: Path) -> None:
    (host / "domains/shop/metrics").mkdir(parents=True, exist_ok=True)
    (host / "domains/shop/metrics/shop.yml").write_text(SHOP)
    client = authenticated_client("admin")
    url = "/api/v1/home/graphs?env=dev"
    nothing = home_graphs_revision("")
    refused = client.post(url, json={"graphs": [{"metric": "gone"}], "revision": nothing})
    assert refused.status_code == 422 and "no metric called gone" in refused.text

    saved = client.post(url, json={"graphs": [{"metric": "people"}], "revision": nothing})
    assert saved.status_code == 200, saved.text
    assert saved.json()["state"] == "live"
    text = (host / "observatory/home.yml").read_text()
    assert text == "graphs:\n- metric: people\n"
    change = client.get(f"/api/v1/changes/{saved.json()['change']}?env=dev").json()
    assert (change["builds"], change["note"]) == (False, "Choose the graphs on Home")

    # Someone who still sees the page from before does not undo it.
    late = client.post(url, json={"graphs": [], "revision": nothing})
    assert late.status_code == 409
    back = client.post(url, json={"graphs": None, "revision": home_graphs_revision(text)})
    assert back.status_code == 200, back.text
    assert chosen_graphs(host) is None


def test_a_change_can_have_several_models(host: Path) -> None:
    client = authenticated_client("operator")
    twice = {"model": MODEL, "sql": "select 2", "also": [{"model": MODEL, "sql": "select 3"}]}
    refused = client.post("/api/v1/changes?env=dev", json=twice)
    assert refused.status_code == 422
    assert "once" in json.dumps(refused.json())
    assert (host / FILE).exists()


def _drafts(project: Path) -> str:
    """A chat that offers words for a table and a column, written for what they say now."""
    now = authenticated_client("admin").get(f"/api/v1/assets/{MODEL}?env=dev").json()
    column = now["columns"][0]
    table = {
        "asset_id": MODEL,
        "table": TABLE,
        "description": {
            "text": "One row per customer.",
            "unsure": "",
            "before": now["description"],
        },
        "columns": [
            {
                "name": column["name"],
                "text": "Its number.",
                "unsure": "",
                "before": column["description"],
            }
        ],
    }
    offer = {"kind": "descriptions", "why": "", "tables": [table]}
    asks = AskStore(project)
    ask = asks.begin(
        env="dev",
        kind="chat",
        person="test:admin",
        role=None,
        chat="c1",
        given={"text": "Describe everything"},
        provider="own",
        model="words",
    )
    kept = offer | {"dismissed": False, "change": None, "job": None}
    asks.end(ask, "done", said="Here.", result={"offers": [kept]})
    return f"/api/v1/assistant/asks/{ask}/offers/0/do?env=dev"


def _own(text: str, column: str | None = None) -> dict[str, object]:
    return {"asset_id": MODEL, "column": column, "text": text}


def test_the_drafts_of_the_chat_are_saved_as_someone_left_them(host: Path) -> None:
    client = authenticated_client("admin")
    do = _drafts(host)
    nowhere = client.post(do, json={"words": [_own("x", "nowhere")]})
    assert nowhere.status_code == 422
    none = client.post(do, json={"words": [_own(""), _own("", "id")]})
    assert none.status_code == 422
    assert "nothing to save" in none.text

    done = client.post(do, json={"words": [_own("My words."), _own("", "id")]})
    assert done.status_code == 202, done.text
    (offer,) = done.json()["result"]["offers"]
    assert offer["change"] and offer["job"]
    # The page shows what was saved.
    assert offer["tables"][0]["description"]["text"] == "My words."
    assert offer["tables"][0]["columns"] == []
    change = records.get(host, offer["change"])
    assert change is not None
    live.put_live(host, change, by="host")
    (said,) = read_descriptions(host).values()
    assert (said.description, dict(said.columns)) == ("My words.", {})


def test_what_a_person_says_replaces_what_phlo_made_up(host: Path) -> None:
    [node] = asyncio.run(v1_assets._read_asset_nodes("phlo"))
    node["tags"] = [{"key": "phlo/description", "value": "generated"}]
    client = authenticated_client("admin")
    assert _say(client, columns={"id": "Its number."}).status_code == 200
    [still] = v1_assets.with_descriptions([node])
    assert still["tags"] == node["tags"]
    assert _say(client, description="One row per customer.").status_code == 200
    [now] = v1_assets.with_descriptions([node])
    assert now["tags"] == []


def test_a_draft_does_not_write_over_what_someone_said_since(host: Path) -> None:
    client = authenticated_client("admin")
    do = _drafts(host)
    assert _say(client, description="Someone's words.").status_code == 200
    refused = client.post(do, json={})
    assert refused.status_code == 409
    assert f"Someone described {TABLE} in the meantime" in refused.text
    left_out = client.post(do, json={"words": [_own("")]})
    assert left_out.status_code == 202, left_out.text


def test_drafts_wait_where_changes_are_reviewed_and_need_the_right_to_write(host: Path) -> None:
    (host / "phlo.yaml").write_text("name: shop\nchanges:\n  review: required\n")
    done = authenticated_client("admin").post(_drafts(host), json={})
    assert done.status_code == 202, done.text
    (offer,) = done.json()["result"]["offers"]
    assert offer["change"] and offer["job"] is None
    viewer = authenticated_client("viewer")
    assert viewer.post(_drafts(host), json={}).status_code in {403, 404}


def _turn(client: TestClient, off: bool, **about: object):
    return client.post("/api/v1/turned-off?env=dev", json={"turned_off": off, **about})


def test_a_table_is_turned_off_and_on_where_it_shows(host: Path) -> None:
    client = authenticated_client("admin")
    detail = f"/api/v1/assets/{MODEL}?env=dev"
    assert client.get(detail).json()["turned_off"] is False
    saved = _turn(client, True, asset_ids=[MODEL])
    assert saved.status_code == 200, saved.text
    assert saved.json()["state"] == "live"
    assert client.get(detail).json()["turned_off"] is True
    [listed] = client.get("/api/v1/assets?env=dev").json()["items"]
    assert (listed["turned_off"], listed["freshness_sla_seconds"]) == (True, None)
    change = client.get(f"/api/v1/changes/{saved.json()['change']}?env=dev").json()
    assert (change["builds"], change["note"]) == (False, f"Turn off {MODEL}")

    # What it says about it stays, and nothing runs it.
    assert _say(client, owner="finance").status_code == 200
    assert client.get(detail).json()["turned_off"] is True
    again = _turn(client, True, asset_ids=[MODEL])
    assert (again.status_code, "Already turned off" in again.text) == (422, True)

    assert _turn(client, False, asset_ids=[MODEL]).status_code == 200
    table = client.get(detail).json()
    assert (table["turned_off"], table["owner"]) == (False, "finance")


def test_a_whole_job_is_turned_off(host: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    client = authenticated_client("admin")

    async def job(_request: object, job_id: str, env: str) -> SimpleNamespace:
        assert (job_id, env) == ("daily", "dev")
        return SimpleNamespace(selected_assets=[MODEL.split("/")])

    monkeypatch.setattr(v1_descriptions, "v1_job", job)
    assert _turn(client, True, job_id="daily").status_code == 200
    (said,) = read_descriptions(host).values()
    assert said.turned_off


def test_turning_off_needs_one_kind_of_name_and_the_right_to(host: Path) -> None:
    client = authenticated_client("admin")
    for about in ({}, {"asset_ids": [MODEL], "job_id": "daily"}):
        assert _turn(client, True, **about).status_code == 422
    assert _turn(client, True, asset_ids=["gone"]).status_code == 404
    assert _turn(authenticated_client("viewer"), True, asset_ids=[MODEL]).status_code == 403
    assert read_descriptions(host) == {}

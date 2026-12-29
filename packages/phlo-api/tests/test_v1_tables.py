"""Finding tables among hundreds, lists of them, and the map, over an orchestrator read model."""

from __future__ import annotations

import asyncio
from collections import Counter
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
import test_orchestrator_read_model_api as model_api
import test_v1_run_activity as activity_api
from phlo.capabilities.orchestrator_reads import OrchestratorAsset
from phlo.capabilities.read_only_query import ReadOnlyCatalogRelations
from phlo.load_sizes import LoadSize, note

from phlo_api import activity, engine_columns, lookup
from phlo_api.api import v1_assets, v1_tables
from phlo_api.errors import BadGatewayError

client = model_api.client
airflowish = model_api.airflowish
lakehouse = activity_api.lakehouse


def _table(
    name: str, domain: str, *built_from: str, says: str | None = None, **metadata: Any
) -> OrchestratorAsset:
    return OrchestratorAsset(
        key=(name,),
        group=domain,
        description=says,
        deps=tuple((parent,) for parent in built_from),
        metadata={"phlo/relation": f"shop.{name}", **metadata},
    )


TABLES = [
    _table("orders", "shop", "shop_files", says="Orders, as they arrived"),
    _table("customers", "shop", "shop_files"),
    _table("stg_orders", "shop", "orders", "customers"),
    *(_table(f"orders_by_{number}", "finance", "stg_orders") for number in range(6)),
    _table("daily_sales", "marketing", "orders_by_0"),
    _table("weekly_sales", "marketing", "daily_sales", **{"phlo/reports": ["Board pack"]}),
]


@pytest.fixture
def tables(airflowish, monkeypatch):
    """The tables above, with the columns that a query engine says they have."""
    http, model = airflowish

    async def list_assets() -> list[OrchestratorAsset]:
        return TABLES

    model.list_assets = list_assets
    asked: list[str] = []

    async def run(sql: str, **_: Any) -> dict[str, Any]:
        asked.append(sql)
        rows = [("customers", "id"), ("customers", "email"), ("orders", "id")]
        return {
            "rows": [
                {
                    "table_schema": "shop",
                    "table_name": table,
                    "column_name": column,
                    "data_type": "varchar",
                }
                for table, column in rows
            ],
            "has_more": False,
        }

    engine = SimpleNamespace(
        sql_dialect="duckdb",
        scope=lambda env, ref: "lake",
        run=run,
        catalog_relations=lambda scope: ReadOnlyCatalogRelations("", "", "SELECT 1"),
        describe_table=lambda *_: None,
    )
    for module in (lookup, engine_columns):
        monkeypatch.setattr(module, "resolve_read_only_query", lambda: ("any", engine))
    activity.forget()
    lookup.forget()
    yield SimpleNamespace(http=http, asked=asked, engine=engine, model=model)
    activity.forget()
    lookup.forget()


def _get(http: Any, path: str) -> Any:
    response = http.get(f"/api/v1/{path}{'&' if '?' in path else '?'}env=prod")
    assert response.status_code == 200, response.text
    return response.json()


def _names(page: dict[str, Any]) -> list[str]:
    return [item["asset_id"] for item in page["items"]]


def test_all_tables_are_counted_by_domain_whatever_is_asked_for(tables) -> None:
    page = _get(tables.http, "tables?domain=shop&limit=2&sort=name")

    assert (page["total"], page["matched"]) == (11, 3)
    assert _names(page) == ["customers", "orders"]
    # A search or a filter counts in every domain, so that the others can be opened too.
    domains = [(row["domain"], row["tables"], row["matched"]) for row in page["domains"]]
    assert domains == [("Finance", 6, 6), ("Marketing", 2, 2), ("Shop", 3, 3)]
    page = _get(tables.http, "tables?domain=Shop&q=sales")
    assert [row["matched"] for row in page["domains"]] == [0, 2, 0]
    assert (page["matched"], page["items"]) == (0, [])
    assert _names(_get(tables.http, "tables?domain=shop&limit=2&sort=name&offset=2")) == [
        "stg_orders"
    ]


def test_a_search_looks_at_names_descriptions_and_columns(tables) -> None:
    assert _names(_get(tables.http, "tables?q=arrived")) == ["orders"]

    found = _get(tables.http, "tables?q=email")
    assert [(item["asset_id"], item["column"]) for item in found["items"]] == [
        ("customers", "email")
    ]
    assert found["columns_searched"] is True
    # Every word has to be there, but not in the same place.
    assert _names(_get(tables.http, "tables?q=email+shop")) == ["customers"]
    assert _names(_get(tables.http, "tables?q=email+finance")) == []


def test_a_table_called_what_someone_typed_comes_first(tables) -> None:
    names = _names(_get(tables.http, "tables?q=orders"))

    # The most is built from orders and stg_orders, and customers is not called that.
    assert set(names[:2]) == {"orders", "stg_orders"}
    assert len(names) == 8


def test_a_misspelt_word_gets_the_nearest_one(tables) -> None:
    page = _get(tables.http, "tables?q=ordres")
    assert (page["matched"], page["did_you_mean"]) == (0, "orders")
    assert _get(tables.http, "tables?q=emial+shop")["did_you_mean"] == "email shop"
    assert _get(tables.http, "tables?q=zzzzzz")["did_you_mean"] is None


def test_columns_that_cannot_be_read_do_not_stop_a_search(tables, monkeypatch) -> None:
    def refuse(env: str, ref: str) -> str:
        raise engine_columns.ReadOnlyQueryUnavailable("not set up")

    monkeypatch.setattr(tables.engine, "scope", refuse)

    page = _get(tables.http, "tables?q=orders")

    assert page["columns_searched"] is False
    assert page["matched"] == 8


def test_a_loaded_table_that_the_engine_leaves_out_was_not_searched() -> None:
    def table(*, loaded: bool) -> Any:
        return SimpleNamespace(relation="shop.refunds", columns=(), loaded=loaded)

    async def complete(*, loaded: bool) -> bool:
        with patch.object(
            engine_columns, "read_columns", lambda *_: asyncio.ensure_future(_nothing())
        ):
            tables = {"refunds": table(loaded=loaded)}
            return (await lookup.all_columns(tables, "prod", None, wait=5))[1]

    assert asyncio.run(complete(loaded=True)) is False
    # It has no columns yet, so a search cannot have missed any.
    assert asyncio.run(complete(loaded=False)) is True


async def _nothing() -> dict[str, dict[str, str]]:
    return {}


def test_a_schema_nobody_can_read_does_not_hide_the_other_tables(tables, monkeypatch) -> None:
    read = v1_assets.node_columns

    def node_columns(node: dict[str, Any], ref: str):
        if node["assetKey"]["path"] == ["orders"]:
            raise BadGatewayError("The orchestrator returned an invalid schema.")
        return read(node, ref)

    monkeypatch.setattr(v1_assets, "node_columns", node_columns)

    assert _get(tables.http, "tables?limit=1")["total"] == len(TABLES)


def test_the_most_used_come_first(tables, monkeypatch) -> None:
    monkeypatch.setattr(lookup, "_queried", lambda *_: Counter({"shop.weekly_sales": 9}))
    monkeypatch.setattr(lookup, "_opened", lambda *_: Counter({"daily_sales": 2}))

    items = _get(tables.http, "tables")["items"]

    assert [(item["asset_id"], item["uses"]) for item in items[:3]] == [
        ("weekly_sales", 9),
        ("daily_sales", 2),
        ("stg_orders", 0),
    ]


def test_what_a_query_reads_leaves_out_names_it_made_itself() -> None:
    query = """
        WITH recent AS (SELECT * FROM shop.orders)
        SELECT * FROM recent JOIN "shop"."Customers" c ON true
    """
    assert lookup.tables_read(query, "duckdb") == {"shop.orders", "shop.customers"}
    assert lookup.tables_read("select * from orders", "duckdb") == frozenset()
    assert lookup.tables_read("not a query (", "duckdb") == frozenset()


def test_previews_are_counted_for_the_last_week_only(monkeypatch) -> None:
    def record(day: int, **more: Any) -> dict[str, Any]:
        return {
            "timestamp": f"2026-12-{day:02d}T10:00:00+00:00",
            "payload": {"env": "prod", "nessie_ref": "main", "asset_id": "orders", **more},
        }

    monkeypatch.setattr(
        lookup,
        "read_operation_audit",
        lambda _: [record(1), record(20), record(21), record(21, env="sandbox")],
    )
    assert lookup._opened("prod", "main", datetime(2026, 12, 16, tzinfo=UTC)) == {"orders": 2}


def test_the_map_shows_the_nearest_tables_and_groups_the_rest(tables) -> None:
    drawn = _get(tables.http, "tables/map?table=stg_orders")

    assert drawn["depends"] == 9
    assert [t["asset_id"] for t in drawn["built_from"][0]["tables"]] == ["customers", "orders"]
    assert drawn["more_back"] is True
    direct = drawn["direct"]
    assert direct["tables"][0]["asset_id"] == "orders_by_0"
    assert len(direct["tables"]) == 4
    assert [(g["id"], g["count"]) for g in direct["groups"]] == [("direct", 2)]
    assert [(g["id"], g["count"]) for g in drawn["further"]["groups"]] == [
        ("domain:Marketing", 2),
        ("reports", 1),
    ]
    edges = {(edge["source"], edge["target"]) for edge in drawn["edges"]}
    assert {
        ("orders", "stg_orders"),
        ("stg_orders", "direct"),
        ("orders_by_0", "domain:Marketing"),
        ("domain:Marketing", "reports"),
    } <= edges
    assert drawn["domains"] == ["Finance", "Marketing"]


def test_the_map_goes_back_to_where_the_data_comes_from(tables) -> None:
    drawn = _get(tables.http, "tables/map?table=stg_orders&back=3")

    assert len(drawn["built_from"]) == 2
    [outside] = drawn["built_from"][1]["tables"]
    assert (outside["asset_id"], outside["inside"]) == ("shop_files", False)
    assert drawn["more_back"] is False
    # A source can be the centre too.
    assert _get(tables.http, "tables/map?table=shop_files")["depends"] == 12


def test_the_map_begins_with_the_table_the_most_is_built_from(tables) -> None:
    assert _get(tables.http, "tables/map")["centre"]["asset_id"] == "customers"
    assert tables.http.get("/api/v1/tables/map?env=prod&table=nowhere").status_code == 404


def test_someone_keeps_lists_of_tables(tables) -> None:
    http = tables.http
    made = http.post(
        "/api/v1/table-lists?env=prod",
        json={"name": " Month end ", "tables": ["orders", "daily_sales", "orders"]},
    )
    assert made.status_code == 201, made.text
    kept = made.json()
    assert (kept["name"], kept["tables"]) == ("Month end", ["orders", "daily_sales"])
    assert _names(_get(http, f"tables?list={kept['id']}&sort=name")) == ["daily_sales", "orders"]
    same = http.post("/api/v1/table-lists?env=prod", json={"name": "month end", "tables": []})
    assert same.status_code == 409

    url = f"/api/v1/table-lists/{kept['id']}?env=prod"
    http.put(url, json={"name": "Close", "tables": ["orders"]}).raise_for_status()
    assert [(item["name"], item["tables"]) for item in _get(http, "table-lists")["items"]] == [
        ("Close", ["orders"])
    ]
    assert http.delete(url).json()["items"] == []
    assert http.get(f"/api/v1/tables?env=prod&list={kept['id']}").status_code == 404


def test_about_a_table_says_what_stopped_it_and_how_each_try_went(lakehouse) -> None:
    http, lake = lakehouse
    lake.ran("old", "shop_0", 90)
    lake.ran("bad", "shop_0", 30, failed=activity_api.DOWN.format("orders"))
    lake.ran("other", "shop_1", 20)

    about = _get(http, "tables/about?table=shop_0")

    assert about["table"]["state"] == "stopped"
    assert about["stopped_by"]["run_id"] == "bad"
    assert about["stopped_by"]["retrying"] is False
    assert [(run["run_id"], run["state"]) for run in about["runs"]] == [
        ("bad", "failed"),
        ("old", "worked"),
    ]
    assert about["runs"][0]["reason_id"] == about["stopped_by"]["reason_id"]
    assert _get(http, "tables/about?table=shop_1")["stopped_by"] is None
    assert http.get("/api/v1/tables/about?env=prod&table=nowhere").status_code == 404


def test_each_table_shows_its_latest_loads(lakehouse) -> None:
    http, lake = lakehouse
    lake.ran("days-ago", "shop_0", 3 * 24 * 60)
    lake.ran("bad", "shop_0", 30, failed=activity_api.DOWN.format("orders"))
    for number in range(activity.LATEST_LOADS + 1):
        lake.ran(f"often-{number}", "shop_1", 100 - number)

    listed = {item["asset_id"]: item["loads"] for item in _get(http, "tables")["items"]}

    assert [(load["run_id"], load["state"]) for load in listed["shop_0"]] == [
        ("days-ago", "worked"),
        ("bad", "failed"),
    ]
    assert len(listed["shop_1"]) == activity.LATEST_LOADS
    assert (listed["shop_1"][0]["run_id"], listed["shop_1"][-1]["run_id"]) == (
        "often-1",
        "often-24",
    )
    assert listed["shop_2"] == []
    assert _get(http, "tables/about?table=shop_0")["table"]["loads"] == listed["shop_0"]


def test_a_load_says_whether_its_size_is_unusual(lakehouse, tmp_path, monkeypatch) -> None:
    http, lake = lakehouse
    monkeypatch.setattr(activity, "project_root", lambda: tmp_path)
    lake.ran("quiet", "shop_0", 30)
    lake.ran("built", "shop_1", 30)
    lake.ran("first", "shop_2", 30)
    now = datetime.now(UTC)
    for days_ago in range(20, -1, -1):
        at = now - timedelta(days=days_ago)
        run_id = f"run-{days_ago}" if days_ago else "quiet"
        load = LoadSize(run_id=run_id, at=at, of=at, rows=100 if days_ago else 0)
        note(tmp_path, "main", "shop_0", load, ZoneInfo("UTC"))
    counted = LoadSize(run_id="built", at=now, of=now, rows=7, counted=True)
    note(tmp_path, "main", "shop_1", counted, ZoneInfo("UTC"))

    listed = {item["asset_id"]: item["loads"] for item in _get(http, "tables")["items"]}

    [quiet], [built], [first] = (listed[name] for name in ("shop_0", "shop_1", "shop_2"))
    assert (quiet["usual_rows"], quiet["unusual"]) == ({"low": 100, "high": 100}, True)
    assert (built["rows_after"], built["usual_rows"], built["unusual"]) == (7, None, False)
    assert (first["rows_after"], first["usual_rows"], first["unusual"]) == (None, None, False)


def test_a_table_page_reads_the_rows_of_uncounted_loads_from_its_versions(
    lakehouse, monkeypatch
) -> None:
    http, lake = lakehouse
    lake.ran("older", "shop_0", 60)
    lake.ran("newer", "shop_0", 30)
    lake.ran("idle", "shop_0", 10)
    older, newer, _idle = (run.started_at for run in lake.runs)

    def version(at: datetime, rows: str, deleted: str = "0") -> Any:
        properties = {"total-records": rows, "total-position-deletes": deleted}
        return SimpleNamespace(
            timestamp_ms=int(at.timestamp() * 1000),
            summary=SimpleNamespace(additional_properties=properties),
        )

    versions = [
        # The last run changed nothing, so it left what was there.
        version(newer + timedelta(minutes=5), "8"),
        version(newer + timedelta(seconds=1), "9", deleted="2"),
        version(older + timedelta(seconds=1), "7"),
        version(older, "0"),
    ]
    monkeypatch.setattr(v1_tables, "load_table", lambda *_: None)
    monkeypatch.setattr(v1_tables, "list_snapshots", lambda *_: versions)
    loads = _get(http, "tables/about?table=shop_0")["table"]["loads"]
    assert [(load["run_id"], load["rows_after"]) for load in loads] == [
        ("older", 7),
        ("newer", None),
        ("idle", 8),
    ]

    def gone(*_: Any) -> None:
        raise ConnectionError("no catalogue")

    monkeypatch.setattr(v1_tables, "load_table", gone)
    loads = _get(http, "tables/about?table=shop_0")["table"]["loads"]
    assert [load["rows_after"] for load in loads] == [None, None, None]


def test_a_table_with_a_dot_in_its_name_shows_its_loads(lakehouse, tmp_path, monkeypatch) -> None:
    http, lake = lakehouse
    monkeypatch.setattr(activity, "project_root", lambda: tmp_path)
    asset = replace(_table("orders", "sales"), key=("sales", "orders"))

    async def list_assets() -> list[OrchestratorAsset]:
        return [asset]

    lake.model.list_assets = list_assets
    failed = activity_api.DOWN.format("orders")
    lake.ran("run", "sales.orders", 30, failed=failed, assets=(asset.key,))
    # Only the run's journal knows that the table did not load.
    lake.runs = [replace(lake.runs[0], status="SUCCESS")]
    now = datetime.now(UTC)
    size = LoadSize(run_id="run", at=now, of=now, rows=7, counted=True)
    note(tmp_path, "main", "sales.orders", size, ZoneInfo("UTC"))

    [table] = _get(http, "tables")["items"]

    assert table["asset_id"] == "sales/orders"
    assert [(load["state"], load["rows_after"]) for load in table["loads"]] == [("failed", 7)]


def test_tables_are_narrowed_to_a_layer(tables, monkeypatch) -> None:
    gold = _table("orders", "shop", **{"phlo/layer": "gold"})

    async def list_assets() -> list[OrchestratorAsset]:
        return [gold, *TABLES[1:]]

    monkeypatch.setattr(tables.model, "list_assets", list_assets)
    page = _get(tables.http, "tables?layer=gold")
    assert _names(page) == ["orders"]
    assert {"layer": "gold", "tables": 1} in page["layers"]

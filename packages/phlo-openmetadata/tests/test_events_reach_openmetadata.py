"""What phlo's events leave behind in OpenMetadata.

``Server`` answers as OpenMetadata 1.13 does: it knows only that version's addresses,
refuses fields that its schemas lack, and wants full names and ids.
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any
from urllib.parse import unquote, urlsplit

import pytest
import requests
from phlo.hooks import LineageEvent, PublishEvent, QualityResultEvent
from phlo.logging import suppress_log_routing

from phlo_openmetadata.hooks_plugin import OpenMetadataHookPlugin
from phlo_openmetadata.openmetadata import OpenMetadataClient, OpenMetadataTable

if TYPE_CHECKING:
    from collections.abc import Iterator

FIELDS = {
    "testDefinitions": {"name", "displayName", "entityType", "description", "testPlatforms"},
    "testCases": {"name", "displayName", "entityLink", "testDefinition"},
    "testCaseResults": {"timestamp", "testCaseStatus", "result", "testResultValue"},
}


class Server(requests.adapters.BaseAdapter):
    """Keep what a client puts, under the names that OpenMetadata gives it."""

    def __init__(self) -> None:
        super().__init__()
        self.tables: dict[str, dict[str, Any]] = {}
        self.definitions: set[str] = set()
        self.cases: dict[str, list[dict[str, Any]]] = {}
        self.edges: list[tuple[str, str]] = []
        self.down = False
        self.timeouts: set[object] = set()

    def close(self) -> None:
        """Nothing is open."""

    def send(self, request: requests.PreparedRequest, **options: Any) -> requests.Response:
        self.timeouts.add(options.get("timeout"))
        path = urlsplit(request.url).path.removeprefix("/api/v1/")
        body = json.loads(request.body) if request.body else {}
        status, answer = (503, {}) if self.down else self._answer(request.method, path, body)
        response = requests.Response()
        response.status_code = status
        response.request, response.url = request, request.url
        response._content = json.dumps(answer).encode()
        return response

    def _answer(self, method: str, path: str, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        kind, _, rest = path.removeprefix("dataQuality/").partition("/")
        if method == "GET" and path.startswith("tables/name/"):
            table = self.tables.get(unquote(path.removeprefix("tables/name/")))
            return (200, table) if table else (404, {})
        if method == "GET":
            return 200, {"id": path, "name": path.rpartition(".")[2]}
        if (method, path) == ("PUT", "tables"):
            name = f"{body['databaseSchema']}.{body['name']}"
            return 200, self.tables.setdefault(name, {"id": f"id of {name}", "name": body["name"]})
        if (method, path) == ("PUT", "lineage"):
            names = {table["id"]: name for name, table in self.tables.items()}
            edge = body["edge"]
            self.edges.append((names[edge["fromEntity"]["id"]], names[edge["toEntity"]["id"]]))
            return 200, {}
        if (method, path) == ("PUT", "dataQuality/testDefinitions"):
            assert set(body) <= FIELDS[kind]
            self.definitions.add(body["name"])
            return 200, body
        if (method, path) == ("PUT", "dataQuality/testCases"):
            assert set(body) <= FIELDS[kind]
            table = body["entityLink"].removeprefix("<#E::table::").removesuffix(">")
            if table not in self.tables or body["testDefinition"] not in self.definitions:
                return 404, {}
            name = f"{table}.{body['name']}"
            self.cases.setdefault(name, [])
            return 200, {**body, "fullyQualifiedName": name}
        if method == "POST" and rest.startswith("testCaseResults/"):
            assert set(body) <= FIELDS["testCaseResults"]
            name = unquote(rest.removeprefix("testCaseResults/"))
            if name not in self.cases:
                return 404, {}
            self.cases[name].append(body)
            return 201, {}
        return 404, {}


@pytest.fixture
def server() -> Server:
    return Server()


@pytest.fixture
def client(server: Server) -> Iterator[OpenMetadataClient]:
    client = OpenMetadataClient(
        base_url="http://openmetadata:8585/api",
        username="admin",
        password="a-password",
        service_name="phlo",
        service_type="Trino",
        database_name="iceberg",
        timeout=7,
    )
    client.session.mount("http://", server)
    for table in ("orders", "customers"):
        client.create_or_update_table("raw", OpenMetadataTable(name=table))
    client.create_or_update_table("gold", OpenMetadataTable(name="sales"))
    # HTTP failure logs must not start the unrelated telemetry delivery runtime.
    with suppress_log_routing():
        yield client
    client.close()


@pytest.fixture
def plugin(client: OpenMetadataClient, monkeypatch: pytest.MonkeyPatch) -> OpenMetadataHookPlugin:
    plugin = OpenMetadataHookPlugin()
    monkeypatch.setattr(plugin, "_get_client", lambda: client)
    return plugin


def handle(plugin: OpenMetadataHookPlugin, event: Any) -> None:
    """Send an event to every handler, as the hook bus does without its filters."""
    for hook in plugin.get_hooks():
        hook.handler(event)


def checked(*, passed: bool, day: int = 1, **metadata: Any) -> QualityResultEvent:
    return QualityResultEvent(
        event_type="quality.result",
        asset_key="raw.orders",
        check_name="total is positive",
        check_type="RangeCheck",
        passed=passed,
        timestamp=datetime(2026, 12, day, tzinfo=UTC),
        metadata=metadata,
    )


def test_every_outcome_of_a_check_joins_its_history(
    plugin: OpenMetadataHookPlugin, server: Server
) -> None:
    handle(plugin, checked(passed=True, day=1, metric_value=0))
    handle(plugin, checked(passed=False, day=2, metric_value=3))
    handle(plugin, checked(passed=True, day=3))

    history = server.cases["phlo.iceberg.raw.orders.total_is_positive"]
    assert [result["testCaseStatus"] for result in history] == ["Success", "Failed", "Success"]
    assert [result["testResultValue"] for result in history] == [
        [{"name": "value", "value": "0"}],
        [{"name": "value", "value": "3"}],
        [],
    ]
    assert history[1]["timestamp"] == 1796169600000


@pytest.mark.parametrize("key", ["table_fqn", "table_name", "table"])
def test_a_check_goes_to_the_table_that_it_names(
    plugin: OpenMetadataHookPlugin, server: Server, key: str
) -> None:
    handle(plugin, checked(passed=True, **{key: "iceberg.raw.customers"}))

    assert list(server.cases) == ["phlo.iceberg.raw.customers.total_is_positive"]


def test_a_check_of_a_whole_run_is_about_no_table(
    client: OpenMetadataClient, server: Server
) -> None:
    client.publish_quality_result(replace(checked(passed=True), asset_key="__pipeline__"))
    assert (server.definitions, server.cases) == (set(), {})


def test_lineage_is_drawn_between_the_tables_behind_the_assets(
    plugin: OpenMetadataHookPlugin, server: Server
) -> None:
    handle(
        plugin,
        LineageEvent(
            event_type="lineage.edges",
            edges=[("raw.orders", "sales"), ("raw.customers", "sales")],
            metadata={"relations": {"sales": "gold.sales"}},
        ),
    )

    assert server.edges == [
        ("phlo.iceberg.raw.orders", "phlo.iceberg.gold.sales"),
        ("phlo.iceberg.raw.customers", "phlo.iceberg.gold.sales"),
    ]


def test_an_edge_to_an_unknown_table_is_reported_and_the_rest_drawn(
    client: OpenMetadataClient, server: Server
) -> None:
    event = LineageEvent(
        event_type="lineage.edges",
        edges=[("a file.csv", "raw.orders"), ("raw.orders", "gold.sales")],
    )

    assert client.publish_lineage(event) == {"synced": 1, "failed": 1}
    assert server.edges == [("phlo.iceberg.raw.orders", "phlo.iceberg.gold.sales")]
    with pytest.raises(LookupError, match="no table phlo.iceberg.a file.csv"):
        client.create_lineage("a file.csv", "raw.orders")


@pytest.mark.parametrize(
    ("said", "full"),
    [
        ("raw.orders", "phlo.iceberg.raw.orders"),
        ("iceberg.raw.orders", "phlo.iceberg.raw.orders"),
        ("postgres.raw.orders", "postgres.raw.orders"),
        ("phlo.iceberg.raw.orders", "phlo.iceberg.raw.orders"),
        ("orders", "orders"),
    ],
)
def test_a_table_gets_the_name_that_openmetadata_uses(
    client: OpenMetadataClient, said: str, full: str
) -> None:
    assert client.full_name(said) == full


def test_published_tables_appear_and_failed_publishes_do_not(
    plugin: OpenMetadataHookPlugin, server: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PHLO_POSTGRES_MART_SCHEMA", "shop")
    before = set(server.tables)

    for status, table in (("success", "daily"), ("success", "marts.weekly"), ("failure", "gone")):
        handle(
            plugin,
            PublishEvent(event_type="publish.end", status=status, tables={table: table}),
        )

    assert set(server.tables) - before == {
        "phlo.iceberg.shop.daily",
        "phlo.iceberg.marts.weekly",
    }


def test_a_catalogue_that_is_down_never_fails_a_run(
    plugin: OpenMetadataHookPlugin, server: Server
) -> None:
    server.down = True

    handle(plugin, checked(passed=True))
    handle(plugin, LineageEvent(event_type="lineage.edges", edges=[("raw.orders", "gold.sales")]))
    handle(
        plugin, PublishEvent(event_type="publish.end", status="success", tables={"a": "marts.a"})
    )

    assert server.cases == {}
    assert server.edges == []


def test_a_check_without_a_table_is_refused(client: OpenMetadataClient) -> None:
    event = checked(passed=True)
    event.asset_key = ""

    with pytest.raises(ValueError, match="names no table"):
        client.publish_quality_result(event)


def test_a_health_check_gives_up_after_the_timeout(
    client: OpenMetadataClient, server: Server
) -> None:
    server.timeouts.clear()

    assert client.health_check()
    assert server.timeouts == {7}


def test_cleanup_closes_the_client_once() -> None:
    closed: list[bool] = []

    class Client:
        def close(self) -> None:
            closed.append(True)

    plugin = OpenMetadataHookPlugin()
    plugin._client = Client()
    plugin.cleanup()
    plugin.cleanup()

    assert closed == [True]

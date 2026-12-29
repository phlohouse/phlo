"""Tests for Nessie catalogue scanner capability resolution.

Stubs a query engine to verify namespace listing goes through the QueryEngine
capability, that resolution returns None when the capability is missing, and
that the configured capability name is honoured.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from urllib.parse import unquote

import pytest
import requests

import phlo_nessie.catalog_scanner as catalog_scanner_module
from phlo_nessie.catalog_scanner import NessieTableScanner


class _QueryEngine:
    def __init__(self, rows):
        self.rows = rows
        self.queries: list[str] = []

    def execute(self, sql: str, params=None, schema=None):
        self.queries.append(sql)
        return self.rows


def test_list_namespaces_uses_query_engine_capability(monkeypatch) -> None:
    """Fallback scans resolve the query engine and skip Trino's own schemas."""
    engine = _QueryEngine([("information_schema",), ("raw",), ("system",), ("curated",)])
    monkeypatch.setattr(
        catalog_scanner_module,
        "get_settings",
        lambda: type("Settings", (), {"nessie_query_engine": None})(),
    )
    monkeypatch.setattr(
        catalog_scanner_module,
        "resolve_capability",
        lambda capability_type, name, **_kwargs: (
            type("Resolution", (), {"provider": engine})()
            if capability_type == "query_engine" and name is None
            else None
        ),
    )
    scanner = NessieTableScanner("http://nessie.example")

    namespaces = scanner._list_namespaces_via_trino()

    assert namespaces == [{"namespace": ["raw"]}, {"namespace": ["curated"]}]
    assert engine.queries == ["SHOW SCHEMAS"]


def test_get_query_engine_returns_none_when_capability_missing(monkeypatch) -> None:
    """Fallback paths should tolerate missing query engine providers."""
    monkeypatch.setattr(
        catalog_scanner_module,
        "get_settings",
        lambda: type("Settings", (), {"nessie_query_engine": None})(),
    )
    monkeypatch.setattr(
        catalog_scanner_module,
        "resolve_capability",
        lambda *_args, **_kwargs: None,
    )
    scanner = NessieTableScanner("http://nessie.example")

    assert scanner._get_query_engine() is None


def test_get_query_engine_uses_configured_capability_name(monkeypatch) -> None:
    """Fallback scans should honor a configured query_engine provider name."""
    engine = _QueryEngine([])
    monkeypatch.setattr(
        catalog_scanner_module,
        "get_settings",
        lambda: type("Settings", (), {"nessie_query_engine": "duckdb"})(),
    )
    monkeypatch.setattr(
        catalog_scanner_module,
        "resolve_capability",
        lambda capability_type, name, **_kwargs: (
            type("Resolution", (), {"provider": engine})()
            if capability_type == "query_engine" and name == "duckdb"
            else None
        ),
    )
    scanner = NessieTableScanner("http://nessie.example")

    assert scanner._get_query_engine() is engine


# -- what Nessie says, and Trino where Nessie has no answer --------------------------------


class _Catalog:
    """Nessie's Iceberg REST catalogue, one page per item."""

    def __init__(self, tables: dict[str, dict]) -> None:
        self.tables = tables
        self.missing: set[str] = set()
        self.status = 200

    def answer(self, status: int, body: object = None) -> requests.Response:
        response = requests.Response()
        response.status_code = status
        response._content = b"" if body is None else json.dumps(body).encode()
        return response

    def request(self, method, url, params, timeout, verify) -> requests.Response:
        assert method == "GET" and timeout
        path = url.removeprefix("http://nessie/iceberg")
        if path == "/v1/config":
            assert params == {"warehouse": "warehouse"}
            return self.answer(200, {"defaults": {"prefix": "main%7Cwarehouse"}})
        path = path.removeprefix("/v1/main%7Cwarehouse/")
        kind = path.count("/")
        if self.status != 200:
            return self.answer(self.status)
        if path in self.missing:
            return self.answer(404)
        if kind == 0:
            spaces = sorted({name.rsplit(".", 1)[0] for name in self.tables})
            return self.page("namespaces", [space.split(".") for space in spaces], params)
        space = unquote(path.split("/")[1]).replace("\x1f", ".")
        if kind == 2:
            names = [name.rsplit(".", 1) for name in sorted(self.tables)]
            found = [{"name": table} for within, table in names if within == space]
            return self.page("identifiers", found, params)
        return self.answer(200, self.tables[f"{space}.{unquote(path.split('/')[3])}"])

    def page(self, key: str, items: list, params: dict | None) -> requests.Response:
        at = int((params or {}).get("pageToken", 0))
        more = {"next-page-token": str(at + 1)} if at + 1 < len(items) else {}
        return self.answer(200, {key: items[at : at + 1], **more})


ORDERS = {
    "metadata": {
        "location": "s3://lake/orders",
        "properties": {"owner": "ana"},
        "current-schema-id": 1,
        "schemas": [
            {"schema-id": 0, "fields": [{"name": "old"}]},
            {"schema-id": 1, "fields": [{"name": "id"}]},
        ],
    }
}


@pytest.fixture
def catalog(monkeypatch):
    server = _Catalog({"raw.orders": ORDERS, "raw.my-lines": {}, "a.b.deep": {}})
    settings = SimpleNamespace(nessie_query_engine=None, nessie_verify=lambda: True)
    monkeypatch.setattr(catalog_scanner_module, "get_settings", lambda: settings)
    monkeypatch.setattr(catalog_scanner_module.requests, "request", server.request)
    server.scanner = NessieTableScanner("http://nessie/iceberg/")
    return server


def _trino(monkeypatch, answers: dict[str, list] | None) -> None:
    def execute(sql: str) -> list:
        if sql not in answers:
            raise RuntimeError(f"no answer to {sql}")
        return answers[sql]

    engine = None if answers is None else SimpleNamespace(execute=execute)
    monkeypatch.setattr(NessieTableScanner, "_get_query_engine", lambda _self: engine)


def test_every_page_of_namespaces_and_tables_is_read(catalog) -> None:
    assert catalog.scanner.scan_all_tables() == {
        "a.b": [{"name": "deep"}],
        "raw": [{"name": "my-lines"}, {"name": "orders"}],
    }
    assert catalog.scanner._scan_fallback_used is False


def test_a_table_has_the_columns_of_its_current_schema(catalog) -> None:
    assert catalog.scanner.get_table_metadata("raw", "orders") == {
        "name": "orders",
        "schema": {"fields": [{"name": "id"}]},
        "properties": {"location": "s3://lake/orders"},
    }


@pytest.mark.parametrize(
    ("metadata", "expected"),
    [
        ({"schema": {"fields": [{"name": "a"}]}}, {"schema": {"fields": [{"name": "a"}]}}),
        ({"schemas": [{"fields": [{"name": "a"}]}]}, {"schema": {"fields": [{"name": "a"}]}}),
        (
            {"schemas": [{"schema-id": 0, "fields": []}], "current-schema-id": 7},
            {"schema": {"fields": []}},
        ),
        ({"schemas": []}, {}),
        ({"properties": {"owner": "ana"}}, {"properties": {"owner": "ana"}}),
    ],
)
def test_older_forms_of_table_metadata_are_understood(catalog, metadata, expected) -> None:
    catalog.tables["raw.orders"] = {"metadata": metadata}
    assert catalog.scanner.get_table_metadata("raw", "orders") == {"name": "orders", **expected}


def test_trino_answers_what_nessie_does_not_know(catalog, monkeypatch) -> None:
    catalog.missing = {
        "namespaces",
        "namespaces/raw/tables",
        "namespaces/raw/tables/my-lines",
        "namespaces/raw/tables/orders",
    }
    _trino(
        monkeypatch,
        {
            "SHOW SCHEMAS": [("raw",), ("system",), ()],
            'SHOW TABLES FROM "raw"': [("my-lines",), ()],
            'DESCRIBE "raw"."my-lines"': [("id", "bigint", "", ""), (), ("", "x"), ("only",)],
            'DESCRIBE "raw"."orders"': [],
        },
    )
    scanner = catalog.scanner
    assert scanner.scan_all_tables() == {"raw": [{"name": "my-lines"}]}
    assert scanner._scan_fallback_used is True
    assert scanner.get_table_metadata("raw", "my-lines") == {
        "name": "my-lines",
        "schema": {"fields": [{"name": "id", "type": "bigint"}]},
    }
    assert scanner.get_table_metadata("raw", "orders") is None


@pytest.mark.parametrize("answers", [None, {}])
def test_without_trino_nothing_is_found_and_nothing_breaks(catalog, monkeypatch, answers) -> None:
    catalog.status = 404
    _trino(monkeypatch, answers)
    scanner = catalog.scanner
    assert scanner.list_namespaces() == []
    assert scanner.list_tables_in_namespace(["raw"]) == []
    assert scanner.get_table_metadata("raw", "orders") is None


def test_an_outage_is_not_an_empty_catalog(catalog, monkeypatch) -> None:
    catalog.status = 500
    _trino(monkeypatch, {"SHOW SCHEMAS": []})
    scanner = catalog.scanner
    for ask in (
        scanner.list_namespaces,
        scanner.scan_all_tables,
        lambda: scanner.list_tables_in_namespace("raw"),
        lambda: scanner.get_table_metadata("raw", "orders"),
    ):
        with pytest.raises(requests.HTTPError):
            ask()

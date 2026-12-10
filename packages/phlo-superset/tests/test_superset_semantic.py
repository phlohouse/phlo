"""Superset semantic sink: one dataset per semantic model, metrics included."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from phlo.semantic import load_semantic_layer
from phlo.semantic.sinks import SemanticSink, SemanticSinkUnavailable
from phlo_superset.semantic import MARKER, SupersetSemanticSink, dialect_for_backend

LAYER = """
semantic_models:
  - name: orders
    description: Orders
    table: marts.orders
    entities:
      - {name: order, type: primary, expr: order_id}
    dimensions:
      - {name: status, label: Status}
      - {name: ordered_at, type: time}
    measures:
      - {name: order_total, agg: sum, expr: amount}
metrics:
  - {name: revenue, type: simple, measure: order_total, filter: "status = 'done'"}
"""


class _Response:
    def __init__(self, status: int, body: Any) -> None:
        self.status_code = status
        self._body = body
        self.content = b"x" if body is not None else b""
        self.text = json.dumps(body)

    def json(self) -> Any:
        return self._body


class _FakeSuperset:
    """Enough of Superset's REST API to publish datasets into."""

    def __init__(self, datasets: dict[int, dict[str, Any]] | None = None) -> None:
        self.datasets = datasets or {}
        self.calls: list[tuple[str, str, Any]] = []

    def request(self, method: str, url: str, timeout: int, **kwargs: Any) -> _Response:
        path = url.split("/api/v1/", 1)[1]
        self.calls.append((method, path, kwargs.get("json")))
        if path == "database/":
            return _Response(
                200, {"result": [{"id": 1, "database_name": "iceberg", "backend": "trino"}]}
            )
        if path == "dataset/" and method == "GET":
            return _Response(
                200,
                {
                    "result": [
                        {"id": key, "table_name": item["table_name"]}
                        for key, item in self.datasets.items()
                    ]
                },
            )
        if path == "dataset/" and method == "POST":
            key = max(self.datasets, default=0) + 1
            self.datasets[key] = {**kwargs["json"], "extra": None, "columns": [], "metrics": []}
            return _Response(201, {"id": key})
        key = int(path.split("/")[1])
        if path.endswith("/refresh"):
            self.datasets[key]["columns"] = [
                {"id": index, "column_name": name, "type": "VARCHAR"}
                for index, name in enumerate(["status", "ordered_at", "_measure_order_total"])
            ]
            return _Response(200, {"message": "OK"})
        if method == "GET":
            return _Response(200, {"result": self.datasets[key]})
        if method == "PUT":
            payload = kwargs["json"]
            if "metrics" in payload:
                payload = {
                    **payload,
                    "metrics": [
                        {**item, "id": item.get("id", 100 + index)}
                        for index, item in enumerate(payload["metrics"])
                    ],
                }
            self.datasets[key].update(payload)
            return _Response(200, {"id": key})
        if method == "DELETE":
            del self.datasets[key]
            return _Response(200, {"message": "OK"})
        raise AssertionError((method, path))


@pytest.fixture
def layer(tmp_path: Path):
    (tmp_path / "semantic").mkdir()
    (tmp_path / "semantic" / "shop.yml").write_text(LAYER)
    return load_semantic_layer(tmp_path)


@pytest.fixture(autouse=True)
def _database_name(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SUPERSET_DATABASE_NAME", "iceberg")


def test_publish_creates_a_dataset_with_metrics_then_updates_it(layer) -> None:
    superset = _FakeSuperset()
    sink = SupersetSemanticSink(session=superset, url="http://superset")  # type: ignore[arg-type]
    assert isinstance(sink, SemanticSink)

    report = sink.publish(layer)
    assert report.created == ["orders"] and report.target == "iceberg"
    dataset = superset.datasets[1]
    assert dataset["table_name"] == "orders"
    assert 'FROM "marts"."orders" AS "orders"' in dataset["sql"]
    assert json.loads(dataset["extra"])[MARKER] == "orders"
    assert dataset["main_dttm_col"] == "ordered_at"
    assert [metric["metric_name"] for metric in dataset["metrics"]] == ["revenue"]
    assert "CASE WHEN" in dataset["metrics"][0]["expression"]
    columns = {column["column_name"]: column for column in dataset["columns"]}
    assert columns["ordered_at"]["is_dttm"] is True
    assert columns["status"]["verbose_name"] == "Status"
    assert columns["_measure_order_total"]["groupby"] is False

    again = sink.publish(layer)
    assert again.updated == ["orders"] and again.created == []
    assert superset.datasets[1]["metrics"][0]["id"] == 100


def test_dry_run_changes_nothing(layer) -> None:
    superset = _FakeSuperset()
    report = SupersetSemanticSink(session=superset, url="http://s").publish(layer, dry_run=True)  # type: ignore[arg-type]
    assert report.created == ["orders"] and report.dry_run
    assert superset.datasets == {}


def test_a_dataset_phlo_did_not_publish_is_never_overwritten(layer) -> None:
    superset = _FakeSuperset({7: {"table_name": "orders", "extra": "{}", "sql": "SELECT 1"}})
    with pytest.raises(SemanticSinkUnavailable, match="phlo did not publish"):
        SupersetSemanticSink(session=superset, url="http://s").publish(layer)  # type: ignore[arg-type]
    assert superset.datasets[7]["sql"] == "SELECT 1"


def test_datasets_of_removed_models_are_removed(layer) -> None:
    superset = _FakeSuperset(
        {
            3: {"table_name": "gone", "extra": json.dumps({MARKER: "gone"})},
            4: {"table_name": "mine", "extra": "{}"},
        }
    )
    report = SupersetSemanticSink(session=superset, url="http://s").publish(layer)  # type: ignore[arg-type]
    assert report.removed == ["gone"]
    assert 3 not in superset.datasets and 4 in superset.datasets


def test_backend_dialects() -> None:
    assert dialect_for_backend("trino") == "trino"
    assert dialect_for_backend("postgresql") == "postgres"
    assert dialect_for_backend("clickhousedb") == "clickhouse"
    with pytest.raises(SemanticSinkUnavailable):
        dialect_for_backend("no-such-backend")


def test_start_hook_publishes_nothing_without_a_semantic_layer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from phlo_superset import hooks

    monkeypatch.chdir(tmp_path)
    assert hooks.publish_semantic_models() is True
    (tmp_path / "semantic").mkdir()
    (tmp_path / "semantic" / "bad.yml").write_text("metrics: [{name: m, type: simple}]\n")
    assert hooks.publish_semantic_models() is False

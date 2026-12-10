"""Queries phlo starts say which run and step asked for them."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from phlo_trino import resource
from phlo_trino.resource import TrinoResource, _query_stats


@pytest.fixture
def connect(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    mock = MagicMock(return_value=MagicMock())
    monkeypatch.setattr("phlo_trino.resource.connect", mock)
    monkeypatch.setattr(TrinoResource, "_provision_resolved_catalog", lambda self: None)
    return mock


def test_connection_inside_a_run_carries_client_tags(
    connect: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        resource.phlo_observe,
        "work_stamp",
        lambda: {"run_id": "run-1", "span_id": "abc", "asset": "raw,orders"},
    )
    TrinoResource(host="trino", port=8080, user="phlo", catalog="iceberg").get_connection()

    kwargs = connect.call_args.kwargs
    assert kwargs["source"] == "phlo"
    # A comma would split one tag into two.
    assert kwargs["client_tags"] == [
        "phlo_run_id=run-1",
        "phlo_span_id=abc",
        "phlo_asset=raw_orders",
    ]


def test_connection_outside_a_run_is_unchanged(
    connect: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(resource.phlo_observe, "work_stamp", dict)
    TrinoResource(host="trino", port=8080, user="phlo", catalog="iceberg").get_connection()

    assert "client_tags" not in connect.call_args.kwargs
    assert "source" not in connect.call_args.kwargs


def test_query_stats_keep_what_trino_reports() -> None:
    assert _query_stats(
        {"processedRows": 1200, "processedBytes": 4096, "state": "FINISHED", "cpuTimeMillis": 12}
    ) == {"rows_read": 1200, "bytes_read": 4096, "cpu_ms": 12}
    assert _query_stats(None) == {}

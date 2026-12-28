"""Test capability-driven Trino defaults and client-facing poll URLs."""

from __future__ import annotations

from unittest.mock import Mock, patch

import pytest

from phlo_api.observatory_api import trino


def test_resolve_trino_url_uses_query_engine_metadata(monkeypatch) -> None:
    """Query-engine URL resolution should prefer capability metadata."""
    monkeypatch.delenv("PHLO_QUERY_ENGINE_URL", raising=False)
    monkeypatch.delenv("TRINO_URL", raising=False)
    monkeypatch.setattr("phlo.config.network.socket.gethostbyname", lambda _host: "127.0.0.1")

    with (
        patch("phlo_api.observatory_api.trino.discover_capabilities"),
        patch(
            "phlo_api.observatory_api.trino.resolve_capability",
            return_value=Mock(metadata={"host": "query", "port": 9999, "scheme": "https"}),
        ),
    ):
        assert trino.resolve_trino_url() == "https://query:9999"


def test_resolve_trino_url_requires_configuration(monkeypatch) -> None:
    """Query-engine URL resolution should fail clearly when not configured."""
    monkeypatch.delenv("PHLO_QUERY_ENGINE_URL", raising=False)
    monkeypatch.delenv("TRINO_URL", raising=False)

    with (
        patch("phlo_api.observatory_api.trino.discover_capabilities"),
        patch("phlo_api.observatory_api.trino.resolve_capability", return_value=None),
        pytest.raises(RuntimeError, match="No query-engine URL is configured"),
    ):
        trino.resolve_trino_url()

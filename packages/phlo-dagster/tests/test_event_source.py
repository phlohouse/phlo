"""Dagster declares itself as an event source for the environment feed."""

from __future__ import annotations

import asyncio

import pytest
from phlo.capabilities import EventSourceInvalid, RunEventSource
from phlo.capabilities.registry import iter_provider_capabilities

from phlo_dagster import event_source


def test_provider_declares_the_dagster_event_source():
    families = dict(iter_provider_capabilities(event_source.DagsterEventSourceProvider()))
    (spec,) = families["event_source"]
    assert spec.name == "dagster" and spec.metadata == {"service_id": "dagster"}
    assert isinstance(spec.provider, RunEventSource)


def test_locations_and_runs_use_the_shared_row_shape(monkeypatch):
    rows = [{"runId": "r", "status": "SUCCESS", "tags": [], "repositoryOrigin": {}}]

    async def query(text, variables=None):
        if "Locations" in text:
            nodes = [{"location": {"name": "prod"}}]
            return {
                "data": {
                    "repositoriesOrError": {"__typename": "RepositoryConnection", "nodes": nodes}
                }
            }
        return {"data": {"runsOrError": {"__typename": "Runs", "results": rows}}}

    monkeypatch.setattr(event_source, "_query", query)
    source = event_source.DagsterEventSource()
    assert asyncio.run(source.locations()) == {"prod"}
    assert asyncio.run(source.list_runs(100)) == rows


def test_error_payload_is_invalid_not_empty(monkeypatch):
    async def query(text, variables=None):
        return {"errors": [{"message": "boom"}]}

    monkeypatch.setattr(event_source, "_query", query)
    with pytest.raises(EventSourceInvalid):
        asyncio.run(event_source.DagsterEventSource().locations())

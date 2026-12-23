"""Nessie declares itself as an event source for the environment feed."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

import httpx
from phlo.capabilities import RefHealthSource, resolver

from phlo_nessie import event_source
from phlo_nessie.resource_provider import NessieResourceProvider


def _client(response):
    @asynccontextmanager
    async def http():
        class Client:
            async def get(self, url, **kwargs):
                if isinstance(response, Exception):
                    raise response
                return httpx.Response(**response, request=httpx.Request("GET", url))

        yield Client()

    return http


def test_provider_declares_the_nessie_event_source():
    (spec,) = NessieResourceProvider().get_event_sources()
    assert spec.name == "nessie" and spec.metadata == {"service_id": "nessie"}
    assert isinstance(spec.provider, RefHealthSource)


def test_nessie_is_not_watched_when_another_catalog_holds_the_tables(monkeypatch):
    monkeypatch.setattr(resolver, "configured_capability_name", lambda *_: "ducklake")
    assert NessieResourceProvider().get_event_sources() == []


def test_probe_statuses(monkeypatch):
    source = event_source.NessieRefHealthSource()
    monkeypatch.setattr(event_source, "project_env_value", lambda name: None)
    probe = asyncio.run(source.probe_ref("main"))
    assert (probe.status, probe.observed) == ("unknown", False)

    monkeypatch.setattr(event_source, "project_env_value", lambda name: "http://nessie/api/v2")
    healthy = {"status_code": 200, "json": {"reference": {"type": "BRANCH", "name": "main"}}}
    for response, ref, expected in (
        (healthy, "main", "healthy"),
        (healthy, "other", "unavailable"),
        ({"status_code": 404}, "main", "unhealthy"),
        (httpx.ConnectError("offline"), "main", "unavailable"),
    ):
        monkeypatch.setattr(event_source, "_http_client", _client(response))
        assert asyncio.run(source.probe_ref(ref)).status == expected

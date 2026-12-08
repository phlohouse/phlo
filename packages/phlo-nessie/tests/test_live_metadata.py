"""Nessie answers which table metadata any reference can still read."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from phlo.capabilities import CatalogLiveMetadata
from phlo_nessie.resource import NessieResource
from phlo_nessie.resource_provider import NessieResourceProvider

LOCATION = "s3://lake/warehouse/raw/events_1"
NOW = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)


def _meta(name: str) -> str:
    return f"{LOCATION}/metadata/{name}.metadata.json"


def _put(location: str) -> dict:
    return {"type": "PUT", "content": {"type": "ICEBERG_TABLE", "metadataLocation": location}}


def _commit(commit_hash: str, age: timedelta, *operations: dict) -> dict:
    return {
        "commitMeta": {"hash": commit_hash, "commitTime": (NOW - age).isoformat()},
        "operations": list(operations),
    }


class _Response:
    def __init__(self, payload: dict) -> None:
        self.payload = payload
        self.status_code = 200

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return self.payload


@pytest.fixture
def nessie(monkeypatch):
    pages: dict[str, list[dict]] = {}
    resource = NessieResource("http://nessie:19120")

    def request(method, url, *, retry=True, **kwargs):
        path = url.removeprefix("http://nessie:19120")
        token = (kwargs.get("params") or {}).get("page-token")
        page = pages[path][int(token or 0)]
        return _Response(page)

    monkeypatch.setattr(resource, "_request", request)
    return resource, pages


def _entries(*locations: str) -> list[dict]:
    return [
        {
            "entries": [
                {"content": {"type": "ICEBERG_TABLE", "metadataLocation": loc}} for loc in locations
            ],
            "hasMore": False,
        }
    ]


def test_heads_window_commits_and_the_state_at_the_cutoff_are_live(nessie) -> None:
    resource, pages = nessie
    pages["/api/v2/trees"] = [
        {"references": [{"name": "main", "hash": "m3"}], "hasMore": True, "token": "1"},
        {"references": [{"name": "wap/run-1", "hash": "w1"}], "hasMore": False},
    ]
    pages["/api/v2/trees/main@m3/history"] = [
        {
            "logEntries": [
                _commit("m3", timedelta(hours=1), _put(_meta("v3"))),
                _commit("m2", timedelta(hours=5), _put(_meta("v2"))),
            ],
            "hasMore": True,
            "token": "1",
        },
        {
            "logEntries": [
                _commit("m1", timedelta(days=3), _put(_meta("v1"))),
                _commit("m0", timedelta(days=9), _put(_meta("v0"))),
            ],
            "hasMore": False,
        },
    ]
    pages["/api/v2/trees/main@m3/entries"] = _entries(_meta("v3"))
    pages["/api/v2/trees/main@m1/entries"] = _entries(_meta("v1"), "s3://lake/other/x.json")
    pages["/api/v2/trees/wap%2Frun-1@w1/history"] = [
        {"logEntries": [_commit("w1", timedelta(days=30), _put(_meta("w")))], "hasMore": False}
    ]
    pages["/api/v2/trees/wap%2Frun-1@w1/entries"] = _entries(_meta("w"))

    live = resource.live_metadata_locations(table_location=LOCATION, since=NOW - timedelta(days=1))

    # v0 is only reachable through history older than the cutoff state (v1).
    assert live == sorted([_meta("v1"), _meta("v2"), _meta("v3"), _meta("w")])


def test_a_location_prefix_does_not_match_a_sibling_table(nessie) -> None:
    resource, pages = nessie
    pages["/api/v2/trees"] = [{"references": [{"name": "main", "hash": "h"}], "hasMore": False}]
    pages["/api/v2/trees/main@h/history"] = [
        {"logEntries": [_commit("h", timedelta(days=9))], "hasMore": False}
    ]
    pages["/api/v2/trees/main@h/entries"] = _entries(
        _meta("v1"), "s3a://lake/warehouse/raw/events_10/metadata/v1.metadata.json"
    )

    assert resource.live_metadata_locations(table_location=LOCATION, since=NOW) == [_meta("v1")]


def test_a_broken_page_token_raises_instead_of_answering_partially(nessie) -> None:
    resource, pages = nessie
    pages["/api/v2/trees"] = [{"references": [], "hasMore": True, "token": None}]

    with pytest.raises(RuntimeError, match="page token"):
        resource.live_metadata_locations(table_location=LOCATION, since=NOW)


def test_the_catalog_capability_declares_refs_and_answers_live_metadata() -> None:
    [spec] = NessieResourceProvider().get_catalogs()
    assert spec.support.supports_refs is True
    assert isinstance(spec.provider, CatalogLiveMetadata)

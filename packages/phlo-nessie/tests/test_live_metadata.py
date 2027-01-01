"""Nessie answers which table metadata any reference can still read."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
import requests
from phlo.capabilities import CatalogLiveMetadata, CatalogTableVersions, StaleTableRevision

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


@pytest.fixture
def publishing(nessie, monkeypatch):
    """A branch that is published and deleted after the references were listed."""
    resource, pages = nessie
    old = [{"logEntries": [_commit("h", timedelta(days=30))], "hasMore": False}]
    for ref, held in (("main@m0", "v0"), ("main@m1", "w"), ("wap%2Frun@w1", "w")):
        pages[f"/api/v2/trees/{ref}/history"] = old
        pages[f"/api/v2/trees/{ref}/entries"] = _entries(_meta(held))
        pages[f"/api/v2/trees/{ref.split('@')[0]}@h/entries"] = _entries()
    before = [{"name": "main", "hash": "m0"}, {"name": "wap/run", "hash": "w1"}]
    pages["/api/v2/trees"] = [{"references": before, "hasMore": False}]
    answer = resource._request

    def request(method, url, **kwargs):
        if "wap%2Frun@" in url:
            after = [{"name": "main", "hash": "m1"}] if resource.publishes else before
            pages["/api/v2/trees"] = [{"references": after, "hasMore": False}]
            gone = requests.Response()
            gone.status_code = resource.answers
            return gone
        return answer(method, url, **kwargs)

    resource.publishes, resource.answers = True, 404
    monkeypatch.setattr(resource, "_request", request)
    return resource


def test_a_branch_published_while_the_references_are_read_is_still_live(publishing) -> None:
    live = publishing.live_metadata_locations(table_location=LOCATION, since=NOW)
    assert live == [_meta("v0"), _meta("w")]


def test_a_reference_that_never_can_be_read_stops_the_listing(publishing) -> None:
    publishing.publishes = False
    with pytest.raises(RuntimeError, match="kept changing"):
        publishing.live_metadata_locations(table_location=LOCATION, since=NOW)


def test_a_catalogue_that_fails_while_it_lists_is_no_deleted_branch(publishing) -> None:
    publishing.answers = 403
    with pytest.raises(requests.HTTPError):
        publishing.live_metadata_locations(table_location=LOCATION, since=NOW)


def test_the_catalog_capability_declares_refs_and_answers_live_metadata() -> None:
    [spec] = NessieResourceProvider().get_catalogs()
    assert spec.support.supports_refs is True
    assert isinstance(spec.provider, CatalogLiveMetadata)
    assert isinstance(spec.provider, CatalogTableVersions)


def _table(kind: str, name: str, version: int, snapshot: int) -> dict:
    put = _put(_meta(f"v{version}"))["content"] | {"snapshotId": snapshot}
    return {"type": kind, "key": {"elements": ["raw", name]}, "content": put}


def test_table_versions_come_from_the_commit_log(nessie) -> None:
    resource, pages = nessie
    hour = timedelta(hours=1)
    pages["/api/v2/trees/wap%2Frun-1/history"] = [
        {
            "logEntries": [
                _commit("c6", 1 * hour, _table("PUT", "events", 3, 30)),
                # Only the metadata changed: the rows are those of the commit before.
                _commit("c5", 2 * hour, _table("PUT", "events", 2, 20)),
                _commit("c4", 3 * hour, _table("PUT", "events", 1, 20)),
            ],
            "hasMore": True,
            "token": "1",
        },
        {
            "logEntries": [
                _commit("c3", 4 * hour, _table("PUT", "orders", 9, 90)),
                _commit("c2", 5 * hour, _table("PUT", "events", 0, -1)),
                _commit("c1", 6 * hour, _table("DELETE", "events", 0, 0)),
                _commit("c0", 7 * hour, _table("PUT", "events", 8, 80)),
            ],
            "hasMore": False,
        },
    ]

    versions = list(resource.table_versions("raw.events", ref="wap/run-1"))

    assert [(v.commit, v.snapshot_id) for v in versions] == [("c6", 30), ("c5", 20)]
    assert versions[0].metadata_location == _meta("v3")
    assert versions[0].committed_at == NOW - hour


def test_a_commit_resolves_from_its_start_only_when_it_is_the_only_one(nessie) -> None:
    resource, pages = nessie
    age = timedelta(hours=1)
    pages["/api/v2/trees/main/history"] = [
        {"logEntries": [_commit(c, age) for c in ("abc1", "abd2")], "hasMore": False}
    ]

    assert resource.resolve_commit("main", "ABC") == "abc1"
    assert resource.resolve_commit("main", "ab") is None
    assert resource.resolve_commit("main", "ff") is None


def _restorable(monkeypatch, status: int = 200) -> tuple[NessieResource, list[dict]]:
    resource = NessieResource("http://nessie:19120")
    posted: list[dict] = []
    log = {
        "logEntries": [
            _commit("c2", timedelta(hours=1), _table("PUT", "events", 2, 20)),
            _commit("c1", timedelta(hours=2), _table("PUT", "events", 1, 10)),
        ],
        "hasMore": False,
    }

    def request(method, url, *, retry=True, **kwargs):
        if method == "GET":
            assert url.endswith("/trees/dev@c2/history")
            return _Response(log)
        assert url.endswith("/trees/dev@c2/history/commit")
        posted.append(kwargs["json"])
        response = _Response({})
        response.status_code = status
        return response

    monkeypatch.setattr(resource, "_request", request)
    monkeypatch.setattr(resource, "get_branch_hash", lambda _name: "c2")
    return resource, posted


def test_restoring_a_version_commits_its_earlier_content(monkeypatch) -> None:
    resource, posted = _restorable(monkeypatch)

    resource.restore_table_version(
        "raw.events", ref="dev", snapshot_id=10, expected_metadata_location=_meta("v2")
    )

    (operation,) = posted[0]["operations"]
    assert operation["key"] == {"elements": ["raw", "events"]}
    assert operation["content"]["metadataLocation"] == _meta("v1")


def test_restoring_refuses_a_moved_table_and_an_unknown_snapshot(monkeypatch) -> None:
    resource, posted = _restorable(monkeypatch)

    with pytest.raises(StaleTableRevision):
        resource.restore_table_version(
            "raw.events", ref="dev", snapshot_id=10, expected_metadata_location=_meta("v1")
        )
    with pytest.raises(ValueError, match="never had snapshot 99"):
        resource.restore_table_version(
            "raw.events", ref="dev", snapshot_id=99, expected_metadata_location=_meta("v2")
        )
    assert posted == []

    raced, _ = _restorable(monkeypatch, status=409)
    with pytest.raises(StaleTableRevision):
        raced.restore_table_version(
            "raw.events", ref="dev", snapshot_id=10, expected_metadata_location=_meta("v2")
        )

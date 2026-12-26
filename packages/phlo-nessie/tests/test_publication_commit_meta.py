"""Merges Phlo makes record who triggered them and the run, on the commit that publishes."""

from __future__ import annotations

import itertools
import json
from typing import Any
from urllib.parse import unquote, urlparse

import pytest
import requests
from phlo.capabilities.interfaces import CommitMetadata

from phlo_nessie.resource import (
    PUBLISH_BRANCH_PREFIX,
    PUBLISHED_SOURCE_PROPERTY,
    NessieResource,
)

META = CommitMetadata(
    authors=("local:ana",),
    properties={"phlo.run_id": "run-1", "phlo.job": "__ASSET_JOB"},
)


class Nessie:
    """A small model of Nessie refs and commits at the HTTP boundary."""

    def __init__(self, *, merge_parents: list[str] | None = None) -> None:
        # main@T <- staging@S: the run's single data commit on its branch.
        self.commits: dict[str, dict[str, Any]] = {
            "T": {"parents": ["root"], "meta": {}},
            "S": {"parents": ["T"], "meta": {}},
        }
        self.refs = {"main": "T", "pipeline-run-1": "S"}
        self.merge_bodies: list[dict[str, Any]] = []
        self.assignments: list[dict[str, Any]] = []
        self.deleted: list[str] = []
        self.merge_parents = merge_parents
        self._ids = (f"M{n}" for n in itertools.count(1))

    @staticmethod
    def response(status: int, payload: Any) -> requests.Response:
        response = requests.Response()
        response.status_code = status
        response._content = json.dumps(payload).encode()
        return response

    def _entry(self, commit_hash: str) -> dict[str, Any]:
        commit = self.commits[commit_hash]
        return {
            "commitMeta": {
                "hash": commit_hash,
                "parentCommitHashes": commit["parents"],
                "authors": commit["meta"].get("authors", [""]),
                "message": commit["meta"].get("message", ""),
                "allProperties": {k: [v] for k, v in commit["meta"].get("properties", {}).items()},
            },
            "parentCommitHash": commit["parents"][0],
        }

    def get(self, url: str, **kwargs: Any) -> requests.Response:
        path = unquote(urlparse(url).path)
        if path.endswith("/history"):
            ref_at = path.removeprefix("/api/v2/trees/").removesuffix("/history")
            commit_hash = ref_at.split("@", 1)[1]
            entries, current = [], commit_hash
            while current in self.commits:
                entries.append(self._entry(current))
                current = self.commits[current]["parents"][0]
            limit = (kwargs.get("params") or {}).get("max-records", 100)
            return self.response(200, {"logEntries": entries[:limit], "hasMore": False})
        name = path.rsplit("/", 1)[-1]
        if name not in self.refs:
            return self.response(404, {"errorCode": "REFERENCE_NOT_FOUND"})
        return self.response(200, {"hash": self.refs[name]})

    def post(self, url: str, *, json: dict[str, Any], **kwargs: Any) -> requests.Response:
        path = unquote(urlparse(url).path)
        if path == "/api/v2/trees":
            name = kwargs["params"]["name"]
            if name in self.refs:
                return self.response(409, {"errorCode": "REFERENCE_ALREADY_EXISTS"})
            self.refs[name] = json["hash"]
            return self.response(200, {"reference": {"name": name, "hash": json["hash"]}})
        assert path.endswith("/history/merge")
        self.merge_bodies.append(json)
        ref, expected = path.removeprefix("/api/v2/trees/").split("/history")[0].split("@")
        if self.refs[ref] != expected:
            return self.response(409, {"errorCode": "REFERENCE_CONFLICT"})
        merge_hash = next(self._ids)
        meta = json.get("commitMeta") or {"message": json["message"]}
        self.commits[merge_hash] = {
            "parents": self.merge_parents or [expected, json["fromHash"]],
            "meta": meta,
        }
        self.refs[ref] = merge_hash
        return self.response(
            200,
            {"wasApplied": True, "wasSuccessful": True, "resultantTargetHash": merge_hash},
        )

    def put(self, url: str, *, params: dict[str, str], json: dict[str, Any], **kwargs: Any):
        name = unquote(urlparse(url).path).rsplit("/", 1)[-1]
        self.assignments.append(json)
        if params["expectedHash"] != self.refs[name]:
            return self.response(409, {"errorCode": "REFERENCE_CONFLICT"})
        self.refs[name] = json["hash"]
        return self.response(204, {})

    def delete(self, url: str, *, params: dict[str, str], **kwargs: Any) -> requests.Response:
        name = unquote(urlparse(url).path).rsplit("/", 1)[-1]
        if self.refs.get(name) != params["expectedHash"]:
            return self.response(409, {"errorCode": "REFERENCE_CONFLICT"})
        del self.refs[name]
        self.deleted.append(name)
        return self.response(204, {})

    def install(self, monkeypatch: pytest.MonkeyPatch) -> None:
        for method in ("get", "post", "put", "delete"):
            monkeypatch.setattr(requests, method, getattr(self, method))


def _publish(nessie: NessieResource, **kwargs: Any) -> bool:
    return nessie.merge_branch(
        "pipeline-run-1",
        expected_target_hash="T",
        expected_source_hash="S",
        **kwargs,
    )


def test_pinned_publication_lands_on_a_commit_naming_who_and_the_run(monkeypatch):
    server = Nessie()
    server.install(monkeypatch)
    nessie = NessieResource("http://nessie")

    assert _publish(nessie, message="Publish run-1", commit_meta=META)

    published = server.refs["main"]
    commit = server.commits[published]
    # Its first parent is the pinned target (a strict fast-forward) and its
    # second the audited source, so its content is exactly the source's.
    assert commit["parents"] == ["T", "S"]
    assert commit["meta"]["authors"] == ["local:ana"]
    assert commit["meta"]["message"] == "Publish run-1"
    assert commit["meta"]["properties"] == {
        "phlo.run_id": "run-1",
        "phlo.job": "__ASSET_JOB",
        PUBLISHED_SOURCE_PROPERTY: "S",
    }
    assert server.assignments == [
        {"type": "BRANCH", "name": f"{PUBLISH_BRANCH_PREFIX}pipeline-run-1", "hash": published}
    ]
    # The scratch branch is gone; the run's branch is the caller's to clean up.
    assert set(server.refs) == {"main", "pipeline-run-1"}
    assert nessie.published_source_hash("main", published) == "S"


def test_pinned_publication_without_metadata_still_fast_forwards_to_the_source(monkeypatch):
    server = Nessie()
    server.install(monkeypatch)

    assert _publish(NessieResource("http://nessie"))

    assert server.refs["main"] == "S"
    assert server.merge_bodies == []


def test_publication_is_refused_when_the_merge_commit_is_not_exactly_target_plus_source(
    monkeypatch,
):
    server = Nessie(merge_parents=["T", "something-else"])
    server.install(monkeypatch)

    assert not _publish(NessieResource("http://nessie"), commit_meta=META)

    assert server.refs["main"] == "T"
    assert server.assignments == []


def test_publication_starts_again_from_a_scratch_branch_a_lost_attempt_left(monkeypatch):
    server = Nessie()
    server.refs[f"{PUBLISH_BRANCH_PREFIX}pipeline-run-1"] = "S"
    server.install(monkeypatch)

    assert _publish(NessieResource("http://nessie"), commit_meta=META)

    assert server.commits[server.refs["main"]]["parents"] == ["T", "S"]


def test_target_moved_by_another_writer_is_not_overwritten(monkeypatch):
    server = Nessie()
    server.install(monkeypatch)
    real_post = server.post

    def concurrent_writer(url, **kwargs):
        response = real_post(url, **kwargs)
        if url.endswith("/history/merge"):
            server.commits["X"] = {"parents": ["T"], "meta": {}}
            server.refs["main"] = "X"
        return response

    monkeypatch.setattr(requests, "post", concurrent_writer)

    assert not _publish(NessieResource("http://nessie"), commit_meta=META)
    assert server.refs["main"] == "X"


def test_only_a_publication_commit_maps_back_to_its_source(monkeypatch):
    server = Nessie()
    server.commits["forged"] = {
        "parents": ["T", "other"],
        "meta": {"properties": {PUBLISHED_SOURCE_PROPERTY: "S"}},
    }
    server.install(monkeypatch)
    nessie = NessieResource("http://nessie")

    assert nessie.published_source_hash("main", "S") is None
    assert nessie.published_source_hash("main", "forged") is None


def test_plain_merge_records_authors_and_properties(monkeypatch):
    server = Nessie()
    server.install(monkeypatch)

    assert NessieResource("http://nessie").merge_branch(
        "pipeline-run-1", message="Merge for review", commit_meta=META
    )

    assert server.merge_bodies[-1]["commitMeta"] == {
        "message": "Merge for review",
        "authors": ["local:ana"],
        "properties": {"phlo.run_id": "run-1", "phlo.job": "__ASSET_JOB"},
    }


def _commit(commit: str, *parents: str, publishes: str | None = None) -> dict[str, object]:
    properties = {PUBLISHED_SOURCE_PROPERTY: [publishes]} if publishes else {}
    return {
        "commitMeta": {
            "hash": commit,
            "parentCommitHashes": list(parents),
            "allProperties": properties,
        }
    }


@pytest.mark.parametrize(
    ("history", "found"),
    [
        ([_commit("later", "pub"), _commit("pub", "old", "run", publishes="run")], True),
        ([_commit("later", "run"), _commit("run", "old")], True),
        ([_commit("later", "old"), _commit("old", "older")], False),
        # A commit that only claims to publish the run does not count.
        ([_commit("x", "old", "other", publishes="run"), _commit("old", "older")], False),
        ([_commit("unrelated", "root")], None),
    ],
)
def test_the_history_says_whether_a_run_was_published(monkeypatch, history, found) -> None:
    nessie = NessieResource("http://nessie")
    monkeypatch.setattr(nessie, "_paged", lambda path, key, params: iter(history))
    assert nessie.was_published("main", source_hash="run", since_hash="old") is found

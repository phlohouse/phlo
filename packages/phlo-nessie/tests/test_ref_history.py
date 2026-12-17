"""A WAP branch must share history with its target so it can be rebased later."""

from __future__ import annotations

import pytest

from phlo_nessie import hooks
from phlo_nessie.resource import NO_ANCESTOR_HASH, NessieResource


def _resource(monkeypatch, hashes: list[str | None]) -> tuple[NessieResource, list[str]]:
    resource = NessieResource("http://nessie")
    seen = iter(hashes)
    monkeypatch.setattr(resource, "get_branch_hash", lambda ref: next(seen))
    bootstrapped: list[str] = []
    monkeypatch.setattr(
        hooks, "_ensure_bootstrap_commit", lambda url, ref: bootstrapped.append(ref)
    )
    return resource, bootstrapped


def test_a_ref_with_commits_is_left_alone(monkeypatch):
    resource, bootstrapped = _resource(monkeypatch, ["abc"])
    resource.ensure_ref_history("main")
    assert bootstrapped == []


def test_an_empty_ref_gets_a_first_commit(monkeypatch):
    resource, bootstrapped = _resource(monkeypatch, [NO_ANCESTOR_HASH, "first"])
    resource.ensure_ref_history("main")
    assert bootstrapped == ["main"]


def test_a_ref_that_stays_empty_fails_closed(monkeypatch):
    resource, _ = _resource(monkeypatch, [NO_ANCESTOR_HASH, NO_ANCESTOR_HASH])
    with pytest.raises(RuntimeError, match="still has no commits"):
        resource.ensure_ref_history("main")


def test_a_branch_is_created_at_the_given_hash_not_the_ref_head(monkeypatch):
    resource = NessieResource("http://nessie")
    monkeypatch.setattr(resource, "get_branch_hash", lambda ref: "moved-on")
    sent: list[dict] = []

    class _Response:
        status_code = 200

        def json(self):
            return {"hash": "recorded"}

    def request(method, url, json=None, **kwargs):
        sent.append(json)
        return _Response()

    monkeypatch.setattr(resource, "_request", request)

    resource.create_branch("pipeline-run-x", "main", from_hash="recorded")

    assert sent == [{"name": "pipeline-run-x", "type": "BRANCH", "hash": "recorded"}]

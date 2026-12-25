"""Branch names with a slash, and answers that are not "no such branch"."""

from __future__ import annotations

from types import SimpleNamespace
from urllib.parse import unquote

import pytest
import requests

from phlo_nessie import hooks
from phlo_nessie.catalog_scanner import NessieTableScanner
from phlo_nessie.resource import NessieResource


def _answer(status: int, body: dict) -> SimpleNamespace:
    def raise_for_status() -> None:
        if status >= 400:
            raise requests.HTTPError(str(status), response=SimpleNamespace(status_code=status))

    return SimpleNamespace(
        status_code=status, json=lambda: body, text=str(body), raise_for_status=raise_for_status
    )


def test_a_branch_with_a_slash_is_one_path_segment(monkeypatch) -> None:
    """Nessie routes ``tree/{ref}``, so a bare slash is another address and a 404."""
    asked: list[str] = []

    def request(url: str, **_kwargs):
        asked.append(url)
        last = url.rsplit("/", 1)[-1]
        return _answer(*((200, {"hash": "abc"}) if unquote(last) == "feature/x" else (404, {})))

    monkeypatch.setattr(requests, "get", request)
    monkeypatch.setattr(requests, "delete", request)
    nessie = NessieResource("http://nessie:19120")

    assert nessie.get_branch_hash("feature/x") == "abc"
    assert nessie.delete_branch("feature/x") is True
    assert all("feature%2Fx" in url for url in asked)


@pytest.mark.parametrize("status", [401, 403, 500, 503])
def test_an_answer_that_is_not_404_is_not_a_missing_branch(monkeypatch, status: int) -> None:
    monkeypatch.setattr(requests, "get", lambda url, **_kwargs: _answer(status, {}))
    monkeypatch.setattr("phlo_nessie.resource.time", SimpleNamespace(sleep=lambda _seconds: None))

    with pytest.raises(requests.HTTPError, match=str(status)):
        NessieResource("http://nessie:19120").get_branch_hash("main")


def test_the_first_commit_of_a_branch_with_a_slash(monkeypatch) -> None:
    asked: list[str] = []
    answers = {
        "log": {"logEntries": []},
        "config": {"defaults": {"prefix": "feature%2Fx%7Cwarehouse"}},
    }

    def get_json(url: str) -> dict:
        asked.append(url)
        return answers["config" if "/config" in url else "log"]

    monkeypatch.setattr(hooks, "_get_json", get_json)
    monkeypatch.setattr(hooks, "_post_json", lambda url, payload: asked.append(url) or {})
    monkeypatch.setattr(hooks, "_delete", lambda url: asked.append(url) or 204)
    hooks._ensure_bootstrap_commit("http://nessie:19120", "feature/x")

    assert asked
    assert not [url for url in asked if "feature/x" in url]


def test_the_scanner_asks_below_the_prefix_the_catalog_gives(monkeypatch) -> None:
    """Nessie serves ``/v1/{prefix}/namespaces`` and answers 404 without the prefix."""
    base = "http://nessie:19120/iceberg"
    served = {
        f"{base}/main/v1/config": {
            "defaults": {"prefix": "main%7Cwarehouse"},
            "overrides": {"uri": f"{base}/"},
        },
        f"{base}/v1/main%7Cwarehouse/namespaces": {"namespaces": [["raw"]]},
    }
    tables = f"{base}/v1/main%7Cwarehouse/namespaces/raw/tables"

    def request(method: str, url: str, params=None, **_kwargs):
        if url == tables:
            page = {"identifiers": [{"namespace": ["raw"], "name": "a"}], "next-page-token": "t"}
            if (params or {}).get("pageToken") == "t":
                page = {"identifiers": [{"namespace": ["raw"], "name": "b"}]}
            return _answer(200, page)
        return _answer(200, served[url]) if url in served else _answer(404, {})

    monkeypatch.setattr("phlo_nessie.catalog_scanner.requests.request", request)
    scanner = NessieTableScanner(f"{base}/main")

    assert scanner.scan_all_tables() == {"raw": [{"name": "a"}, {"name": "b"}]}
    assert scanner._scan_fallback_used is False

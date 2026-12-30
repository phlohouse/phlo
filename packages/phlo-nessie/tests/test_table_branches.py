"""What Nessie answers becomes the shared words for branches, or a refusal that says why."""

from __future__ import annotations

import asyncio
from typing import Any

import httpx
import pytest
from phlo.capabilities.table_branches import (
    BranchAnswerUnreadable,
    BranchesUnavailable,
    BranchMissing,
    BranchMoved,
    BranchPoint,
    BranchRefused,
    KeepsBranches,
)

from phlo_nessie import table_branches
from phlo_nessie.resource import NessieResource
from phlo_nessie.table_branches import NessieBranches

MAIN = BranchPoint("release/1", "bb", "BRANCH")
DEV = BranchPoint("dev-a", "aa", "BRANCH")


@pytest.fixture
def branches(monkeypatch: pytest.MonkeyPatch) -> NessieBranches:
    monkeypatch.delenv("NESSIE_URL", raising=False)
    monkeypatch.setattr(table_branches, "project_env_value", lambda _: None)
    return NessieBranches("http://nessie/api/v2/")


@pytest.fixture
def ask(monkeypatch: pytest.MonkeyPatch, branches: NessieBranches) -> Any:
    """Ask Nessie something and choose what it answers."""

    def asked(answer: Any, **options: Any) -> Any:
        def respond(request: httpx.Request) -> httpx.Response:
            assert str(request.url) == "http://nessie/api/v2/trees"
            if isinstance(answer, Exception):
                raise answer
            return answer

        transport = httpx.MockTransport(respond)
        monkeypatch.setattr(
            table_branches, "_client", lambda: httpx.AsyncClient(transport=transport)
        )
        return asyncio.run(branches._ask("GET", "/api/v2/trees", **options))

    return asked


def answers(monkeypatch: pytest.MonkeyPatch, *given: Any) -> list[Any]:
    """Give these answers in turn, and keep what was asked."""
    asked: list[Any] = []
    left = iter(given)

    async def nessie(method: str, path: str, **options: Any) -> Any:
        asked.append((method, path, options))
        return next(left)

    monkeypatch.setattr(NessieBranches, "_ask", staticmethod(nessie))
    return asked


def test_the_catalogue_offers_its_branches() -> None:
    resource = NessieResource()
    assert isinstance(resource, KeepsBranches)
    assert resource.table_branches().title == "Nessie"


def test_what_nessie_answers(ask) -> None:
    assert ask(httpx.Response(200, json={"a": 1})) == {"a": 1}
    assert ask(httpx.Response(200, json=[1])) == [1]
    assert ask(httpx.Response(204)) == {}
    assert ask(httpx.Response(200)) == {}
    assert ask(httpx.Response(404), allow_not_found=True) is None


@pytest.mark.parametrize(
    ("answer", "error"),
    [
        (httpx.ConnectError("gone"), BranchesUnavailable),
        (httpx.Response(500), BranchesUnavailable),
        (httpx.Response(404), BranchMissing),
        (httpx.Response(409), BranchMoved),
        (httpx.Response(412), BranchMoved),
        (httpx.Response(400), BranchRefused),
        (httpx.Response(200, text="{"), BranchAnswerUnreadable),
        (httpx.Response(200, json=3), BranchAnswerUnreadable),
    ],
)
def test_what_a_refusal_of_nessie_becomes(ask, answer, error) -> None:
    with pytest.raises(error):
        ask(answer)


@pytest.mark.parametrize(
    "configured", ["http://n", "http://n/", "http://n/api/v1", "http://n/api/v2/"]
)
def test_the_address_of_nessie(monkeypatch, configured) -> None:
    monkeypatch.setattr(table_branches, "project_env_value", lambda _: configured)
    assert NessieBranches("http://other")._base_url() == "http://n"


def test_every_branch_and_tag_is_listed(monkeypatch, branches) -> None:
    rows = [
        {"name": "main", "type": "BRANCH", "hash": "a"},
        {"name": "v1", "type": "TAG", "hash": "b"},
    ]
    answers(monkeypatch, {"references": rows}, {"references": rows[:1], "hasMore": True})
    found = asyncio.run(branches.points())
    assert found.complete
    assert [(item.name, item.kind) for item in found.items] == [("main", "BRANCH"), ("v1", "TAG")]
    assert not asyncio.run(branches.points()).complete


@pytest.mark.parametrize(
    "rows",
    [
        None,
        [1],
        [{"name": "main", "type": "BRANCH", "hash": ""}],
        [{"name": "main", "type": "OTHER", "hash": "a"}],
        [{"name": "main", "type": "BRANCH", "hash": "a"}] * 2,
    ],
)
def test_a_list_that_makes_no_sense_is_refused(monkeypatch, branches, rows) -> None:
    answers(monkeypatch, {"references": rows})
    with pytest.raises(BranchAnswerUnreadable):
        asyncio.run(branches.points())


def test_history_is_read_in_pages_of_the_same_revision(monkeypatch, branches) -> None:
    commits = [f"c{at}" for at in range(250)]
    asked: list[Any] = []

    async def nessie(_method: str, path: str, *, params: dict[str, Any]) -> Any:
        asked.append((path, params["max-records"]))
        start = int(params.get("page-token", 0))
        page = commits[start : start + params["max-records"]]
        end = start + len(page)
        return {
            "logEntries": [{"commitMeta": {"hash": name}} for name in page],
            "hasMore": end < len(commits),
            "token": str(end),
        }

    monkeypatch.setattr(NessieBranches, "_ask", staticmethod(nessie))
    found = asyncio.run(branches.history(MAIN, limit=250))
    assert [commit.revision for commit in found] == commits
    assert asked == [
        ("/api/v2/trees/release%2F1@bb/history", 100),
        ("/api/v2/trees/release%2F1@bb/history", 100),
        ("/api/v2/trees/release%2F1@bb/history", 50),
    ]


@pytest.mark.parametrize("fault", ["the same cursor", "the same change"])
def test_history_that_goes_in_circles_is_refused(monkeypatch, branches, fault) -> None:
    def page(at: int) -> dict[str, Any]:
        same = fault == "the same change"
        return {
            "logEntries": [{"commitMeta": {"hash": "same" if same else f"c{at}"}}],
            "hasMore": True,
            "token": str(at) if same else "loop",
        }

    answers(monkeypatch, *map(page, range(5)))
    with pytest.raises(BranchAnswerUnreadable):
        asyncio.run(branches.history(MAIN, limit=10))


@pytest.mark.parametrize(
    ("meta", "author"),
    [
        ({"authors": ["maya@example.com"], "committer": ""}, "maya@example.com"),
        ({"author": "maya@example.com"}, "maya@example.com"),
        ({"authors": []}, None),
    ],
)
def test_a_change_names_the_person_that_nessie_lists_as_its_author(meta, author) -> None:
    assert table_branches._commit({"commitMeta": {"hash": "a", **meta}}).author == author


def test_the_tables_that_two_branches_both_changed() -> None:
    def details(*keys: Any) -> dict[str, Any]:
        return {"details": [{"conflict": {"key": {"elements": key}}} for key in keys]}

    conflicts = table_branches._conflicts
    assert conflicts(details(["raw", "b"], ["raw", "a"], ["raw", "b"])) == ("raw.a", "raw.b")
    assert conflicts({"details": [{"key": {"elements": ["raw", "c"]}, "conflict": {}}]}) == (
        "raw.c",
    )
    assert conflicts({"details": [{"key": {"elements": ["raw", "d"]}}, "nonsense"]}) == ()
    assert conflicts({}) == ()
    for wrong in (None, [], [""], [1]):
        with pytest.raises(BranchAnswerUnreadable):
            conflicts(details(wrong))


def test_what_a_merge_sends(monkeypatch, branches) -> None:
    done = {"wasApplied": True, "wasSuccessful": True, "resultantTargetHash": "cc"}
    asked = answers(monkeypatch, {"wasSuccessful": True}, done)
    trial = asyncio.run(branches.merge(DEV, MAIN, message="m", only_try=True))
    real = asyncio.run(branches.merge(DEV, MAIN, message="m", only_try=False, authors=("ann",)))
    sent = [(method, path, options["body"]) for method, path, options in asked]
    assert (trial.succeeded, trial.applied, real.applied, real.revision) == (
        True,
        False,
        True,
        "cc",
    )
    [(method, path, first), (_, _, second)] = sent
    assert (method, path) == ("POST", "/api/v2/trees/release%2F1@bb/history/merge")
    assert (first["fromRefName"], first["fromHash"], first["isDryRun"]) == ("dev-a", "aa", True)
    assert "commitMeta" not in first and "keyMergeModes" not in first
    assert second["isDryRun"] is False
    assert second["commitMeta"] == {"message": "m", "authors": ["ann"], "properties": {}}


@pytest.mark.parametrize("answer", [None, {"name": "dev-a", "type": "TAG", "hash": "bb"}])
def test_a_branch_that_nessie_did_not_make_is_not_used(monkeypatch, branches, answer) -> None:
    answers(monkeypatch, {}, answer)
    with pytest.raises(BranchesUnavailable, match="did not confirm"):
        asyncio.run(branches.create("dev-a", MAIN))


def test_an_update_that_does_not_fit_leaves_the_branch_alone(monkeypatch, branches) -> None:
    scratch = {"name": "scratch", "type": "BRANCH", "hash": "bb"}
    asked = answers(
        monkeypatch,
        {},
        scratch,
        {"wasSuccessful": False, "details": [{"conflict": {"key": {"elements": ["a", "b"]}}}]},
        scratch,
        {},
    )
    result = asyncio.run(branches.update(DEV, MAIN, revisions=["aa"], scratch="scratch"))
    assert (result.succeeded, result.conflicts) == (False, ("a.b",))
    assert [method for method, _, _ in asked] == ["POST", "GET", "POST", "GET", "DELETE"]

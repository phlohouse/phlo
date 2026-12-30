"""Branches: each change that is refused leaves both branches as they were."""

from __future__ import annotations

import base64
import json
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import HTTPException
from phlo.capabilities import AuthPrincipal
from phlo.capabilities.orchestrator_reads import FEATURE_LAUNCH
from phlo.capabilities.table_branches import BranchResult
from phlo_nessie.table_branches import NessieBranches
from test_v1_branches import _enable_branch_mutations, _passing_checks
from test_v1_branches import branch_api as branch_api

from phlo_api import merge_decisions
from phlo_api.api import v1_admin_identity, v1_jobs
from phlo_api.api import v1_branches as branches
from phlo_api.api.v1_branches import BranchCheck, BranchReference
from phlo_api.errors import BackendUnavailableError, BadGatewayError
from phlo_api.v1_contract import EnvironmentTarget

HERE = "/api/v1/branches"
TARGET = EnvironmentTarget(dagster_location="prod_loc", nessie_ref="main")


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


class Api:
    """The API over a Nessie whose answers a test may change."""

    def __init__(self, client: Any, calls: Any, monkeypatch: pytest.MonkeyPatch) -> None:
        self.client, self.calls = client, calls
        self.changes: list[Callable[[str, str, Any], Any]] = []
        nessie = NessieBranches._ask

        async def answer(method: str, path: str, **more: Any) -> Any:
            said = await nessie(method, path, **more)
            for change in self.changes:
                said = change(method, path, said)
            return said

        monkeypatch.setattr(NessieBranches, "_ask", staticmethod(answer))

    def answers(self, ending: str, said: Any, method: str = "GET") -> None:
        """Say this for a path that holds ``ending``."""
        self.changes = [
            lambda verb, path, real: said if verb == method and ending in path else real
        ]

    def ask(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        return self.client.request(
            method, f"{HERE}{path}?env=prod", headers={"Idempotency-Key": "k"}, json=body
        )

    def heads(self) -> dict[str, str]:
        self.changes = []
        found = self.client.get(f"{HERE}/refs?env=prod").json()["items"]
        return {item["name"]: item["hash"] for item in found}


HEADS = {"main": "p3", "prod-feature": "p2", "prod-target": "p1", "prod-release": "p2"}


@pytest.fixture
def api(branch_api: Any, monkeypatch: pytest.MonkeyPatch) -> Api:
    _enable_branch_mutations(monkeypatch)

    async def checks(**_more: Any) -> list[BranchCheck]:
        return _passing_checks()

    monkeypatch.setattr(branches, "_premerge_checks", checks)
    monkeypatch.setattr(v1_admin_identity, "_authority", object)
    monkeypatch.setattr(v1_admin_identity, "_consume_signature", lambda *_a, **_k: None)
    monkeypatch.setattr(v1_admin_identity, "_action_audit", lambda **_k: None)
    return Api(*branch_api, monkeypatch)


def _rebase(**changes: Any) -> dict[str, Any]:
    known = {
        "target": "prod-target",
        "expected_source_hash": "p2",
        "expected_target_hash": "p1",
    }
    return {**known, **changes}


def _merge(**changes: Any) -> dict[str, Any]:
    known = {
        "target": "main",
        "expected_source_hash": "p2",
        "expected_target_hash": "p3",
        "signature_id": "s",
        "message": "Reviewed",
    }
    return {**known, **changes}


def _trial(**changes: Any) -> dict[str, Any]:
    known = {
        "target": "main",
        "expected_source_hash": "p2",
        "expected_target_hash": "p3",
        "message": "Try",
    }
    return {**known, **changes}


def _changes(api: Api) -> list[str]:
    """What was asked of Nessie that writes, trials left out."""
    return [
        f"{method} {path}"
        for method, path, _params, body in api.calls["requests"]
        if method != "GET" and not (body or {}).get("isDryRun")
    ]


@pytest.mark.parametrize(
    ("method", "path", "body", "status"),
    [
        ("POST", "", {"name": "prod-feature"}, 409),
        ("POST", "", {"name": "prod-new", "from_ref": "candidate"}, 404),
        ("POST", "", {"name": "prod-new", "from_ref": "prod-gone"}, 404),
        ("POST", "", {"name": "staging-new"}, 422),
        ("POST", "", {"name": "prod-a b"}, 422),
        ("DELETE", "/prod-feature", {"expected_hash": "old"}, 409),
        ("DELETE", "/prod-gone", {"expected_hash": "old"}, 404),
        ("DELETE", "/prod-release", {"expected_hash": "p2"}, 422),
        ("DELETE", "/main", {"expected_hash": "p3"}, 422),
        ("DELETE", "/staging-feature", {"expected_hash": "s1"}, 422),
        ("POST", "/prod-feature/rebase", _rebase(target="candidate"), 404),
        ("POST", "/prod-feature/rebase", _rebase(expected_source_hash="old"), 409),
        ("POST", "/prod-feature/rebase", _rebase(expected_target_hash="old"), 409),
        ("POST", "/prod-release/rebase", _rebase(), 422),
        ("POST", "/prod-feature/trial-merge", _trial(expected_source_hash="old"), 409),
        ("POST", "/prod-feature/trial-merge", _trial(expected_target_hash="old"), 409),
        ("POST", "/prod-feature/checks", {"expected_hash": "old"}, 409),
        ("POST", "/prod-feature/merge", _merge(expected_source_hash="old"), 409),
        ("POST", "/prod-feature/merge", _merge(expected_target_hash="old"), 409),
        ("POST", "/prod-feature/merge", _merge(target="prod-release"), 422),
    ],
)
def test_what_does_not_fit_changes_nothing(
    api: Api, method: str, path: str, body: dict[str, Any], status: int
) -> None:
    refused = api.ask(method, path, body)
    assert refused.status_code == status, refused.text
    assert _changes(api) == [] and api.heads() == HEADS


@pytest.mark.parametrize("key", [None, " ", "k" * 201])
def test_a_change_needs_a_key(api: Api, key: str | None) -> None:
    with pytest.raises(HTTPException, match="422"):
        branches._require_action_key(key)
    assert branches._require_action_key("k" * 200)


def test_the_branches_leave_the_tags_out(api: Api) -> None:
    listed = api.client.get(f"{HERE}?env=prod").json()["items"]
    assert {item["name"]: item["protected"] for item in listed} == {
        "main": True,
        "prod-feature": False,
        "prod-target": False,
    }


def test_a_branch_without_commits_of_its_own_is_moved_forward(api: Api) -> None:
    body = _rebase(target="main", expected_target_hash="p3")
    done = api.ask("POST", "/prod-feature/rebase", body).json()
    assert (done["status"], done["resulting_hash"], done["details"]["mode"]) == (
        "succeeded",
        "p3",
        "fast_forward",
    )
    assert _changes(api) == ["PUT /api/v1/trees/branch/prod-feature"]
    assert api.heads() == {**HEADS, "prod-feature": "p3"}


def test_a_provider_that_cannot_move_a_branch_is_asked_to_update_it(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[Any] = []

    async def update(_self: Any, branch: Any, onto: Any, *, revisions: Any, scratch: str) -> Any:
        asked.append((branch.name, onto.name, list(revisions)))
        return BranchResult(succeeded=True, applied=False)

    monkeypatch.setattr(NessieBranches, "actions", frozenset({"update"}))
    monkeypatch.setattr(NessieBranches, "update", update)
    body = _rebase(target="main", expected_target_hash="p3")
    api.ask("POST", "/prod-feature/rebase", body)
    assert asked == [("prod-feature", "main", [])]
    assert _changes(api) == []


@pytest.mark.parametrize(
    ("ending", "method", "said", "status"),
    [
        ("/transplant", "POST", {"wasSuccessful": False, "wasApplied": False}, "conflict"),
        ("/transplant", "POST", {"wasSuccessful": True, "wasApplied": False}, "conflict"),
        ("/transplant", "POST", {"wasSuccessful": True, "wasApplied": True}, 502),
        ("/transplant", "POST", [], 502),
    ],
)
def test_a_rebase_that_did_not_apply_leaves_the_branch(
    api: Api, ending: str, method: str, said: Any, status: str | int
) -> None:
    api.answers(ending, said, method)
    done = api.ask("POST", "/prod-feature/rebase", _rebase())
    if status == "conflict":
        assert (done.status_code, done.json()["status"]) == (200, "conflict")
        assert done.json()["resulting_hash"] is None
    else:
        assert done.status_code == status
    assert api.heads() == HEADS  # The branch it was tried on is gone too.


def test_branches_that_share_nothing_are_not_rebased(api: Api) -> None:
    entry = {"commitMeta": {"hash": "elsewhere", "parentCommitHashes": []}}
    api.answers("/api/v2/trees/prod-target@p1/history", {"logEntries": [entry], "hasMore": False})
    refused = api.ask("POST", "/prod-feature/rebase", _rebase())
    assert refused.status_code == 409 and "no known common ancestor" in refused.text
    compared = api.client.get(f"{HERE}/prod-feature/compare?env=prod&target=prod-target").json()
    assert (compared["status"], compared["ahead"], compared["behind"], compared["merged"]) == (
        "unavailable",
        None,
        None,
        False,
    )
    assert _changes(api) == []


def test_a_change_that_nessie_does_not_confirm_is_a_failure(api: Api) -> None:
    after: list[str] = []

    def moved(method: str, path: str, real: Any) -> Any:
        if method != "GET":
            after.append(path)
        same = path.endswith("/tree/prod-feature") and after
        return {"name": "prod-feature", "type": "BRANCH", "hash": "p0"} if same else real

    api.changes = [moved]
    deleted = api.ask("DELETE", "/prod-feature", {"expected_hash": "p2"})
    assert deleted.status_code == 503 and "did not confirm" in deleted.text


@pytest.mark.parametrize(
    "said",
    [
        {"wasApplied": False, "wasSuccessful": True},
        {"wasApplied": True, "wasSuccessful": False},
        {"wasApplied": True, "wasSuccessful": True, "resultantTargetHash": "other"},
    ],
)
def test_a_merge_that_nessie_does_not_confirm_is_a_failure(api: Api, said: Any) -> None:
    trials: list[str] = []

    def second(method: str, path: str, real: Any) -> Any:
        if path.endswith("/history/merge"):
            trials.append(path)
        return said if path.endswith("/history/merge") and len(trials) == 2 else real

    api.changes = [second]
    assert api.ask("POST", "/prod-feature/merge", _merge()).status_code == 503


CONFLICT = {
    "wasSuccessful": True,
    "details": [
        "odd",
        {"conflict": None},
        {"conflict": {"key": {"elements": ["orders", "b"]}}},
        {"key": {"elements": ["orders", "a"]}, "conflict": {}},
    ],
}


@pytest.mark.parametrize(
    ("said", "conflicts"),
    [(CONFLICT, ["orders.a", "orders.b"]), ({"wasSuccessful": False, "details": []}, [])],
)
@pytest.mark.parametrize("command", ["merge", "trial-merge"])
def test_a_merge_with_conflicts_is_not_done(
    api: Api, monkeypatch: pytest.MonkeyPatch, command: str, said: Any, conflicts: list[str]
) -> None:
    api.answers("/history/merge", said, "POST")
    monkeypatch.setattr(merge_decisions, "load", lambda *_: [])
    body = _merge() if command == "merge" else _trial()
    done = api.ask("POST", f"/prod-feature/{command}", body)
    assert done.status_code == 200, done.text
    assert (done.json()["status"], done.json()["details"]["conflicts"]) == ("conflict", conflicts)
    assert _changes(api) == [] and api.heads() == HEADS


def test_a_trial_says_what_to_sign(api: Api) -> None:
    done = api.ask("POST", "/prod-feature/trial-merge", _trial()).json()
    assert (done["status"], done["resulting_hash"]) == ("succeeded", None)
    assert done["details"]["signature_target_version"] == "p2:p3"
    assert [item["name"] for item in done["details"]["checks"]] == ["tests", "contracts", "audits"]
    assert _changes(api) == []


@pytest.mark.parametrize("command", ["merge", "trial-merge"])
@pytest.mark.parametrize("missing", [False, True])
def test_a_merge_waits_for_all_three_checks(
    api: Api, monkeypatch: pytest.MonkeyPatch, command: str, missing: bool
) -> None:
    async def checks(**_more: Any) -> list[BranchCheck]:
        found = _passing_checks()
        if missing:
            return found[:2]
        return [*found[:2], found[2].model_copy(update={"status": "failed"})]

    monkeypatch.setattr(branches, "_premerge_checks", checks)
    body = _merge() if command == "merge" else _trial()
    done = api.ask("POST", f"/prod-feature/{command}", body).json()
    assert done["status"] == "conflict" and len(done["details"]["checks"]) == (2 if missing else 3)
    assert not [path for path in api.calls["paths"] if path.endswith("/history/merge")]
    asked = api.ask("POST", "/prod-feature/checks", {"expected_hash": "p2"}).json()
    assert asked["passed"] is False


def test_the_checks_of_a_branch(api: Api) -> None:
    done = api.ask("POST", "/prod-feature/checks", {"expected_hash": "p2"})
    assert done.status_code == 200, done.text
    assert done.json()["passed"] is True
    assert [item["status"] for item in done.json()["items"]] == ["passed"] * 3


def test_a_branch_that_moved_during_its_checks_is_not_merged(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def checks(**_more: Any) -> list[BranchCheck]:
        await NessieBranches._ask(
            "PUT", "/api/v1/trees/branch/main", params={}, body={"hash": "p9"}
        )
        return _passing_checks()

    monkeypatch.setattr(branches, "_premerge_checks", checks)
    refused = api.ask("POST", "/prod-feature/merge", _merge())
    assert refused.status_code == 409 and "during pre-merge checks" in refused.text
    assert _changes(api) == ["PUT /api/v1/trees/branch/main"]


# --- answers of Nessie that are not trusted ----------------------------------------------------


@pytest.mark.parametrize(
    ("path", "ending", "said"),
    [
        ("/refs", "/api/v1/trees", []),
        ("/refs", "/api/v1/trees", {"references": None}),
        ("/refs", "/api/v1/trees", {"references": [{"name": "main"}] * 10_001}),
        ("/refs", "/api/v1/trees", {"references": [{"name": "main", "type": "X", "hash": "p"}]}),
        ("/refs", "/api/v1/trees", {"references": [{"name": "main", "type": "TAG", "hash": ""}]}),
        ("/main", "/tree/main", {"name": "other", "type": "BRANCH", "hash": "p"}),
        ("/main", "/tree/main", {"name": "main", "type": "BRANCH"}),
        ("/main", "/tree/main", {"name": 1, "type": "BRANCH", "hash": "p"}),
        ("/main/commits", "/history", []),
        ("/main/commits", "/history", {"logEntries": None}),
        ("/main/commits", "/history", {"logEntries": ["x"]}),
        ("/main/commits", "/history", {"logEntries": [{"commitMeta": None}]}),
        ("/main/commits", "/history", {"logEntries": [{"commitMeta": {"hash": ""}}]}),
        ("/main/commits", "/history", {"logEntries": [{"commitMeta": {"hash": "a"}}] * 2}),
        (
            "/main/commits",
            "/history",
            {"logEntries": [{"commitMeta": {"hash": "a", "parentCommitHashes": "b"}}]},
        ),
        (
            "/main/commits",
            "/history",
            {"logEntries": [{"commitMeta": {"hash": "a", "parentCommitHashes": [1]}}]},
        ),
        ("/main/commits", "/history", {"logEntries": [], "hasMore": True, "token": ""}),
        ("/main/commits", "/history", {"logEntries": [], "hasMore": True, "token": "t" * 4097}),
        ("/prod-feature/diff", "/diff/", []),
        ("/prod-feature/diff", "/diff/", {"diffs": None}),
        ("/prod-feature/diff", "/diff/", {"diffs": [{"key": None}]}),
        ("/prod-feature/diff", "/diff/", {"diffs": [{"key": {"elements": []}}]}),
        ("/prod-feature/diff", "/diff/", {"diffs": [{"key": {"elements": ["a", ""]}}]}),
        ("/prod-feature/diff", "/diff/", {"diffs": [{"key": {"elements": ["a"]}, "from": "x"}]}),
    ],
)
def test_an_answer_that_is_not_well_formed_is_not_shown(
    api: Api, path: str, ending: str, said: Any
) -> None:
    where = f"{HERE}{path}?env=prod" + ("&target=main" if "diff" in path else "")
    assert api.client.get(where).status_code == 200
    api.answers(ending, said)
    assert api.client.get(where).status_code == 502


def test_a_commit_is_shown_with_who_and_when(api: Api) -> None:
    meta = {
        "hash": "a",
        "message": "Load",
        "authors": ["ana"],
        "committer": "phlo",
        "commitTime": "2026-01-01T00:00:00Z",
    }
    entries = [
        {"commitMeta": meta, "parentCommitHash": "b"},
        {"commitMeta": {"hash": "b", "message": 1, "committer": 2, "commitTime": 3}},
    ]
    api.answers("/history", {"logEntries": entries, "hasMore": False})
    first, second = api.client.get(f"{HERE}/main/commits?env=prod").json()["items"]
    assert (first["message"], first["author"], first["committer"]) == ("Load", "ana", "phlo")
    assert first["parent_hashes"] == ["b"] and first["committed_at"].startswith("2026-01-01")
    assert second["parent_hashes"] == []
    assert {second[name] for name in ("message", "author", "committer", "committed_at")} == {None}


def test_a_place_in_the_commits_belongs_to_one_head(api: Api) -> None:
    def after(**changes: Any) -> int:
        place = {"env": "prod", "branch": "main", "head": "p3", "after": "p2", **changes}
        cursor = base64.urlsafe_b64encode(json.dumps(place).encode()).decode().rstrip("=")
        return api.client.get(f"{HERE}/main/commits?env=prod&after={cursor}").status_code

    assert after() == 200
    for changed in ({"env": "x"}, {"branch": "x"}, {"head": "x"}, {"after": 1}, {"after": "x"}):
        assert after(**changed) == 400


# --- the jobs that check a branch --------------------------------------------------------------

JOBS = {"tests": "t", "contracts": "c", "audits": "a"}


def _configured(monkeypatch: pytest.MonkeyPatch, value: Any) -> dict[str, str]:
    raw = value if value is None or isinstance(value, str) else json.dumps(value)
    monkeypatch.setattr(
        branches,
        "get_process_settings",
        lambda: SimpleNamespace(phlo_v1_branch_check_jobs=raw),
    )
    return branches._check_job_names("prod")


def test_the_check_jobs_are_named_for_every_environment(
    branch_api: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _configured(monkeypatch, {"prod": JOBS, "staging": JOBS}) == JOBS
    for wrong in (
        None,
        "{",
        " " * 16_385,
        [],
        {"prod": JOBS},
        {"staging": JOBS},
        {"prod": [], "staging": JOBS},
        {"prod": {"tests": "t"}, "staging": JOBS},
        {"prod": {**JOBS, "more": "m"}, "staging": JOBS},
        {"prod": {**JOBS, "tests": 1}, "staging": JOBS},
        {"prod": {**JOBS, "tests": "a b"}, "staging": JOBS},
    ):
        with pytest.raises(BackendUnavailableError, match="not configured"):
            _configured(monkeypatch, wrong)


@pytest.mark.anyio
async def test_each_check_runs_its_own_job(
    branch_api: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[tuple[str, str]] = []

    async def run(*, check_name: str, job_name: str, **_more: Any) -> str:
        asked.append((check_name, job_name))
        return check_name

    monkeypatch.setattr(branches, "run_check", run)
    _configured(monkeypatch, {"prod": JOBS, "staging": JOBS})
    where = {"env": "prod", "target": TARGET, "branch": None}
    assert await branches._premerge_checks(**where) == ["tests", "contracts", "audits"]
    assert dict(asked) == JOBS


BRANCH = BranchReference(env="prod", name="prod-a", type="BRANCH", hash="h1", protected=False)
TAGS = {
    "environment": "prod",
    "phlo/ref": "prod-a",
    "phlo/branch_hash": "h1",
    "phlo/branch_check": "tests",
    "phlo/operation": "v1_branch_check",
    "more": "x",
}


class Clock:
    """A clock that only a sleep moves."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.now, self.slept = 0.0, 0
        clock = SimpleNamespace(monotonic=lambda: self.now)
        monkeypatch.setattr(branches, "time", clock)

        async def sleep(seconds: float) -> None:
            self.now += seconds
            self.slept += 1

        monkeypatch.setattr(
            branches, "asyncio", SimpleNamespace(sleep=sleep, gather=None, to_thread=None)
        )


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    async def inventory() -> Any:
        return None

    monkeypatch.setattr(v1_jobs, "_jobs_inventory", inventory)
    monkeypatch.setattr(v1_jobs, "_repositories", lambda *_a: [{"name": "repo"}])
    job = SimpleNamespace(id="t", repository_name="repo")
    monkeypatch.setattr(v1_jobs, "_jobs", lambda *_a: [job])
    monkeypatch.setattr(v1_jobs, "_repository", lambda found, _name: found[0])
    return Clock(monkeypatch)


async def _check(job_name: str = "t") -> tuple[str, str | None, str | None]:
    done = await branches.run_check(
        env="prod",
        target=TARGET,
        branch=BRANCH,
        check_name="tests",
        job_name=job_name,
        additional_tags={"more": "x"},
        timeout_seconds=20,
    )
    return done.status, done.run_id, done.message


def _dagster(monkeypatch: pytest.MonkeyPatch, answers: list[Any], run: Any = None) -> list[Any]:
    """Dagster starts ``run`` and then answers these, the last one for good."""
    started: list[Any] = []

    async def graphql(query: str, variables: dict[str, Any]) -> dict[str, Any]:
        if query == v1_jobs.LAUNCH_JOB_MUTATION:
            started.append(variables["executionParams"])
            result = {"__typename": "LaunchRunSuccess", "run": run or {"runId": "r"}}
            return {"data": {"launchPipelineExecution": result}}
        return {"data": {"runOrError": answers.pop(0) if len(answers) > 1 else answers[0]}}

    monkeypatch.setattr(branches, "active_read_model", lambda: None)
    monkeypatch.setattr(v1_jobs, "_graphql", graphql)
    return started


def _ended(status: Any = "SUCCESS", **changes: Any) -> dict[str, Any]:
    return {
        "__typename": "Run",
        "runId": "r",
        "status": status,
        "tags": [{"key": key, "value": value} for key, value in TAGS.items()],
        "repositoryOrigin": {"repositoryLocationName": "prod_loc"},
        **changes,
    }


@pytest.mark.anyio
async def test_a_check_waits_for_its_run(clock: Clock, monkeypatch: pytest.MonkeyPatch) -> None:
    started = _dagster(monkeypatch, [_ended("STARTED"), _ended("STARTED"), _ended()])
    assert await _check() == ("passed", "r", None)
    assert clock.slept == 2
    sent = {tag["key"]: tag["value"] for tag in started[0]["executionMetadata"]["tags"]}
    assert sent == TAGS
    assert started[0]["selector"] == {
        "pipelineName": "t",
        "repositoryLocationName": "prod_loc",
        "repositoryName": "repo",
    }
    _dagster(monkeypatch, [_ended("FAILURE")])
    assert await _check() == ("failed", "r", "Check run ended with FAILURE.")
    _dagster(monkeypatch, [_ended("STARTED")])
    status, run_id, message = await _check()
    assert (status, run_id) == ("unavailable", "r") and "before the deadline" in str(message)
    assert (await _check("other"))[0::2] == ("failed", "Configured check job was not found.")


def _without(name: str) -> list[dict[str, str]]:
    return [{"key": key, "value": value} for key, value in TAGS.items() if key != name]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "changes",
    [
        {"runId": "other"},
        {"repositoryOrigin": None},
        {"repositoryOrigin": {"repositoryLocationName": "stage_loc"}},
        {"tags": None},
        *[{"tags": _without(name)} for name in TAGS if name != "phlo/operation"],
    ],
)
async def test_the_run_of_another_branch_proves_nothing(
    clock: Clock, monkeypatch: pytest.MonkeyPatch, changes: dict[str, Any]
) -> None:
    _dagster(monkeypatch, [_ended(**changes)])
    status, run_id, message = await _check()
    assert (status, run_id) == ("failed", "r") and "did not match" in str(message)


@pytest.mark.anyio
async def test_a_check_that_is_lost_is_written_down(
    clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    _dagster(monkeypatch, [{"__typename": "RunNotFoundError"}])
    assert (await _check())[0] == "unavailable"
    for answers, run in (([None], None), ([_ended(None)], None), ([_ended()], {"runId": 1})):
        _dagster(monkeypatch, answers, run)
        with pytest.raises(BadGatewayError):
            await _check()

    async def refused(*_a: Any) -> Any:
        raise HTTPException(status_code=403)

    monkeypatch.setattr(v1_jobs, "_graphql", refused)
    assert await _check() == ("failed", None, "Check request failed (403).")


@pytest.mark.anyio
async def test_a_check_through_another_orchestrator(
    clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    runs: list[Any] = []

    class Model:
        features = frozenset({FEATURE_LAUNCH})

        async def launch(self, job: str, *, tags: dict[str, str]) -> Any:
            assert (job, tags) == ("t", TAGS)
            return SimpleNamespace(run_id="r")

        async def get_run(self, _run_id: str) -> Any:
            return runs.pop(0) if len(runs) > 1 else runs[0]

    def run(status: str = "SUCCESS", **changes: Any) -> Any:
        known = {"run_id": "r", "status": status, "location": "prod_loc", "tags": TAGS}
        return SimpleNamespace(**{**known, **changes})

    monkeypatch.setattr(branches, "active_read_model", Model)
    runs[:] = [run("STARTED"), run()]
    assert await _check() == ("passed", "r", None)
    assert clock.slept == 1
    runs[:] = [run("CANCELED")]
    assert await _check() == ("failed", "r", "Check run ended with CANCELED.")
    for changes in ({"run_id": "x"}, {"location": "x"}, {"tags": {**TAGS, "phlo/ref": "x"}}):
        runs[:] = [run(**changes)]
        assert "did not match" in str((await _check())[2])
    runs[:] = [run("STARTED")]
    assert (await _check())[0] == "unavailable"
    runs[:] = [None]
    assert await _check() == ("unavailable", None, "Branch check run is unavailable.")


# --- what the audit log is told ----------------------------------------------------------------


@pytest.mark.parametrize(("status", "outcome"), [("succeeded", "success"), ("conflict", "failure")])
def test_a_change_is_audited_with_both_heads(
    monkeypatch: pytest.MonkeyPatch, status: str, outcome: str
) -> None:
    events: list[Any] = []
    operations: list[dict[str, Any]] = []
    monkeypatch.setattr(v1_admin_identity, "_audit", events.append)
    monkeypatch.setattr(branches, "audit_operation", lambda **said: operations.append(said))
    audit = branches._audit_callback(
        AuthPrincipal(subject="ana", principal_type="user"),
        operation="v1_branch_merge",
        target="ana:prod:a->main",
        env="prod",
        source="prod-a",
        target_ref="main",
        payload={"message": "m"},
    )
    audit({"status": status, "source_hash": "p2", "target_hash": "p3"})
    ((event,), (operation,)) = events, operations
    assert (event.actor_subject, event.resource_id) == ("ana", "prod:prod-a->main")
    assert event.reason_code == f"branch_{outcome}"
    assert event.decision == ("allow" if outcome == "success" else "skip")
    assert (event.attributes["source_hash"], event.attributes["target_hash"]) == ("p2", "p3")
    assert operation["payload"] == {
        "env": "prod",
        "source": "prod-a",
        "target_ref": "main",
        "message": "m",
    }

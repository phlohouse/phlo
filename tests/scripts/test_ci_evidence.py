"""Reuse requires real full-queue conclusions, not a matching green status name."""

import importlib.util
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
SPEC = importlib.util.spec_from_file_location("ci_evidence", ROOT / "scripts/ci_evidence.py")
assert SPEC and SPEC.loader
evidence = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(evidence)
SHA = "a" * 40
NOW = datetime(2026, 10, 6, 12, tzinfo=UTC)
INTEGRATION_JOBS = {
    "integration / integration / MinIO source image",
    "integration / integration / storage contracts",
    "integration / integration / api-contracts",
    "integration / integration / api-query",
    "integration / integration / operations",
}
PROVIDER_JOBS = {f"ci / python / installed provider artifacts ({index})" for index in range(2)}
NODE_JOBS = {"ci / behaviour / JavaScript"}


def example():
    run = {
        "id": 71,
        "run_attempt": 2,
        "head_sha": SHA,
        "repository": {"full_name": "phlohouse/phlo"},
        "head_repository": {"full_name": "phlohouse/phlo"},
        "path": evidence.WORKFLOW,
        "workflow_id": 31,
        "event": "merge_group",
        "head_branch": "gh-readonly-queue/main/pr-123-a",
        "status": "completed",
        "conclusion": "success",
        "run_started_at": (NOW - timedelta(minutes=11)).isoformat(),
    }
    expected = {"pr / required", "ci / core (0)", "ci / core (1)"}
    jobs = [
        {"name": name, "status": "completed", "conclusion": "success", "head_sha": SHA}
        for name in expected
    ]
    manifest = {
        "schema": evidence.SCHEMA,
        "repository": "phlohouse/phlo",
        "sha": SHA,
        "run_id": 71,
        "run_attempt": 2,
        "profile": "full",
        "policy_digest": "digest",
        "expected_jobs": sorted(expected),
        "jobs": {name: "success" for name in expected if name != "pr / required"},
    }
    return run, expected, jobs, manifest


def test_complete_queue_evidence_is_accepted():
    run, expected, jobs, manifest = example()
    evidence.validate_producer(run, {"id": 31, "path": evidence.WORKFLOW}, SHA)
    evidence.validate_manifest(manifest, run, jobs, expected, "digest", now=NOW)


@pytest.mark.parametrize(
    "field,value",
    [
        ("head_sha", "b" * 40),
        ("event", "pull_request"),
        ("workflow_id", 99),
        ("head_branch", "feature/full"),
        ("path", ".github/workflows/other.yml"),
        ("repository", {"full_name": "foreign/repo"}),
        ("head_repository", {"full_name": "fork/phlo"}),
    ],
)
def test_wrong_producer_cannot_supply_evidence(field, value):
    run, _, _, _ = example()
    run[field] = value
    with pytest.raises(ValueError):
        evidence.validate_producer(run, {"id": 31, "path": evidence.WORKFLOW}, SHA)


@pytest.mark.parametrize(
    "mistake",
    [
        "missing-shard",
        "duplicate-shard",
        "skipped",
        "cancelled",
        "failed",
        "wrong-job-sha",
        "selected-profile",
        "stale-attempt",
        "different-policy",
        "forged-conclusion",
        "stale-scan",
    ],
)
def test_incomplete_or_stale_evidence_is_rejected(mistake):
    run, expected, jobs, manifest = example()
    if mistake == "missing-shard":
        jobs.pop()
    elif mistake == "duplicate-shard":
        jobs.append(jobs[0])
    elif mistake in {"skipped", "cancelled", "failed"}:
        jobs[0]["conclusion"] = mistake
    elif mistake == "wrong-job-sha":
        jobs[0]["head_sha"] = "b" * 40
    elif mistake == "selected-profile":
        manifest["profile"] = "selected"
    elif mistake == "stale-attempt":
        manifest["run_attempt"] = 1
    elif mistake == "different-policy":
        manifest["policy_digest"] = "old"
    elif mistake == "forged-conclusion":
        manifest["jobs"]["ci / core (0)"] = "skipped"
    else:
        run["run_started_at"] = (NOW - timedelta(hours=24, seconds=1)).isoformat()
    with pytest.raises(ValueError):
        evidence.validate_manifest(manifest, run, jobs, expected, "digest", now=NOW)


def test_missing_queue_artifact_uses_full_fallback(tmp_path, monkeypatch):
    run, _, _, _ = example()
    monkeypatch.setattr(
        evidence.github,
        "api",
        lambda path: {"id": 31, "path": evidence.WORKFLOW} if "workflows/pr.yml" in path else run,
    )
    monkeypatch.setattr(evidence.github, "pages", lambda *args: [run])

    def missing(*args):
        raise ValueError("expired artifact")

    monkeypatch.setattr(evidence.github, "download_artifact", missing)
    output = tmp_path / "decision.json"
    evidence.reuse(SHA, output)
    assert json.loads(output.read_text()) == {
        "reused": False,
        "sha": SHA,
        "reason": "expired artifact",
    }


def test_full_graph_has_every_matrix_entry_and_new_required_lane():
    jobs = evidence.expected_jobs()
    assert not any("core tests" in name or "3.13" in name for name in jobs)
    assert {name for name in jobs if "installed provider artifacts" in name} == PROVIDER_JOBS
    assert {f"ci / python / workspace coverage (shard {i})" for i in range(4)} <= jobs
    assert jobs >= NODE_JOBS
    assert {
        "docs / docs / build",
        "ci / quality / source and file contracts",
        "containers / safety / container contracts",
        "ci / python / PostgreSQL coverage",
        "ci / python / measured coverage floors",
    } <= jobs
    assert {name for name in jobs if name.startswith("integration / ")} == INTEGRATION_JOBS
    assert not any("${{" in name for name in jobs)


@pytest.mark.parametrize("job_name", sorted(INTEGRATION_JOBS | PROVIDER_JOBS | NODE_JOBS))
@pytest.mark.parametrize("result", ["missing", "failure", "skipped", "cancelled"])
def test_queue_evidence_requires_each_parallel_integration_provider_and_node_job(job_name, result):
    """A green aggregate cannot replace an independently required producer."""
    run, _, _, manifest = example()
    expected = evidence.expected_jobs()
    assert expected >= INTEGRATION_JOBS | PROVIDER_JOBS | NODE_JOBS
    jobs = [
        {"name": name, "status": "completed", "conclusion": "success", "head_sha": SHA}
        for name in sorted(expected)
    ]
    manifest.update(
        expected_jobs=sorted(expected),
        jobs={name: "success" for name in expected if name != evidence.AGGREGATE},
    )
    evidence.validate_manifest(manifest, run, jobs, expected, "digest", now=NOW)

    if result == "missing":
        jobs = [job for job in jobs if job["name"] != job_name]
    else:
        next(job for job in jobs if job["name"] == job_name)["conclusion"] = result

    with pytest.raises(ValueError, match="Missing or duplicate|Required job did not complete"):
        evidence.validate_manifest(manifest, run, jobs, expected, "digest", now=NOW)


def test_emit_waits_for_the_lagging_job_list_to_settle_before_judging(monkeypatch):
    # The run job list reported a `ci / ` job as in_progress 38 s after the
    # job had completed, so the aggregate rejected a fully green queue run.
    run, expected, jobs, _ = example()
    lagging = [dict(job, status="in_progress", conclusion=None) for job in jobs]
    reads = iter([lagging, lagging, jobs])
    sleeps: list[float] = []
    monkeypatch.setattr(evidence, "run_jobs", lambda run: next(reads))

    settled = evidence.settled_jobs(
        run, expected - {evidence.AGGREGATE}, reads=5, delay=7.0, sleep=sleeps.append
    )

    assert settled == jobs
    assert sleeps == [7.0, 7.0]
    assert evidence.successful_jobs(settled, expected - {evidence.AGGREGATE}, SHA)


def test_emit_stops_waiting_after_the_bounded_reads_and_still_rejects(monkeypatch):
    run, expected, jobs, _ = example()
    lagging = [dict(job, status="in_progress", conclusion=None) for job in jobs]
    calls = 0

    def never_settles(run):
        nonlocal calls
        calls += 1
        return lagging

    monkeypatch.setattr(evidence, "run_jobs", never_settles)

    observed = evidence.settled_jobs(run, expected, reads=3, delay=0.0, sleep=lambda _: None)

    assert calls == 3
    with pytest.raises(ValueError, match="Required job did not complete"):
        evidence.successful_jobs(observed, expected, SHA)


def test_emitted_queue_manifest_round_trips_through_the_consumer(tmp_path, monkeypatch):
    run, expected, jobs, _ = example()
    run.update(created_at=run["run_started_at"], run_started_at=datetime.now(UTC).isoformat())
    monkeypatch.setenv("GITHUB_RUN_ID", str(run["id"]))
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", str(run["run_attempt"]))
    monkeypatch.setenv("GITHUB_SHA", SHA)
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    monkeypatch.setattr(evidence, "expected_jobs", lambda: expected)
    monkeypatch.setattr(evidence, "policy_digest", lambda: "digest")
    monkeypatch.setattr(
        evidence.dependency_delta,
        "inventory",
        lambda sha: {"uv.lock": {("PyPI", "example", "1.2")}},
    )
    monkeypatch.setattr(
        evidence.github,
        "api",
        lambda path: {"id": 31, "path": evidence.WORKFLOW} if "workflows/pr.yml" in path else run,
    )
    monkeypatch.setattr(
        evidence.github, "pages", lambda path, key: jobs if key == "jobs" else [run]
    )
    report = {
        "assessment": "complete",
        "head": SHA,
        "mode": "queue",
        "inventory": {"uv.lock": [["PyPI", "example", "1.2"]]},
        "introduced": [],
        "unaccepted": [],
    }
    manifest_path = tmp_path / "manifest.json"

    def download(run, name, destination):
        artifact = destination / name
        artifact.mkdir()
        if name == "dependency-delta":
            (artifact / "dependency-delta.json").write_text(json.dumps(report))
        else:
            (artifact / "merge-validation.json").write_bytes(manifest_path.read_bytes())
        return artifact

    monkeypatch.setattr(evidence.github, "download_artifact", download)
    evidence.emit(manifest_path)
    manifest = json.loads(manifest_path.read_text())
    assert manifest["dependency_assessment"]["inventory"] == {
        "uv.lock": [["PyPI", "example", "1.2"]]
    }
    output = tmp_path / "decision.json"
    evidence.reuse(SHA, output)
    assert json.loads(output.read_text()) == {
        "reused": True,
        "sha": SHA,
        "run_id": 71,
        "run_attempt": 2,
    }
    # Replacing an assessment must invalidate the old checksum-bound manifest,
    # even if both modes permit the same introduced-risk policy.
    report["mode"] = "delta"
    report.pop("unaccepted")
    evidence.reuse(SHA, output)
    assert json.loads(output.read_text())["reused"] is False
    assert "Dependency evidence differs" in json.loads(output.read_text())["reason"]

    # Fresh evidence for the delta assessment is reusable on the same SHA.
    evidence.emit(manifest_path)
    evidence.reuse(SHA, output)
    assert json.loads(output.read_text())["reused"] is True
    report["inventory"]["uv.lock"][0][2] = "9.9"
    evidence.reuse(SHA, output)
    assert json.loads(output.read_text())["reused"] is False
    assert "different inventory" in json.loads(output.read_text())["reason"]


HEAD = "c" * 40
QUEUE = "d" * 40
TREE = "e" * 40
ISOLATED = "ci / python / package tests (data, 3.12)"


def tree_reuse_setup(tmp_path, monkeypatch, **overrides):
    """Synthetic GitHub responses for one queued PR whose own run was full and green."""
    run = {
        "id": 88,
        "run_attempt": 1,
        "head_sha": HEAD,
        "repository": {"full_name": "phlohouse/phlo"},
        "head_repository": {"full_name": "phlohouse/phlo"},
        "workflow_id": 12,
        "path": evidence.WORKFLOW,
        "event": "pull_request",
        "status": "completed",
        "conclusion": "success",
        "run_started_at": (NOW - timedelta(hours=1)).isoformat(),
    }
    run.update(overrides.pop("run", {}))
    pull = {
        "head": {"sha": HEAD, "repo": {"full_name": overrides.pop("head_repo", "phlohouse/phlo")}}
    }
    expected = {"ci / core", "pr / required", ISOLATED}
    # The PR run left the isolated package tests to the queue.
    jobs = [
        {"name": name, "status": "completed", "conclusion": "success", "head_sha": HEAD}
        for name in sorted(expected - {ISOLATED})
    ]
    jobs = overrides.pop("jobs", jobs)
    record = overrides.pop("record", {"tree": TREE, "head": HEAD, "run_id": 88})
    merged = overrides.pop("merged", TREE)
    branch = overrides.pop("branch", f"refs/heads/gh-readonly-queue/main/pr-1308-{'b' * 40}")

    def api(path):
        if path.endswith("/pulls/1308"):
            return pull
        if "workflows/pr.yml" in path:
            return {"id": 12, "path": evidence.WORKFLOW}
        return run

    def download(found, name, destination):
        assert found is run and name == "validated-tree"
        folder = destination / name
        folder.mkdir()
        (folder / "validated-tree.json").write_text(json.dumps(record))
        return folder

    monkeypatch.setattr(evidence.github, "api", api)
    monkeypatch.setattr(evidence.github, "pages", lambda *_args: [{"id": 88}])
    monkeypatch.setattr(evidence.github, "download_artifact", download)
    monkeypatch.setattr(evidence, "merged_tree", lambda base, head: merged)
    monkeypatch.setattr(evidence, "expected_jobs", lambda: expected)
    monkeypatch.setattr(evidence, "run_jobs", lambda _run: jobs)
    monkeypatch.setattr(
        evidence.subprocess, "check_output", lambda *_args, **_kwargs: f"{TREE}\n".encode()
    )
    event = tmp_path / "event.json"
    event.write_text(
        json.dumps({"merge_group": {"head_ref": branch, "head_sha": QUEUE, "base_sha": "b" * 40}})
    )
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event))
    monkeypatch.setenv("GITHUB_SHA", QUEUE)
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    output = tmp_path / "decision.json"
    evidence.tree_reuse(output, now=NOW)
    return json.loads(output.read_text())


def test_queue_reuses_a_full_green_pr_run_on_the_identical_tree(tmp_path, monkeypatch):
    decision = tree_reuse_setup(tmp_path, monkeypatch)
    assert decision == {
        "reused": True,
        "tree": TREE,
        "pull_request": 1308,
        "head": HEAD,
        "run_id": 88,
        "run_attempt": 1,
        "package_tests": False,
    }


@pytest.mark.parametrize("conclusion", ["success", "skipped", "failure"])
def test_queue_skips_package_tests_only_when_the_pr_passed_them(tmp_path, monkeypatch, conclusion):
    jobs = [
        {"name": name, "status": "completed", "conclusion": "success", "head_sha": HEAD}
        for name in ("ci / core", "pr / required")
    ]
    jobs.append(
        {"name": ISOLATED, "status": "completed", "conclusion": conclusion, "head_sha": HEAD}
    )
    decision = tree_reuse_setup(tmp_path, monkeypatch, jobs=jobs)
    assert decision["reused"] is True
    assert decision["package_tests"] is (conclusion == "success")


@pytest.mark.parametrize(
    "overrides",
    [
        {"merged": "f" * 40},
        {"record": {"tree": "f" * 40, "head": HEAD, "run_id": 88}},
        {"record": {"tree": TREE, "head": HEAD, "run_id": 87}},
        {"head_repo": "fork/phlo"},
        {"run": {"head_repository": {"full_name": "fork/phlo"}}},
        {"run": {"event": "merge_group"}},
        {"run": {"conclusion": "failure"}},
        {"run": {"status": "in_progress"}},
        {"run": {"path": ".github/workflows/other.yml"}},
        {"run": {"run_started_at": (NOW - timedelta(hours=25)).isoformat()}},
        {
            "jobs": [
                {
                    "name": "pr / required",
                    "status": "completed",
                    "conclusion": "success",
                    "head_sha": HEAD,
                }
            ]
        },
        {
            "jobs": [
                {
                    "name": "ci / core",
                    "status": "completed",
                    "conclusion": "skipped",
                    "head_sha": HEAD,
                },
                {
                    "name": "pr / required",
                    "status": "completed",
                    "conclusion": "success",
                    "head_sha": HEAD,
                },
            ]
        },
        {"branch": "refs/heads/gh-readonly-queue/main/not-a-pr"},
    ],
    ids=[
        "main-moved",
        "other-tree",
        "other-run",
        "fork-pr",
        "fork-run",
        "queue-run",
        "red-run",
        "unfinished-run",
        "other-workflow",
        "stale-run",
        "partial-run",
        "skipped-lane",
        "not-a-pr-entry",
    ],
)
def test_anything_unproven_gets_the_full_queue_run(tmp_path, monkeypatch, overrides):
    decision = tree_reuse_setup(tmp_path, monkeypatch, **overrides)
    assert decision["reused"] is False
    assert decision["reason"]


def main_reuse_setup(
    tmp_path, monkeypatch, *, decision=None, pull=None, jobs=None, record=None, isolated="success"
):
    """Main after a reused queue entry: the queue run is green and names the PR run."""
    queue = {
        "id": 71,
        "run_attempt": 1,
        "head_sha": SHA,
        "repository": {"full_name": "phlohouse/phlo"},
        "head_repository": {"full_name": "phlohouse/phlo"},
        "workflow_id": 31,
        "path": evidence.WORKFLOW,
        "event": "merge_group",
        "head_branch": "gh-readonly-queue/main/pr-1308-" + "b" * 40,
        "status": "completed",
        "conclusion": "success",
    }
    pull_run = {
        "id": 88,
        "run_attempt": 1,
        "head_sha": HEAD,
        "repository": {"full_name": "phlohouse/phlo"},
        "head_repository": {"full_name": "phlohouse/phlo"},
        "workflow_id": 31,
        "path": evidence.WORKFLOW,
        "event": "pull_request",
        "status": "completed",
        "conclusion": "success",
        "run_started_at": datetime.now(UTC).isoformat(),
    }
    pull_run.update(pull or {})
    expected = {"ci / core", "pr / required", ISOLATED}
    files = {
        "tree-reuse.json": decision
        or {"reused": True, "tree": TREE, "head": HEAD, "run_id": 88, "pull_request": 1308},
        "validated-tree.json": record or {"tree": TREE, "head": HEAD, "run_id": 88},
    }

    def api(path):
        if "workflows/pr.yml" in path:
            return {"id": 31, "path": evidence.WORKFLOW}
        return pull_run if path.endswith("/runs/88") else queue

    def pages(path, _key):
        if path.endswith("/runs/71/artifacts"):
            return [{"name": f"tree-reuse-{SHA}"}]
        return [queue]

    def download(found, name, destination):
        folder = destination / name
        folder.mkdir(parents=True)
        filename = "tree-reuse.json" if name.startswith("tree-reuse-") else "validated-tree.json"
        (folder / filename).write_text(json.dumps(files[filename]))
        return folder

    monkeypatch.setattr(evidence.github, "api", api)
    monkeypatch.setattr(evidence.github, "pages", pages)
    monkeypatch.setattr(evidence.github, "download_artifact", download)
    monkeypatch.setattr(evidence, "expected_jobs", lambda: expected)
    monkeypatch.setattr(
        evidence,
        "run_jobs",
        lambda run: (
            [{"name": ISOLATED, "status": "completed", "conclusion": isolated, "head_sha": SHA}]
            if run is queue
            else jobs
            if jobs is not None
            else [
                {"name": name, "status": "completed", "conclusion": "success", "head_sha": HEAD}
                for name in expected - {ISOLATED}
            ]
        ),
    )
    monkeypatch.setattr(evidence, "assessment_record", lambda run, _destination: {"ok": run["id"]})
    monkeypatch.setattr(
        evidence.subprocess, "check_output", lambda *_args, **_kwargs: f"{TREE}\n".encode()
    )
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    output = tmp_path / "decision.json"
    evidence.reuse(SHA, output)
    return json.loads(output.read_text())


def test_main_reuses_a_queue_entry_that_reused_the_identical_pr_run(tmp_path, monkeypatch):
    assert main_reuse_setup(tmp_path, monkeypatch) == {
        "reused": True,
        "sha": SHA,
        "tested_by": 88,
        "run_id": 71,
        "run_attempt": 1,
    }


@pytest.mark.parametrize("passed_on_pr", [True, False])
def test_main_requires_the_package_tests_the_queue_left_to_the_pr(
    tmp_path, monkeypatch, passed_on_pr
):
    names = ["ci / core", "pr / required"] + [ISOLATED] * passed_on_pr
    result = main_reuse_setup(
        tmp_path,
        monkeypatch,
        decision={
            "reused": True,
            "tree": TREE,
            "head": HEAD,
            "run_id": 88,
            "package_tests": True,
        },
        jobs=[
            {"name": name, "status": "completed", "conclusion": "success", "head_sha": HEAD}
            for name in names
        ],
        isolated="skipped",
    )
    assert result["reused"] is passed_on_pr


@pytest.mark.parametrize(
    "overrides",
    [
        {"decision": {"reused": True, "tree": "f" * 40, "head": HEAD, "run_id": 88}},
        {"record": {"tree": "f" * 40, "head": HEAD, "run_id": 88}},
        {"pull": {"conclusion": "failure"}},
        {"pull": {"head_sha": "9" * 40}},
        {"pull": {"head_repository": {"full_name": "fork/phlo"}}},
        {"jobs": []},
        {"isolated": "failure"},
        {"isolated": "skipped"},
    ],
    ids=[
        "other-tree",
        "pr-tested-other-tree",
        "red-pr-run",
        "other-head",
        "fork",
        "partial",
        "red-isolated-tests",
        "skipped-isolated-tests",
    ],
)
def test_main_runs_full_validation_when_the_reused_pr_run_does_not_hold(
    tmp_path, monkeypatch, overrides
):
    decision = main_reuse_setup(tmp_path, monkeypatch, **overrides)
    assert decision["reused"] is False
    assert decision["reason"]

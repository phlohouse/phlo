"""Daily handoff contract; every GitHub read/write is mocked."""

import importlib
import json
import re
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
delta = importlib.import_module("dependency_delta")
risk = importlib.import_module("report_dependency_risk")

SHA = "a" * 40
WORKFLOW = {"id": 7, "path": ".github/workflows/security.yml"}


def test_handoff_grants_permissions_for_issue_and_advisory_pr_comments():
    root = Path(__file__).resolve().parents[2]
    workflow = yaml.safe_load((root / ".github/workflows/dependency-triage.yml").read_text())
    security = yaml.safe_load((root / ".github/workflows/security.yml").read_text())
    triggers = workflow.get("on", workflow.get(True, {}))
    assert "workflow_call" in triggers
    assert "workflow_run" not in triggers
    assert security["jobs"]["dependency-triage"]["uses"] == (
        "./.github/workflows/dependency-triage.yml"
    )
    assert security["jobs"]["dependency-triage"]["if"] == (
        "always() && github.event_name == 'schedule' && github.repository == 'phlohouse/phlo'"
    )
    assert triggers["workflow_call"]["secrets"]["PHLO_DEPENDENCY_TRIAGE_TOKEN"]["required"] is False
    assert security["jobs"]["dependency-triage"]["secrets"] == {
        "PHLO_DEPENDENCY_TRIAGE_TOKEN": "${{ secrets.PHLO_DEPENDENCY_TRIAGE_TOKEN }}"
    }
    permissions = workflow["jobs"]["triage"]["permissions"]
    assert permissions == {
        "contents": "read",
        "actions": "read",
        "issues": "write",
        "pull-requests": "write",
    }


def test_producer_name_matches_the_security_workflow():
    root = Path(__file__).resolve().parents[2]
    security = yaml.safe_load((root / ".github/workflows/security.yml").read_text())
    assert security["jobs"]["dependencies"]["name"] == risk.PRODUCER


def test_security_callers_grant_nested_triage_permissions():
    """GitHub rejects a run at startup when a nested job outranks its caller."""
    root = Path(__file__).resolve().parents[2]
    workflows = root / ".github/workflows"
    security = yaml.safe_load((workflows / "security.yml").read_text())
    required = security["jobs"]["dependency-triage"]["permissions"]
    callers = []
    for path in sorted(workflows.glob("*.yml")):
        workflow = yaml.safe_load(path.read_text())
        for name, job in workflow.get("jobs", {}).items():
            if job.get("uses") != "./.github/workflows/security.yml":
                continue
            callers.append(path.name)
            granted = job.get("permissions", {})
            for scope, level in required.items():
                assert granted.get(scope) == level or (
                    level == "read" and granted.get(scope) == "write"
                ), f"{path.name}:{name} must grant {scope}: {level} for dependency-triage"
    assert callers, "expected at least one workflow to call security.yml"


class GitHubStore:
    """Apply CLI writes to in-memory issues, PRs and comments."""

    def __init__(self):
        self.issues = []
        self.pulls = []
        self.comments = {}
        self.closed = []

    def pages(self, path, key):
        if "/issues?" in path:
            return self.issues
        if "/pulls?" in path:
            return self.pulls
        if path.endswith("/comments"):
            return self.comments.get(int(path.split("/")[-2]), [])
        raise AssertionError(path)

    def write(self, args, *, check, capture_output=False, text=False):
        assert check is True
        assert args[args.index("--repo") + 1] == risk.github.REPOSITORY
        if args[:3] == ["gh", "issue", "close"]:
            issue = next(issue for issue in self.issues if issue["number"] == int(args[3]))
            issue["closed"] = (args[args.index("--reason") + 1], args[args.index("--comment") + 1])
            self.issues.remove(issue)
            self.closed.append(issue)
            return subprocess.CompletedProcess(args, 0)
        body = args[args.index("--body") + 1]
        if args[:3] == ["gh", "pr", "comment"]:
            self.comments.setdefault(int(args[3]), []).append({"body": body})
        elif args[:3] == ["gh", "issue", "create"]:
            self.issues.append(
                {
                    "number": 100 + len(self.issues) + len(self.closed),
                    "title": args[args.index("--title") + 1],
                    "body": body,
                    "labels": [args[i + 1] for i, value in enumerate(args) if value == "--label"],
                }
            )
            url = (
                f"https://github.com/{risk.github.REPOSITORY}/issues/{self.issues[-1]['number']}\n"
            )
            return subprocess.CompletedProcess(args, 0, stdout=url)
        elif args[:3] == ["gh", "issue", "edit"]:
            issue = next(issue for issue in self.issues if issue["number"] == int(args[3]))
            issue["body"] = body
        else:
            raise AssertionError(args)
        return subprocess.CompletedProcess(args, 0)


@pytest.fixture
def context(monkeypatch, tmp_path):
    run = {
        "id": 10,
        "run_attempt": 2,
        "head_sha": SHA,
        "workflow_id": 7,
        "path": WORKFLOW["path"],
        "event": "schedule",
        "status": "in_progress",
        "conclusion": "failure",
        "head_branch": "main",
        "repository": {"full_name": risk.github.REPOSITORY},
        "head_repository": {"full_name": risk.github.REPOSITORY},
        "html_url": "https://github.com/phlohouse/phlo/actions/runs/10/attempts/2",
    }
    package = ("npm", "example", "1.0.0")
    inventory = {"a/package-lock.json": {package}, "b/package-lock.json": {package}}
    report = delta.compare(inventory, inventory, {package: ["GHSA-example"]})
    report.update(
        base=SHA,
        head=SHA,
        mode="queue",
        assessment="complete",
        inventory={path: sorted(packages) for path, packages in inventory.items()},
        unaccepted=report["existing"],
    )
    (tmp_path / "dependency-assessment.json").write_text(json.dumps(report))
    api = Mock(
        side_effect=lambda path: (
            run
            if "/attempts/" in path
            else WORKFLOW
            if "/workflows/" in path
            else {"default_branch": "main"}
        )
    )
    download = Mock(return_value=tmp_path)
    store = GitHubStore()
    write = Mock(side_effect=store.write)
    jobs = [
        {
            "name": "security / dependency assessment",
            "run_id": 10,
            "run_attempt": 2,
            "head_sha": SHA,
            "status": "completed",
            "conclusion": "failure",
        }
    ]

    def pages(path, key):
        if path.endswith("/jobs"):
            assert key == "jobs"
            assert path.endswith("/runs/10/attempts/2/jobs")
            return jobs
        return store.pages(path, key)

    monkeypatch.setattr(risk.github, "api", api)
    monkeypatch.setattr(risk.github, "pages", pages)
    monkeypatch.setattr(risk.github, "download_artifact", download)
    monkeypatch.setattr(risk.subprocess, "run", write)
    # Waiting for the producer has dedicated tests; refusal cases must not spend a budget.
    monkeypatch.setattr(risk, "PRODUCER_WAIT_SECONDS", 0)
    return run, report, download, write, tmp_path, store, jobs


def test_a_run_that_waits_for_a_runner_for_its_next_job_is_accepted(context):
    run, _, _, _, _, store, _ = context
    run["status"] = "queued"
    risk.handoff(10, 2, SHA)
    assert len(store.issues) == 1


def test_handoff_schema_and_deduplication(context):
    _, report, _, _, _, store, _ = context
    assert risk.valid_report(report, SHA)
    risk.handoff(10, 2, SHA)
    assert len(store.issues) == 1
    issue = store.issues[0]
    assert issue["title"] == "security(deps): npm/example"
    assert issue["labels"] == ["security", "dependencies"]
    body = issue["body"]
    assert set(re.findall(r"^- `([^`]+)`$", body, re.M)) == {
        "a/package-lock.json",
        "b/package-lock.json",
    }
    assert "Maintainers own escalation" in body
    assert "Version 1.0.0: GHSA-example" in body


@pytest.mark.parametrize(
    "mutation",
    [
        {"workflow_id": 99},
        {"path": ".github/workflows/pr.yml"},
        {"head_repository": {"full_name": "foreign/phlo"}},
        {"repository": {"full_name": "foreign/phlo"}},
        {"event": "workflow_dispatch"},
        {"head_branch": "feature"},
        {"status": "action_required"},
        {"head_sha": "b" * 40},
        {"run_attempt": 1},
    ],
)
def test_wrong_producer_sha_attempt_rejected(context, mutation):
    run, _, download, write, _, _, _ = context
    run.update(mutation)
    with pytest.raises(ValueError):
        risk.handoff(10, 2, SHA)
    download.assert_not_called()
    write.assert_not_called()


@pytest.mark.parametrize(
    "producer_jobs",
    [
        [],
        [
            {
                "name": "security / dependency assessment",
                "run_id": 10,
                "run_attempt": 2,
                "head_sha": SHA,
                "status": "in_progress",
                "conclusion": None,
            }
        ],
        [{"name": "workflow-hardening", "status": "completed", "conclusion": "success"}],
        [
            {
                "name": "security / dependency assessment",
                "run_id": 10,
                "run_attempt": 2,
                "head_sha": SHA,
                "status": "completed",
                "conclusion": "failure",
            },
            {
                "name": "security / dependency assessment",
                "run_id": 10,
                "run_attempt": 2,
                "head_sha": SHA,
                "status": "completed",
                "conclusion": "success",
            },
        ],
    ],
)
def test_in_progress_run_requires_one_completed_dependency_producer(context, producer_jobs):
    _, _, download, write, _, _, jobs = context
    jobs[:] = producer_jobs
    with pytest.raises(ValueError, match="completed dependency producer"):
        risk.handoff(10, 2, SHA)
    download.assert_not_called()
    write.assert_not_called()


def test_refusal_names_each_failed_predicate(context):
    run, _, download, write, _, _, _ = context
    run.update(event="workflow_dispatch", head_branch="feature")
    with pytest.raises(ValueError, match="completed dependency producer") as failure:
        risk.handoff(10, 2, SHA)
    message = str(failure.value)
    assert "event='workflow_dispatch' (expected 'schedule')" in message
    assert "head_branch='feature' (expected 'main')" in message
    download.assert_not_called()
    write.assert_not_called()


@pytest.mark.parametrize(
    "field, value", [("run_id", 11), ("run_attempt", 1), ("head_sha", "b" * 40)]
)
def test_completed_dependency_job_must_match_exact_attempt(context, monkeypatch, field, value):
    _, _, download, write, _, _, jobs = context
    jobs[0][field] = value
    monkeypatch.setattr(risk, "PRODUCER_WAIT_SECONDS", 60)
    waited = Mock()
    monkeypatch.setattr(risk, "sleep", waited)
    with pytest.raises(ValueError, match="completed dependency producer") as failure:
        risk.handoff(10, 2, SHA)
    # A completed job's identity is final, so a mismatch is refused, never waited out.
    waited.assert_not_called()
    assert f"{field}={value!r}" in str(failure.value)
    download.assert_not_called()
    write.assert_not_called()


@pytest.mark.parametrize("lag", ["absent", "in_progress"])
def test_producer_appearing_after_first_poll_is_accepted(context, monkeypatch, lag):
    _, _, download, _, _, store, jobs = context
    producer = jobs.pop()
    if lag == "in_progress":
        jobs.append({**producer, "status": "in_progress", "conclusion": None})
    clock = [0.0]
    waited = []

    def reveal(seconds):
        waited.append(seconds)
        clock[0] += seconds
        jobs[:] = [producer]

    monkeypatch.setattr(risk, "PRODUCER_WAIT_SECONDS", 60)
    monkeypatch.setattr(risk, "monotonic", lambda: clock[0])
    monkeypatch.setattr(risk, "sleep", reveal)
    risk.handoff(10, 2, SHA)
    assert waited == [risk.PRODUCER_POLL_SECONDS]
    download.assert_called_once()
    assert len(store.issues) == 1


def test_missing_producer_rejected_at_deadline(context, monkeypatch):
    _, _, download, write, _, _, jobs = context
    jobs.clear()
    clock = [0.0]

    def advance(seconds):
        clock[0] += seconds

    monkeypatch.setattr(risk, "PRODUCER_WAIT_SECONDS", 12)
    monkeypatch.setattr(risk, "monotonic", lambda: clock[0])
    monkeypatch.setattr(risk, "sleep", advance)
    with pytest.raises(ValueError, match="completed dependency producer") as failure:
        risk.handoff(10, 2, SHA)
    assert 12 <= clock[0] < 12 + risk.PRODUCER_POLL_SECONDS
    assert "no job named 'security / dependency assessment'" in str(failure.value)
    download.assert_not_called()
    write.assert_not_called()


def test_wrong_report_sha_rejected(context):
    _, report, _, write, directory, _, _ = context
    report["head"] = "b" * 40
    (directory / "dependency-assessment.json").write_text(json.dumps(report))
    with pytest.raises(ValueError, match="different inspected SHA"):
        risk.handoff(10, 2, SHA)
    write.assert_not_called()


@pytest.mark.parametrize("kind", ["unavailable", "missing", "fragment", "no-artifact"])
def test_unavailable_scan_escalates(context, kind):
    _, _, download, _, directory, store, _ = context
    if kind == "missing":
        (directory / "dependency-assessment.json").unlink()
    elif kind == "no-artifact":
        download.side_effect = ValueError("expected exactly one artifact")
    else:
        (directory / "dependency-assessment.json").write_text(
            json.dumps({"assessment": "complete" if kind == "fragment" else "unavailable"})
        )
    risk.handoff(10, 2, SHA)
    assert len(store.issues) == 1
    issue = store.issues[0]
    assert issue["title"] == "security(deps): dependency assessment unavailable"
    assert "Repository maintainers own" in issue["body"]
    assert "No clean verdict" in issue["body"]


def _report(findings):
    """A complete queue report from (lockfile, ecosystem, name, version, advisories)."""
    return {
        "assessment": "complete",
        "introduced": [],
        "existing": [
            {"lockfile": lock, "ecosystem": e, "name": n, "version": v, "advisories": a}
            for lock, e, n, v, a in findings
        ],
    }


def test_one_issue_per_package_across_advisories_and_versions(context):
    run, _, _, _, _, store, _ = context
    report = _report(
        [
            ("uv.lock", "PyPI", "filelock", "4.2.4", ["GHSA-a", "GHSA-b"]),
            ("ex/uv.lock", "PyPI", "filelock", "4.2.4", ["GHSA-a", "GHSA-b"]),
            ("ex/uv.lock", "PyPI", "semver", "3.0.4", ["GHSA-s"]),
            ("other/uv.lock", "PyPI", "semver", "3.1.0", ["GHSA-s"]),
        ]
    )
    risk.publish(report, run)
    risk.publish(report, run)
    assert sorted(issue["title"] for issue in store.issues) == [
        "security(deps): PyPI/filelock",
        "security(deps): PyPI/semver",
    ]
    semver = next(issue for issue in store.issues if issue["title"].endswith("semver"))
    assert "Version 3.0.4: GHSA-s" in semver["body"]
    assert "Version 3.1.0: GHSA-s" in semver["body"]
    assert risk._consumer_paths(semver["body"]) == {"ex/uv.lock", "other/uv.lock"}


def test_existing_issue_tracks_current_state_and_keeps_maintainer_notes(context):
    run, report, _, write, _, store, _ = context
    title, body = next(iter(risk.requests(report, run["html_url"]).items()))
    issue = {"number": 42, "title": title, "body": body, "labels": ["security", "dependencies"]}
    store.issues.append(issue)
    risk.handoff(10, 2, SHA)
    write.assert_not_called()
    issue["body"] = "Maintainer notes\n\n" + body.replace(
        "- `b/package-lock.json`", "- `old/uv.lock`"
    )
    risk.handoff(10, 2, SHA)
    assert [i["number"] for i in store.issues] == [42]
    assert risk._consumer_paths(issue["body"]) == {"a/package-lock.json", "b/package-lock.json"}
    assert issue["body"].startswith("Maintainer notes\n\n" + risk.MARKER)


def test_complete_scan_closes_cleared_and_superseded_issues(context):
    run, _, _, _, _, store, _ = context
    labels = ["security", "dependencies"]
    store.issues.extend(
        [
            {
                "number": 1,
                "title": "security(deps): GHSA-a in PyPI/filelock 4.2.4",
                "labels": labels,
            },
            {"number": 2, "title": "security(deps): GHSA-old in npm/ws 8.21.0", "labels": labels},
            {"number": 3, "title": "security(deps): npm/minimatch", "labels": labels},
            {
                "number": 4,
                "title": "security(deps): dependency assessment unavailable",
                "labels": labels,
            },
            {"number": 5, "title": "security(deps): hand-filed note", "labels": ["security"]},
            {"number": 6, "title": "Unrelated security issue", "labels": labels},
        ]
    )
    risk.publish(_report([("uv.lock", "PyPI", "filelock", "4.2.4", ["GHSA-a"])]), run)
    closed = {issue["number"]: issue["closed"] for issue in store.closed}
    new = next(issue for issue in store.issues if issue["title"] == "security(deps): PyPI/filelock")
    assert closed[1] == (
        "not planned",
        f"Superseded by #{new['number']}, which tracks every advisory for this package.",
    )
    for number in (2, 3, 4):
        assert closed[number][0] == "completed"
        assert run["html_url"] in closed[number][1]
    assert {issue["number"] for issue in store.issues} == {5, 6, new["number"]}


def test_clean_scan_closes_every_scan_issue(context):
    run, _, _, _, _, store, _ = context
    store.issues.append(
        {
            "number": 7,
            "title": "security(deps): npm/ws",
            "labels": [{"name": "security"}, {"name": "dependencies"}],
        }
    )
    risk.publish(_report([]), run)
    assert store.issues == []
    assert store.closed[0]["closed"][0] == "completed"


def test_unavailable_scan_closes_nothing(context):
    run, _, _, _, _, store, _ = context
    store.issues.append(
        {"number": 7, "title": "security(deps): npm/ws", "labels": ["security", "dependencies"]}
    )
    risk.publish({"assessment": "unavailable"}, run)
    assert store.closed == []
    assert [issue["number"] for issue in store.issues][0] == 7


def test_existing_advisory_pr_reused_with_all_consumers(context):
    _, _, _, _, _, store, _ = context
    store.pulls.append({"number": 63, "title": "fix(example): GHSA-example", "body": ""})
    risk.handoff(10, 2, SHA)
    risk.handoff(10, 2, SHA)
    assert store.issues == []
    assert len(store.comments[63]) == 1
    assert set(re.findall(r"^- `([^`]+)`$", store.comments[63][0]["body"], re.M)) == {
        "a/package-lock.json",
        "b/package-lock.json",
    }


def test_advisory_pr_supersedes_per_advisory_issue(context):
    run, _, _, _, _, store, _ = context
    store.pulls.append({"number": 63, "title": "fix(example): GHSA-example", "body": ""})
    store.issues.append(
        {
            "number": 9,
            "title": "security(deps): GHSA-example in npm/example 1.0.0",
            "labels": ["security", "dependencies"],
        }
    )
    risk.handoff(10, 2, SHA)
    assert store.closed[0]["closed"][0] == "not planned"
    assert "#63" in store.closed[0]["closed"][1]


@pytest.mark.parametrize(
    "title",
    [
        "Update example to 2.0.0",
        "Fix GHSA-example-other in example",
        "Fix GHSA-example in other/example",
    ],
)
def test_unrelated_update_does_not_suppress_intake(context, title):
    _, _, _, _, _, store, _ = context
    store.pulls.append({"number": 63, "title": title, "body": ""})
    risk.handoff(10, 2, SHA)
    assert len(store.issues) == 1
    assert store.comments == {}


def test_scoped_package_and_new_consumers_are_preserved(context):
    run, _, _, _, _, store, _ = context
    title = "security(deps): npm/@scope/example"
    store.pulls.extend(
        [
            {"number": 62, "title": "Fix GHSA-example in @different/example", "body": ""},
            {"number": 63, "title": "Fix GHSA-example in @scope/example", "body": ""},
        ]
    )
    report = _report([("c/package-lock.json", "npm", "@scope/example", "1.0.0", ["GHSA-example"])])
    store.comments[63] = [
        {"body": f"{title}\n\nVersion 1.0.0: GHSA-example\n\n- `a/package-lock.json`"}
    ]
    risk.publish(report, run)
    risk.publish(report, run)
    assert store.issues == []
    assert 62 not in store.comments
    assert len(store.comments[63]) == 2
    assert "- `c/package-lock.json`" in store.comments[63][-1]["body"]


def test_version_only_change_rewrites_the_issue(context):
    run, _, _, _, _, store, _ = context
    risk.publish(_report([("uv.lock", "PyPI", "filelock", "4.2.4", ["GHSA-a"])]), run)
    risk.publish(_report([("uv.lock", "PyPI", "filelock", "4.2.5", ["GHSA-a"])]), run)
    [issue] = store.issues
    assert "Version 4.2.5: GHSA-a" in issue["body"]
    assert "4.2.4" not in issue["body"]

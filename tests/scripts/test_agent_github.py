"""Check the agent's GitHub bridge: who may start it and what it may publish."""

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
SPEC = importlib.util.spec_from_file_location("agent_github", ROOT / "scripts/agent_github.py")
assert SPEC and SPEC.loader
agent = importlib.util.module_from_spec(SPEC)
sys.modules["agent_github"] = agent
SPEC.loader.exec_module(agent)


def comment_event(body, association="OWNER", user_type="User", pull_request=False):
    issue = {"number": 7}
    if pull_request:
        issue["pull_request"] = {"url": "x"}
    return {
        "issue": issue,
        "comment": {
            "body": body,
            "author_association": association,
            "user": {"login": "iamgp", "type": user_type},
        },
    }


def test_pull_requests_and_issues_start_a_review_but_drafts_wait() -> None:
    assert agent.parse_event("pull_request", {"pull_request": {"number": 3}}) == agent.Event(
        "pull_request", 3, None, None
    )
    assert agent.parse_event("pull_request", {"pull_request": {"number": 3, "draft": True}}) is None
    assert agent.parse_event("issues", {"issue": {"number": 4}}).kind == "issue"
    assert agent.parse_event("workflow_run", {}) is None


def test_only_a_maintainer_mention_starts_a_request() -> None:
    event = agent.parse_event(
        "issue_comment", comment_event("@phlo-agent tidy the title", pull_request=True)
    )
    assert event == agent.Event("pull_request", 7, "tidy the title", "iamgp")
    assert agent.parse_event("issue_comment", comment_event("@phlo-agent")).request
    for payload in (
        comment_event("please @phlo-agent look"),
        comment_event("@phlo-agent look", association="CONTRIBUTOR"),
        comment_event("@phlo-agent look", association="NONE"),
        comment_event("@phlo-agent look", user_type="Bot"),
    ):
        assert agent.parse_event("issue_comment", payload) is None
    review = comment_event("@phlo-agent explain")
    review["pull_request"] = {"number": 9}
    assert agent.parse_event("pull_request_review_comment", review).number == 9


def test_labels_keep_one_per_family_from_the_triage_set() -> None:
    assert agent.checked_labels(None) == []
    assert agent.checked_labels(["P2", "bug", "ready-for-agent", "testing"]) == [
        "bug",
        "testing",
        "P2",
        "ready-for-agent",
    ]
    for labels in (["bug", "question"], ["P0", "P1"], ["wontfix"], "bug", [1]):
        with pytest.raises(agent.AgentOutputError):
            agent.checked_labels(labels)


def test_pull_request_edits_need_a_maintainer_request() -> None:
    request = agent.Event("pull_request", 1, "fix the title", "iamgp")
    assert agent.checked_metadata(request, {"title": "fix: x"}) == {"title": "fix: x"}
    assert agent.checked_metadata(request, {"labels": []}) == {}
    for event, result in (
        (agent.Event("pull_request", 1, None, None), {"title": "fix: x"}),
        (agent.Event("issue", 1, "do it", "iamgp"), {"body": "x"}),
        (request, {"title": " "}),
        (request, {"title": "x" * 257}),
    ):
        with pytest.raises(agent.AgentOutputError):
            agent.checked_metadata(event, result)


def test_review_output_requires_a_bounded_comment(tmp_path) -> None:
    with pytest.raises(agent.AgentOutputError, match="no comment"):
        agent.read_review_output(tmp_path)
    (tmp_path / "comment.md").write_text("  ")
    with pytest.raises(agent.AgentOutputError, match="empty"):
        agent.read_review_output(tmp_path)
    (tmp_path / "comment.md").write_text("x" * (agent.MAX_COMMENT + 1))
    with pytest.raises(agent.AgentOutputError, match="exceeds"):
        agent.read_review_output(tmp_path)
    (tmp_path / "comment.md").write_text("Looks right.\n")
    assert agent.read_review_output(tmp_path) == ("Looks right.", {})
    (tmp_path / "result.json").write_text("[]")
    with pytest.raises(agent.AgentOutputError):
        agent.read_review_output(tmp_path)


class FakeGitHub:
    def __init__(self, comments=(), labels=("bug", "P2"), issues=(), pulls=()):
        self.comments = list(comments)
        self.labels = [{"name": name} for name in labels]
        self.issues = list(issues)
        self.pulls = list(pulls)
        self.calls = []

    def __call__(self, method, path, token, body=None, *, raw=False):
        self.calls.append((method, path, body))
        if method == "GET" and "/comments" in path:
            return self.comments
        if method == "GET" and path.endswith("/labels?per_page=100"):
            return self.labels
        if method == "GET" and "/issues?state=open" in path:
            return self.issues
        if method == "GET" and "/pulls?state=open" in path:
            return self.pulls
        if method == "POST" and path.endswith("/issues"):
            return {"number": 101}
        if method == "POST" and path.endswith("/pulls"):
            return {"number": 102}
        return {}

    def writes(self):
        return [(method, path, body) for method, path, body in self.calls if method != "GET"]


def test_review_output_drops_copied_markers(tmp_path) -> None:
    (tmp_path / "comment.md").write_text(f"{agent.REVIEW_MARKER}\nNo findings.\n")
    assert agent.read_review_output(tmp_path) == ("No findings.", {})
    (tmp_path / "comment.md").write_text(f"{agent.REPLY_MARKER}\n")
    with pytest.raises(agent.AgentOutputError, match="empty"):
        agent.read_review_output(tmp_path)


def test_a_review_edits_its_own_comment_instead_of_adding_another(tmp_path, monkeypatch) -> None:
    (tmp_path / "comment.md").write_text("Found one problem.")
    own = {
        "id": 55,
        "user": {"login": "phlo-agent[bot]"},
        "body": f"{agent.REVIEW_MARKER}\nold",
    }
    other = {"id": 56, "user": {"login": "someone"}, "body": agent.REVIEW_MARKER}
    github = FakeGitHub(comments=[own, other])
    monkeypatch.setattr(agent, "api", github)
    event = agent.Event("pull_request", 3, None, None)
    agent.publish_review(event, "phlohouse/phlo", "t", "phlo-agent[bot]", tmp_path)
    assert github.writes() == [
        (
            "PATCH",
            "/repos/phlohouse/phlo/issues/comments/55",
            {"body": f"{agent.REVIEW_MARKER}\nFound one problem."},
        )
    ]
    github = FakeGitHub(comments=[other])
    monkeypatch.setattr(agent, "api", github)
    agent.publish_review(event, "phlohouse/phlo", "t", "phlo-agent[bot]", tmp_path)
    assert [call[0] for call in github.writes()] == ["POST"]


def test_triage_adds_only_existing_labels_and_requests_reply(tmp_path, monkeypatch) -> None:
    (tmp_path / "comment.md").write_text("Reproduced on main.")
    (tmp_path / "result.json").write_text(json.dumps({"labels": ["bug", "testing", "P2"]}))
    github = FakeGitHub()
    monkeypatch.setattr(agent, "api", github)
    agent.publish_review(agent.Event("issue", 4, None, None), "o/r", "t", "bot", tmp_path)
    assert ("POST", "/repos/o/r/issues/4/labels", {"labels": ["bug", "P2"]}) in github.writes()

    (tmp_path / "result.json").write_text(json.dumps({"title": "fix: clearer title"}))
    github = FakeGitHub()
    monkeypatch.setattr(agent, "api", github)
    request = agent.Event("pull_request", 5, "retitle", "iamgp")
    agent.publish_review(request, "o/r", "t", "bot", tmp_path)
    assert github.writes() == [
        (
            "POST",
            "/repos/o/r/issues/5/comments",
            {"body": f"{agent.REPLY_MARKER}\n@iamgp Reproduced on main."},
        ),
        ("PATCH", "/repos/o/r/pulls/5", {"title": "fix: clearer title"}),
    ]


def test_maintenance_changes_stay_bounded_and_off_protected_paths() -> None:
    agent.check_changes(["uv.lock", "docs/index.md"])
    for paths in (
        [],
        [f"docs/{index}.md" for index in range(agent.MAX_FILES + 1)],
        ["uv.lock", ".github/workflows/ci.yml"],
        [".agents/skills/x/SKILL.md"],
        ["security/dependency-policy.md"],
    ):
        with pytest.raises(agent.AgentOutputError):
            agent.check_changes(paths)


def git(root, *args):
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


def test_maintenance_changes_apply_as_a_patch_to_a_clean_checkout(tmp_path) -> None:
    agent_copy, clean = tmp_path / "agent", tmp_path / "clean"
    agent_copy.mkdir()
    (agent_copy / "a.txt").write_text("a")
    (agent_copy / "b.txt").write_text("b")
    git(agent_copy, "init", "-q")
    git(agent_copy, "add", ".")
    git(agent_copy, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "x")
    git(tmp_path, "clone", "-q", str(agent_copy), str(clean))
    (agent_copy / "a.txt").write_text("changed")
    git(agent_copy, "mv", "b.txt", "c.txt")
    (agent_copy / "new dir").mkdir()
    (agent_copy / "new dir" / "d.txt").write_text("d")
    git(agent_copy, "add", "--all")
    patch = tmp_path / "changes.patch"
    patch.write_bytes(
        subprocess.run(
            ["git", "diff", "--cached", "--binary"], cwd=agent_copy, capture_output=True, check=True
        ).stdout
    )
    assert agent.apply_changes(clean, patch) == ["a.txt", "b.txt", "c.txt", "new dir/d.txt"]
    assert (clean / "a.txt").read_text() == "changed"
    patch.write_text("")
    with pytest.raises(agent.AgentOutputError, match="changed no files"):
        agent.apply_changes(clean, patch)


def test_maintenance_result_contract(tmp_path) -> None:
    assert agent.read_maintenance_result(tmp_path) == {"kind": "none"}
    for result in ({"kind": "merge"}, {"kind": "issue", "title": "x"}, []):
        (tmp_path / "result.json").write_text(json.dumps(result))
        with pytest.raises(agent.AgentOutputError):
            agent.read_maintenance_result(tmp_path)


def test_maintenance_opens_one_issue_and_never_a_second_draft(tmp_path, monkeypatch) -> None:
    result = {"kind": "issue", "title": "docs: stale CLI flag", "body": "Evidence."}
    (tmp_path / "result.json").write_text(json.dumps(result))
    github = FakeGitHub(issues=[{"title": "docs: stale CLI flag"}])
    monkeypatch.setattr(agent, "api", github)
    assert "already" in agent.publish_maintenance("o/r", "t", tmp_path, tmp_path)
    assert github.writes() == []
    github = FakeGitHub()
    monkeypatch.setattr(agent, "api", github)
    assert agent.publish_maintenance("o/r", "t", tmp_path, tmp_path) == "Opened issue #101"

    result["kind"] = "pull_request"
    (tmp_path / "result.json").write_text(json.dumps(result))
    github = FakeGitHub(
        pulls=[{"head": {"ref": "agent/older-fix-202612010000", "repo": {"full_name": "o/r"}}}]
    )
    monkeypatch.setattr(agent, "api", github)
    with pytest.raises(agent.AgentOutputError, match="already open"):
        agent.publish_maintenance("o/r", "t", tmp_path, tmp_path)


@pytest.mark.parametrize("held", [[], ["`tests/test_x.py` deletes a test file"]])
def test_a_repair_runs_the_slow_checks_and_is_a_draft_only_when_held(
    tmp_path, monkeypatch, held
) -> None:
    result = {"kind": "pull_request", "title": "fix(course): wait for Trino", "body": "Evidence."}
    (tmp_path / "result.json").write_text(json.dumps(result))
    pulls = [
        {"head": {"ref": "agent/fix-deps-202612010000", "repo": {"full_name": "o/r"}}}
    ]  # the weekly draft
    github = FakeGitHub(pulls=pulls)
    monkeypatch.setattr(agent, "api", github)
    monkeypatch.setattr(agent, "apply_changes", lambda *_: ["src/phlo/x.py"])
    monkeypatch.setattr(agent.subprocess, "run", lambda *_, **__: None)
    monkeypatch.setattr(agent.repair_guard, "reasons", lambda root: held)
    agent.publish_maintenance("o/r", "t", tmp_path, tmp_path, repair=True)
    opened, labelled = github.writes()
    assert opened[2]["draft"] is bool(held)
    assert opened[2]["body"].startswith("Evidence.")
    assert all(reason in opened[2]["body"] for reason in held)
    assert "agent/repair-fix-course-wait-for-trino-" in str(opened)
    assert "slow-checks" in str(labelled)

    pulls[0]["head"]["ref"] = "agent/repair-older-202612010000"
    with pytest.raises(agent.AgentOutputError, match="already open"):
        agent.publish_maintenance("o/r", "t", tmp_path, tmp_path, repair=True)


def test_the_weekly_run_always_opens_a_draft(tmp_path, monkeypatch) -> None:
    result = {"kind": "pull_request", "title": "fix(deps): bump x", "body": "Evidence."}
    (tmp_path / "result.json").write_text(json.dumps(result))
    github = FakeGitHub()
    monkeypatch.setattr(agent, "api", github)
    monkeypatch.setattr(agent, "apply_changes", lambda *_: ["src/phlo/x.py"])
    monkeypatch.setattr(agent.subprocess, "run", lambda *_, **__: None)
    agent.publish_maintenance("o/r", "t", tmp_path, tmp_path)
    (opened,) = github.writes()
    assert opened[2]["draft"] is True


def test_only_a_green_repair_from_the_agent_that_is_no_draft_merges() -> None:
    jobs = yaml.safe_load((ROOT / ".github/workflows/optional-checks.yml").read_text())["jobs"]
    job = jobs["merge-repair"]
    # Every lane that main waits for counts here too.
    assert job["needs"] == jobs["report"]["needs"]
    for condition in (
        "needs.select.result == 'success'",
        "!contains(needs.*.result, 'failure')",
        "!contains(needs.*.result, 'cancelled')",
        f"startsWith(github.head_ref, '{agent.REPAIR_BRANCH}')",
        "github.event.pull_request.head.repo.full_name == github.repository",
        "github.event.pull_request.user.login == 'phlo-agent[bot]'",
        "!github.event.pull_request.draft",
    ):
        assert condition in job["if"]
    assert not any("checkout" in step.get("uses", "") for step in job["steps"])
    assert "--match-head-commit" in job["steps"][-1]["run"]


def test_a_run_without_a_change_says_what_it_found(tmp_path) -> None:
    (tmp_path / "result.json").write_text(
        json.dumps({"kind": "none", "body": "A registry failed."})
    )
    message = agent.publish_maintenance("o/r", "t", tmp_path, tmp_path, repair=True)
    assert message.endswith("A registry failed.")


def test_branch_names_are_agent_scoped_slugs() -> None:
    from datetime import UTC, datetime

    now = datetime(2026, 12, 17, 9, 5, tzinfo=UTC)
    assert agent.branch_name("fix(deps): bump urllib3 to 2.6.3!", now) == (
        "agent/fix-deps-bump-urllib3-to-2-6-3-202612170905"
    )
    assert agent.branch_name("!!!", now) == "agent/maintenance-202612170905"


@pytest.mark.parametrize(
    ("name", "agent_job", "publish_job"),
    [("agent-review.yml", "review", "review"), ("agent-maintenance.yml", "agent", "publish")],
)
def test_the_agent_step_never_sees_a_github_token(name, agent_job, publish_job) -> None:
    text = (ROOT / ".github/workflows" / name).read_text()
    workflow = yaml.safe_load(text)
    job = workflow["jobs"][agent_job]
    steps = {step.get("name"): step for step in job["steps"]}
    run = steps["Run the agent"]
    # OpenCode signs in with the job's OIDC token; the agent cannot mint another.
    assert job["permissions"]["id-token"] == "write"
    assert run["env"]["ACTIONS_ID_TOKEN_REQUEST_TOKEN"] == ""
    assert run["env"]["ACTIONS_ID_TOKEN_REQUEST_URL"] == ""
    assert set(run["env"]) <= {
        "ACTIONS_ID_TOKEN_REQUEST_TOKEN",
        "ACTIONS_ID_TOKEN_REQUEST_URL",
        "SCOPE",
    }
    assert "github.token" not in run["run"] and "GITHUB_TOKEN" not in run["run"]
    checkouts = [
        step
        for each in workflow["jobs"].values()
        for step in each["steps"]
        if "actions/checkout@" in step.get("uses", "")
    ]
    assert checkouts and all(step["with"]["persist-credentials"] is False for step in checkouts)
    names = [step.get("name") for step in job["steps"]]
    sign_in = next(
        index
        for index, step in enumerate(job["steps"])
        if "opencode-sign-in" in step.get("uses", "")
    )
    assert sign_in < names.index("Run the agent")
    publish_names = [step.get("name") for step in workflow["jobs"][publish_job]["steps"]]
    assert "Mint the phlo-agent token" in publish_names
    if publish_job == agent_job:
        assert names.index("Run the agent") < names.index("Mint the phlo-agent token")
    assert "secrets.OPENCODE_API_KEY" not in text


@pytest.mark.parametrize("name", ["agent-review.yml", "agent-maintenance.yml"])
def test_the_client_id_may_be_a_variable_or_a_secret(name) -> None:
    workflow = yaml.safe_load((ROOT / ".github/workflows" / name).read_text())
    steps = [step for job in workflow["jobs"].values() for step in job["steps"]]
    expected = "${{ vars.OPENCODE_CLIENT_ID || secrets.OPENCODE_CLIENT_ID }}"
    configured = next(step for step in steps if step.get("id") == "configured")
    sign_in = next(step for step in steps if "opencode-sign-in" in step.get("uses", ""))
    assert configured["env"]["CLIENT_ID"] == expected
    assert sign_in["with"]["client-id"] == expected


def test_maintenance_agent_job_cannot_write_and_publish_runs_only_trusted_code() -> None:
    """The agent may rewrite anything in its checkout, so nothing from it runs with a token."""
    jobs = yaml.safe_load((ROOT / ".github/workflows/agent-maintenance.yml").read_text())["jobs"]
    assert jobs["agent"]["permissions"] == {
        "contents": "read",
        "actions": "read",
        "id-token": "write",
    }
    steps = jobs["agent"]["steps"]
    after = steps[[step.get("name") for step in steps].index("Run the agent") + 1 :]
    for step in after:
        assert "scripts/" not in step.get("run", "") and not step.get("uses", "").startswith("./")
        if "run" in step:
            assert step["env"]["ACTIONS_ID_TOKEN_REQUEST_TOKEN"] == ""
    publish = jobs["publish"]
    assert publish["needs"] == "agent" and "id-token" not in publish["permissions"]
    paths = [
        step["with"]["path"] for step in publish["steps"] if "checkout@" in step.get("uses", "")
    ]
    assert paths == [".trusted", "work"]
    commands = [step["run"] for step in publish["steps"] if "run" in step]
    assert any("python3 .trusted/scripts/agent_github.py" in command for command in commands)
    assert all("work/" not in command and "./work" not in command for command in commands)


def test_review_executes_only_default_branch_code() -> None:
    """A mention on a pull request checks out its head; nothing from it may run."""
    workflow = yaml.safe_load((ROOT / ".github/workflows/agent-review.yml").read_text())
    steps = workflow["jobs"]["review"]["steps"]
    trusted, target = (step for step in steps if "actions/checkout@" in step.get("uses", ""))
    assert trusted["with"]["path"] == ".trusted"
    assert trusted["with"]["ref"] == "${{ github.event.repository.default_branch }}"
    assert target["with"]["path"] == "target"
    local = [step["uses"] for step in steps if step.get("uses", "").startswith("./")]
    assert local == ["./.trusted/.github/actions/opencode-sign-in"]
    for step in steps:
        command = step.get("run", "")
        if "scripts/" in command or ".github/agent/" in command:
            assert ".trusted/" in command, step.get("name")


def test_agent_configs_deny_by_default_and_review_is_read_only() -> None:
    review = json.loads((ROOT / ".github/agent/review.json").read_text())
    maintenance = json.loads((ROOT / ".github/agent/maintenance.json").read_text())
    for config in (review, maintenance):
        assert config["model"] == "opencode-go/deepseek-v4.1-flash"
        assert config["permission"]["*"] == "deny"
    assert "bash" not in review["permission"] and "webfetch" not in review["permission"]
    assert set(review["permission"]["edit"]) == {
        "*",
        ".artifacts/agent/comment.md",
        ".artifacts/agent/result.json",
    }
    edits = maintenance["permission"]["edit"]
    for prefix in agent.PROTECTED_PREFIXES:
        assert edits[f"{prefix}*"] == "deny"
    assert maintenance["permission"]["bash"]["git push*"] == "deny"


def test_a_pull_request_too_large_for_a_diff_is_listed_by_file(monkeypatch) -> None:
    too_large = agent.urllib.error.HTTPError(
        "https://api.github.com", 406, "Not Acceptable", {}, None
    )
    files = [
        {"status": "modified", "filename": f"f{index}.py", "additions": 1, "deletions": 2}
        for index in range(100)
    ] + [{"status": "added", "filename": "last.py", "additions": 5, "deletions": 0}]
    calls = []

    def github(method, path, token, body=None, *, raw=False):
        calls.append(path)
        if raw:
            raise too_large
        page = 1 if path.endswith("&page=1") else 2
        return files[:100] if page == 1 else files[100:]

    monkeypatch.setattr(agent, "api", github)
    diff = agent.pull_request_diff("o/r", 5, "token")
    assert "modified f0.py (+1 -2)" in diff
    assert "added last.py (+5 -0)" in diff
    assert any(call.endswith("&page=2") for call in calls)


def test_other_diff_errors_are_not_swallowed(monkeypatch) -> None:
    broken = agent.urllib.error.HTTPError("https://api.github.com", 500, "Server Error", {}, None)

    def github(method, path, token, body=None, *, raw=False):
        raise broken

    monkeypatch.setattr(agent, "api", github)
    # Closed here: Python 3.14 otherwise warns about the error's body in a later test.
    with broken, pytest.raises(agent.urllib.error.HTTPError):
        agent.pull_request_diff("o/r", 5, "token")


def test_collecting_maintenance_changes_skips_the_ignored_artifacts(tmp_path) -> None:
    """Run the workflow's own collect script on a checkout like the agent leaves it."""
    jobs = yaml.safe_load((ROOT / ".github/workflows/agent-maintenance.yml").read_text())["jobs"]
    (collect,) = (
        step for step in jobs["agent"]["steps"] if step.get("name") == "Collect the changes"
    )
    work, out = tmp_path / "work", tmp_path / "out"
    work.mkdir()
    (work / ".gitignore").write_text("/.artifacts/\n")
    (work / "a.txt").write_text("a")
    git(work, "init", "-q")
    git(work, "add", ".")
    git(work, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "x")
    (work / ".artifacts" / "agent").mkdir(parents=True)
    (work / ".artifacts" / "agent" / "result.json").write_text('{"kind": "none"}')
    (work / "a.txt").write_text("changed")
    (work / "b.txt").write_text("new")

    def collect_into(directory: Path) -> str:
        subprocess.run(
            ["bash", "-e", "-c", collect["run"]],
            cwd=work,
            env={**os.environ, "OUT": str(directory)},
            check=True,
        )
        return (directory / "changes.patch").read_text()

    patch = collect_into(out)
    assert json.loads((out / "result.json").read_text()) == {"kind": "none"}
    assert "a/a.txt" in patch and "b/b.txt" in patch and "b/.artifacts/" not in patch
    # Even if the agent un-ignores it, the result never becomes part of the change.
    (work / ".gitignore").write_text("")
    assert "b/.artifacts/" not in collect_into(tmp_path / "out2")


@pytest.mark.parametrize(("finishes_on", "calls"), [(1, 1), (2, 2), (9, 3)])
def test_an_agent_that_stops_early_is_asked_to_finish(tmp_path, finishes_on, calls) -> None:
    """Twice in a day the model ended its turn after reading and left no review."""
    jobs = yaml.safe_load((ROOT / ".github/workflows/agent-review.yml").read_text())["jobs"]
    steps = {step.get("name"): step for step in jobs["review"]["steps"]}
    target = tmp_path / "target"
    (target / ".artifacts/agent").mkdir(parents=True)
    config = tmp_path / ".trusted/.github/agent/review.json"
    config.parent.mkdir(parents=True)
    config.write_text("{}")
    opencode = tmp_path / "bin/opencode"
    opencode.parent.mkdir()
    opencode.write_text(
        '#!/bin/sh\necho "$2" | head -c 10 >> ../calls; echo >> ../calls\n'
        f"[ $(wc -l < ../calls) -lt {finishes_on} ] || echo done > .artifacts/agent/comment.md\n"
    )
    opencode.chmod(0o755)
    env = {**os.environ, "PATH": f"{opencode.parent}:{os.environ['PATH']}"}
    subprocess.run(
        ["bash", "-e", "-c", steps["Run the agent"]["run"]], cwd=target, env=env, check=True
    )
    asked = (tmp_path / "calls").read_text().splitlines()
    assert len(asked) == calls and set(asked[1:]) <= {"--continue"}

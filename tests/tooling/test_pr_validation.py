"""Pre-merge gates must cover every lane and cannot accept skipped work."""

import importlib.util
import itertools
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("ci_shard", ROOT / "scripts/ci_shard.py")
assert SPEC and SPEC.loader
SHARD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(SHARD)
shard_for = SHARD.shard_for


def workflow(name):
    return yaml.safe_load((ROOT / ".github/workflows" / name).read_text())


@pytest.mark.parametrize("base,expected", [("0" * 40, "b" * 40), ("a" * 40, "a" * 40)])
def test_security_base_handles_branch_creation_without_changing_real_bases(
    tmp_path, base, expected
):
    steps = workflow("pr.yml")["jobs"]["security"]["steps"]
    step = next(step for step in steps if step.get("id") == "base")
    output = tmp_path / "output"
    head = "b" * 40
    subprocess.run(
        ["bash", "-e", "-c", step["run"]],
        env=dict(os.environ, BASE_SHA=base, HEAD_SHA=head, GITHUB_OUTPUT=str(output)),
        check=True,
    )
    outputs = dict(line.split("=", 1) for line in output.read_text().splitlines())
    assert outputs["sha"] == expected
    consumers = [
        step for step in steps if "BASE_SHA" in step.get("env", {}) and step.get("id") != "base"
    ]
    assert len(consumers) == 2
    assert all(step["env"]["BASE_SHA"] == "${{ steps.base.outputs.sha }}" for step in consumers)


def test_one_pr_orchestrator_and_no_candidate_duplication() -> None:
    pr = workflow("pr.yml")
    assert set(pr.get("on") or pr[True]) == {"pull_request", "merge_group", "workflow_call"}
    assert pr["jobs"]["required"]["needs"] == [
        "changes",
        "ci",
        "integration",
        "containers",
        "security",
        "docs",
        "identity",
    ]
    for name in (
        "ci.yml",
        "integration.yml",
        "security.yml",
        "container-security.yml",
        "release-candidate.yml",
        "mutation.yml",
    ):
        definition = workflow(name)
        assert not {"pull_request", "merge_group"} & set(definition.get("on") or definition[True])
    assert not (ROOT / ".github/workflows/dependency-validation.yml").exists()


@pytest.mark.parametrize("bad_result", ["failure", "cancelled", "skipped", "", "success"])
def test_required_gate_executes_fail_closed(bad_result) -> None:
    step = workflow("pr.yml")["jobs"]["required"]["steps"][0]
    for lane in (
        "CHANGES",
        "CI",
        "CONTAINERS",
        "SECURITY",
        "INTEGRATION",
        "DOCS",
    ):
        env = dict(os.environ, **dict.fromkeys(step["env"], "success"))
        env["INTEGRATION_SELECTED"] = "true"
        env["PYTHON_SELECTED"] = "false"
        env["DOCS_SELECTED"] = "true"
        env[lane] = bad_result
        result = subprocess.run(["bash", "-c", step["run"]], env=env, capture_output=True)
        assert (result.returncode == 0) == (bad_result == "success")
    env["DOCS"] = "success"
    for lane in ("INTEGRATION", "DOCS"):
        env[f"{lane}_SELECTED"] = "false"
        env[lane] = "skipped"
        assert (
            subprocess.run(["bash", "-c", step["run"]], env=env, capture_output=True).returncode
            == 0
        )
        env[lane] = "success"
        assert (
            subprocess.run(["bash", "-c", step["run"]], env=env, capture_output=True).returncode
            != 0
        )
        env[f"{lane}_SELECTED"] = "true"


@pytest.mark.parametrize("result", ["success", "failure", "cancelled", "skipped", ""])
def test_python_only_changes_require_the_complete_integration_result(result) -> None:
    """Python selection keeps the reusable integration workflow in the PR gate."""
    step = workflow("pr.yml")["jobs"]["required"]["steps"][0]
    assert step["env"]["INTEGRATION"] == "${{ needs.integration.result }}"
    env = dict(os.environ, **dict.fromkeys(step["env"], "success"))
    env.update(
        INTEGRATION=result,
        INTEGRATION_SELECTED="false",
        PYTHON_SELECTED="true",
        DOCS="skipped",
        DOCS_SELECTED="false",
        MUTATION="skipped",
        MUTATION_SELECTED="false",
    )
    actual = subprocess.run(["bash", "-c", step["run"]], env=env, capture_output=True)
    assert (actual.returncode == 0) == (result == "success")


@pytest.mark.parametrize(
    "body",
    [
        "",
        "import pytest\npytest.skip('local', allow_module_level=True)",
        "def test_skip():\n import pytest\n pytest.skip('unavailable')",
        "def test_fail():\n assert False",
        "import pytest\n@pytest.mark.xfail\ndef test_xfail():\n assert False",
        "def test_pass():\n assert True\ndef test_skip():\n import pytest\n pytest.skip('local')",
        "def test_ok():\n assert True",
    ],
)
def test_required_suite_executes_and_rejects_skips(tmp_path, body) -> None:
    path = tmp_path / "test_contract.py"
    path.write_text(body)

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-p",
            "scripts.ci_required",
            str(path),
            f"--junitxml={tmp_path / 'result.xml'}",
            "-o",
            "addopts=",
        ],
        cwd=ROOT,
        capture_output=True,
    )
    assert (result.returncode == 0) == ("test_ok" in body), result.stdout
    assert (tmp_path / "result.xml").exists()


def test_merge_queue_executes_full_selection(tmp_path) -> None:
    step = _select_step(workflow("pr.yml")["jobs"]["changes"])
    output = tmp_path / "output"
    summary = tmp_path / "summary"
    env = dict(
        os.environ,
        REUSED="false",
        EVENT_NAME="merge_group",
        GITHUB_OUTPUT=str(output),
        GITHUB_STEP_SUMMARY=str(summary),
    )
    subprocess.run(["bash", "-c", step["run"]], cwd=ROOT, env=env, check=True)
    values = dict(line.split("=", 1) for line in output.read_text().splitlines())
    selection = json.loads(values["selection"])
    assert {entry["group"] for entry in selection["groups"]} == {
        "platform",
        "data",
        "api",
        "runtime",
        "interfaces",
    }
    assert all(
        selection[lane]
        for lane in ("python", "frontend", "writer", "integration", "docs", "plugin", "mutation")
    )
    assert summary.read_text().strip()


@pytest.mark.parametrize("missing", [None, "BASE_SHA", "HEAD_SHA"])
def test_pr_selection_fetches_exact_endpoints_from_a_shallow_merge(tmp_path, missing) -> None:
    """An older event base must not be replaced by the merge's newer first parent."""
    source = tmp_path / "source"
    source.mkdir()

    def git(*args, cwd=source):
        return subprocess.check_output(["git", *args], cwd=cwd, text=True).strip()

    def commit(message):
        git("add", ".")
        git("-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-qm", message)
        return git("rev-parse", "HEAD")

    git("init", "-qb", "main")
    for name, contents in {
        "scripts/select_ci.py": (ROOT / "scripts/select_ci.py").read_text(),
        ".github/ci-package-groups.json": json.dumps({"platform": "phlo-traefik"}),
        "packages/phlo-traefik/pyproject.toml": '[project]\nname="phlo-traefik"\n',
        "packages/phlo-traefik/src/plugin.py": '"""Original implementation."""\n',
        "README.md": "Original documentation\n",
    }.items():
        path = source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents)
    base = commit("event base")
    git("checkout", "-qb", "pull-head")
    (source / "README.md").write_text("Updated documentation\n")
    head = commit("docs-only PR")
    git("checkout", "-q", "main")
    (source / "packages/phlo-traefik/src/plugin.py").write_text(
        '"""Implementation added after the PR event."""\n'
    )
    later_base = commit("base advances before GitHub creates the merge")
    git(
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.com",
        "merge",
        "--no-ff",
        "-qm",
        "test merge",
        "pull-head",
    )
    merge = git("rev-parse", "HEAD")
    assert git("rev-parse", "HEAD^") == later_base != base
    expected = json.loads(
        subprocess.check_output(
            [sys.executable, "scripts/select_ci.py", "--base", base, "--head", head],
            cwd=source,
            text=True,
        )
    )
    assert expected["docs"] is True and expected["python"] is False

    checkout = tmp_path / "checkout"
    git("clone", "-q", "--depth=1", source.as_uri(), str(checkout))
    assert git("rev-list", "--count", "HEAD", cwd=checkout) == "1"
    for sha in (base, head):
        assert (
            subprocess.run(
                ["git", "cat-file", "-e", f"{sha}^{{commit}}"], cwd=checkout, capture_output=True
            ).returncode
            != 0
        )
    job = workflow("pr.yml")["jobs"]["changes"]
    assert job["steps"][0]["with"] == {
        "persist-credentials": False,
        "fetch-depth": "${{ github.event_name == 'merge_group' && '0' || '1' }}",
        "filter": "blob:none",
    }
    step = _select_step(job)
    output = tmp_path / "output"
    env = dict(
        os.environ,
        REUSED="false",
        RUNNER_TEMP=str(tmp_path),
        GITHUB_RUN_ID="4242",
        EVENT_NAME="pull_request",
        BASE_SHA=base,
        HEAD_SHA=head,
        GITHUB_OUTPUT=str(output),
        GITHUB_STEP_SUMMARY=str(tmp_path / "summary"),
        GIT_TERMINAL_PROMPT="0",
    )
    if missing:
        env[missing] = "f" * 40
    actual = subprocess.run(
        ["bash", "-c", step["run"]], cwd=checkout, env=env, capture_output=True, text=True
    )
    assert git("rev-parse", "HEAD", cwd=checkout) == merge
    assert git("rev-parse", "--is-shallow-repository", cwd=checkout) == "true"
    if missing:
        assert actual.returncode != 0
        assert not output.exists()
    else:
        assert actual.returncode == 0, actual.stderr
        values = dict(line.split("=", 1) for line in output.read_text().splitlines())
        assert json.loads(values["selection"]) == expected
        # The run records the exact merge tree it tests, for the queue to match.
        assert json.loads((tmp_path / "validated-tree.json").read_text()) == {
            "tree": git("rev-parse", "HEAD^{tree}", cwd=checkout),
            "head": head,
            "run_id": 4242,
        }


def test_local_skip_remains_successful_without_required_plugin(tmp_path) -> None:
    path = tmp_path / "test_local.py"
    path.write_text("def test_local():\n import pytest\n pytest.skip('intentional local skip')")
    result = subprocess.run(
        [sys.executable, "-m", "pytest", str(path), "-o", "addopts="], cwd=ROOT, capture_output=True
    )
    assert result.returncode == 0, result.stdout


def test_docs_reusable_without_duplicate_pr_trigger_or_queue_deployment() -> None:
    docs = workflow("docs.yml")
    events = docs.get("on") or docs[True]
    assert "pull_request" not in events
    assert docs["jobs"]["deploy"]["if"] == "github.event_name == 'push'"
    build = workflow("docs-build.yml")
    assert set(build.get("on") or build[True]) == {"workflow_call"}
    assert docs["jobs"]["build"]["uses"] == workflow("pr.yml")["jobs"]["docs"]["uses"]
    assert build["permissions"] == {"contents": "read"}


@pytest.mark.parametrize("selected", list(itertools.product([False, True], repeat=3)))
@pytest.mark.parametrize("lane", ["frontend", "node-apps"])
@pytest.mark.parametrize("result", ["success", "failure", "skipped", "cancelled", ""])
def test_node_gate_requires_exactly_selected_consumers(tmp_path, selected, lane, result):
    jobs = workflow("ci.yml")["jobs"]
    aggregate = jobs["ci-status"]
    assert aggregate["if"] == "always()"
    step = aggregate["steps"][0]
    env = dict(os.environ, **dict.fromkeys(step["env"], "skipped"))
    env.update(
        CI_CONFIG="success",
        PYTHON_QUALITY="success",
        SELECT_PYTHON="false",
        SELECT_GROUPS="[]",
        GITHUB_STEP_SUMMARY=str(tmp_path / "summary"),
    )
    frontend, writer, plugin = selected
    assert jobs["frontend"]["if"] == "needs.ci-config.outputs.frontend == 'true'"
    assert jobs["node-apps"]["if"] == (
        "needs.ci-config.outputs.writer == 'true' || needs.ci-config.outputs.plugin == 'true'"
    )
    assert {"frontend", "node-apps"} <= set(aggregate["needs"])
    assert step["env"]["FRONTEND"] == "${{ needs.frontend.result }}"
    assert step["env"]["NODE_APPS"] == "${{ needs.node-apps.result }}"
    expected = {"frontend": frontend, "node-apps": writer or plugin}
    env.update(
        SELECT_FRONTEND=str(frontend).lower(),
        SELECT_WRITER=str(writer).lower(),
        SELECT_PLUGIN=str(plugin).lower(),
        FRONTEND="success" if frontend else "skipped",
        NODE_APPS="success" if expected["node-apps"] else "skipped",
    )
    env[lane.upper().replace("-", "_")] = result
    actual = subprocess.run(["bash", "-c", step["run"]], env=env, capture_output=True)
    assert (actual.returncode == 0) == (result == ("success" if expected[lane] else "skipped"))


def test_independent_jobs_preserve_named_checks_and_single_setup():
    jobs = workflow("ci.yml")["jobs"]
    quality = jobs["python-quality"]
    for job in (quality, jobs["frontend"], jobs["node-apps"]):
        assert sum("actions/checkout@" in step.get("uses", "") for step in job["steps"]) == 1
        assert not any(step.get("continue-on-error") for step in job["steps"])
    for name, checks in {
        "frontend": {
            "Run tests",
            "Smoke the built Node app against the controlled authenticated API",
        },
        "node-apps": {
            "Type check writer",
            "Run writer tests",
            "Build writer",
            "Run plugin behavior tests",
            "Upload plugin results",
        },
    }.items():
        assert checks <= {step.get("name") for step in jobs[name]["steps"]}
        assert jobs[name]["needs"] == "ci-config"
        assert jobs[name]["timeout-minutes"] == 15
    assert jobs["frontend"]["name"] == "behaviour / JavaScript"
    quality_names = {step.get("name") for step in quality["steps"]}
    assert {
        "Check private-key hook with a non-allow-listed fixture",
        "Run remaining file hooks",
        "Audit workflow hardening",
        "Lint with ruff",
        "Type check with ty",
    } <= quality_names
    assert "pre-commit" not in jobs and "phlo-github-writer" not in jobs
    assert "plugin" not in workflow("pr.yml")["jobs"]


@pytest.mark.parametrize("chrome_available", [False, True])
def test_browser_setup_uses_runner_chrome_without_installing_browser_or_os(
    tmp_path, chrome_available
):
    step = next(
        step
        for step in workflow("ci.yml")["jobs"]["frontend"]["steps"]
        if step.get("name") == "Install pinned browser driver with runner Chrome"
    )
    binary = tmp_path / "bin"
    binary.mkdir()
    calls = tmp_path / "calls"
    # Only these executables exist on PATH. An apt or browser install would fail.
    npm = binary / "npm"
    npm.write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{calls}"\n')
    npm.chmod(0o755)
    chrome = binary / "google-chrome"
    if chrome_available:
        chrome.write_text('#!/bin/sh\ntest "$1" = --version\n')
        chrome.chmod(0o755)
    output = tmp_path / "env"
    actual = subprocess.run(
        ["/bin/bash", "-c", step["run"]],
        env=dict(os.environ, PATH=str(binary), GITHUB_ENV=str(output)),
        capture_output=True,
        text=True,
    )
    assert (actual.returncode == 0) == chrome_available
    if chrome_available:
        assert calls.read_text().splitlines() == ["install --global agent-browser@0.38.1"]
        assert dict(line.split("=", 1) for line in output.read_text().splitlines()) == {
            "AGENT_BROWSER_EXECUTABLE_PATH": str(chrome)
        }
    else:
        assert "::error::Runner Google Chrome is unavailable" in actual.stdout
        assert not calls.exists()
        assert not output.exists()


def test_required_result_gates_without_a_duplicate_coverage_merge():
    required = workflow("pr.yml")["jobs"]["required"]
    assert {"ci", "integration"} <= set(required["needs"])
    steps = required["steps"]
    # Coverage floors are enforced once, by ci.yml's measured workspace lane.
    assert not any("coverage combine" in step.get("run", "") for step in steps)
    assert any("ci_evidence.py emit" in step.get("run", "") for step in steps)
    assert "python-coverage" in workflow("ci.yml")["jobs"]


@pytest.mark.parametrize("producer", ["WORKSPACE", "POSTGRES"])
@pytest.mark.parametrize("result", ["success", "failure", "cancelled", "skipped", ""])
def test_measured_coverage_requires_every_successful_producer(producer, result):
    step = workflow("ci.yml")["jobs"]["python-coverage"]["steps"][0]
    env = dict(os.environ, WORKSPACE="success", POSTGRES="success")
    env[producer] = result
    actual = subprocess.run(["bash", "-c", step["run"]], env=env, capture_output=True)
    assert (actual.returncode == 0) == (result == "success")


@pytest.mark.parametrize("lane", ["PYTHON_COVERAGE", "INSTALLED_PROVIDER_ARTIFACTS"])
@pytest.mark.parametrize("result", ["success", "failure", "cancelled", "skipped", ""])
def test_ci_status_rejects_missing_required_python_lanes(tmp_path, lane, result):
    step = workflow("ci.yml")["jobs"]["ci-status"]["steps"][0]
    env = dict(os.environ, **dict.fromkeys(step["env"], "success"))
    env.update(
        SELECT_PYTHON="true",
        SELECT_GROUPS="[]",
        SELECT_FRONTEND="false",
        SELECT_WRITER="false",
        SELECT_PLUGIN="false",
        PYTHON_PACKAGE_TESTS="skipped",
        FRONTEND="skipped",
        NODE_APPS="skipped",
        GITHUB_STEP_SUMMARY=str(tmp_path / "summary"),
    )
    env[lane] = result
    actual = subprocess.run(["bash", "-c", step["run"]], env=env, capture_output=True)
    assert (actual.returncode == 0) == (result == "success")


@pytest.mark.parametrize("first_fails", [False, True])
def test_container_lint_attempts_all_selected_files_and_preserves_failure(tmp_path, first_fails):
    job = workflow("container-security.yml")["jobs"]["checks"]
    step = next(
        step for step in job["steps"] if step.get("name") == "Lint generated-service Dockerfiles"
    )
    binary = tmp_path / "bin"
    binary.mkdir()
    executable = binary / "docker"
    executable.write_text(
        '#!/bin/sh\nbody="$(cat)"\nprintf "%s\\n" "$body" >> "$RUNNER_TEMP/calls"\n'
        'if [ "$FIRST_FAILS" = true ] && [ "$body" = first ]; then exit 1; fi\n'
    )
    executable.chmod(0o755)
    for name in ("first", "second"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "Dockerfile").write_text(name)
    env = dict(
        os.environ,
        PATH=f"{binary}:{os.environ['PATH']}",
        RUNNER_TEMP=str(tmp_path),
        FIRST_FAILS=str(first_fails).lower(),
        TARGETS=json.dumps(
            {
                "include": [
                    {"package": name, "dockerfile": "Dockerfile"} for name in ("first", "second")
                ]
            }
        ),
    )
    actual = subprocess.run(["bash", "-c", step["run"]], cwd=tmp_path, env=env, capture_output=True)
    assert actual.returncode == int(first_fails)
    assert (tmp_path / "calls").read_text().splitlines() == ["first", "second"]


def test_shards_are_disjoint_complete_and_keep_module_fixtures_together() -> None:
    nodes = {f"tests/test_{i}.py::test_case[{j}]" for i in range(100) for j in range(3)}
    shards = [{node for node in nodes if shard_for(node, 3) == index} for index in range(3)]
    assert all(shards)
    assert set.union(*shards) == nodes
    assert sum(map(len, shards)) == len(nodes)
    for i in range(100):
        assert len({shard_for(f"tests/test_{i}.py::test_case[{j}]", 3) for j in range(3)}) == 1


def test_supported_python_versions_run_on_prs_or_nightly() -> None:
    ci = workflow("ci.yml")["jobs"]
    assert "python-core-tests" not in ci
    assert ci["python-package-tests"]["strategy"]["matrix"] == {
        "include": "${{ fromJSON(needs.ci-config.outputs.groups) }}"
    }
    selection_spec = importlib.util.spec_from_file_location(
        "select_ci", ROOT / "scripts/select_ci.py"
    )
    assert selection_spec and selection_spec.loader
    selector = importlib.util.module_from_spec(selection_spec)
    selection_spec.loader.exec_module(selector)
    groups = selector.select(set())["groups"]
    assert {(entry["group"], entry["python-version"]) for entry in groups} == {
        (group, "3.12") for group in ("platform", "data", "api", "runtime", "interfaces")
    }
    nightly = workflow("nightly.yml")["jobs"]
    python_313 = nightly["python-313"]
    setup = next(
        step
        for step in python_313["steps"]
        if step.get("uses") == "./.github/actions/python-workspace"
    )
    assert setup["with"]["python-version"] == "3.13"
    assert "python-313" in nightly["nightly-status"]["needs"]


def test_nightly_runs_every_isolated_package_group_through_ci(tmp_path) -> None:
    nightly = workflow("nightly.yml")["jobs"]
    step = nightly["package-selection"]["steps"][-1]
    output = tmp_path / "output"
    subprocess.run(
        ["bash", "-c", step["run"]],
        cwd=ROOT,
        env=dict(os.environ, GITHUB_OUTPUT=str(output)),
        check=True,
    )
    selection = json.loads(output.read_text().split("=", 1)[1])
    assert {entry["group"] for entry in selection["groups"]} == {
        "platform",
        "data",
        "api",
        "runtime",
        "interfaces",
    }
    assert not any(
        selection[lane]
        for lane in ("python", "frontend", "writer", "integration", "docs", "plugin", "mutation")
    )
    package_tests = nightly["package-tests"]
    assert package_tests["uses"] == "./.github/workflows/ci.yml"
    assert package_tests["with"]["selection"] == (
        "${{ needs.package-selection.outputs.selection }}"
    )
    status = nightly["nightly-status"]
    assert "package-tests" in status["needs"]
    assert "$PACKAGE_TESTS" in status["steps"][-1]["run"]


def test_ruleset_requires_exact_pr_gate_and_all_green_squash_queue() -> None:
    ruleset = json.loads((ROOT / "security/release-candidate-ruleset.json").read_text())
    rules = {r["type"]: r.get("parameters") for r in ruleset["rules"]}
    assert rules["required_status_checks"]["required_status_checks"] == [
        {"context": "pr / required", "integration_id": 15368}
    ]
    assert rules["merge_queue"]["grouping_strategy"] == "ALLGREEN"
    assert rules["merge_queue"]["merge_method"] == "SQUASH"


@pytest.mark.parametrize("mode", ["scanner", "policy"])
def test_rescan_attempts_every_image_before_reporting_failure(tmp_path, mode) -> None:
    step = next(
        step
        for step in workflow("container-rescan.yml")["jobs"]["rescan"]["steps"]
        if step.get("name") == "Rescan immutable images with fresh Trivy data"
    )
    (tmp_path / "published").mkdir()
    (tmp_path / "published/generated-service-images.json").write_text(
        json.dumps(
            [
                {"image": "example/first", "digest": "sha256:1"},
                {"image": "example/second", "digest": "sha256:2"},
            ]
        )
    )
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name in ("docker", "uv"):
        executable = bin_dir / name
        executable.write_text(
            "#!/bin/sh\n"
            f'echo "{name} $*" >> "$RUNNER_TEMP/calls"\n'
            f'if [ "$MODE" = "{"scanner" if name == "docker" else "policy"}" ]; then\n'
            '  case "$*" in *example/first*) exit 1 ;; esac\n'
            "fi\nexit 0\n"
        )
        executable.chmod(0o755)
    env = dict(
        os.environ,
        RUNNER_TEMP=str(tmp_path),
        MODE=mode,
        PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
    )
    result = subprocess.run(["bash", "-c", step["run"]], cwd=tmp_path, env=env, capture_output=True)
    assert result.returncode == 1, result.stderr
    calls = (tmp_path / "calls").read_text()
    assert "example/first@sha256:1" in calls
    assert "example/second@sha256:2" in calls


def _select_step(job: dict) -> dict:
    return next(step for step in job["steps"] if step.get("id") == "select")


def test_a_reused_queue_entry_reruns_only_the_cheap_lanes(tmp_path) -> None:
    pr = workflow("pr.yml")
    changes = pr["jobs"]["changes"]
    output = tmp_path / "output"
    env = dict(
        os.environ,
        REUSED="true",
        EVENT_NAME="merge_group",
        GITHUB_OUTPUT=str(output),
        GITHUB_STEP_SUMMARY=str(tmp_path / "summary"),
    )
    subprocess.run(["bash", "-c", _select_step(changes)["run"]], cwd=ROOT, env=env, check=True)
    values = dict(line.split("=", 1) for line in output.read_text().splitlines())
    selection = json.loads(values["selection"])
    assert selection["groups"] == []
    assert not any(
        selection[lane]
        for lane in ("python", "frontend", "writer", "integration", "docs", "plugin", "mutation")
    )
    reuse = next(step for step in changes["steps"] if step.get("id") == "reuse")
    assert reuse["if"] == "github.event_name == 'merge_group'"
    assert "ci_evidence.py tree-reuse" in reuse["run"]
    # Only a verified reuse may skip lanes; the default is the full queue run.
    assert changes["outputs"]["reused"] == "${{ steps.reuse.outputs.reused || 'false' }}"
    assert _select_step(changes)["env"]["REUSED"] == "${{ steps.reuse.outputs.reused || 'false' }}"
    # Security and container lanes always rerun against the queue base.
    for lane in ("security", "containers"):
        assert "if" not in pr["jobs"][lane]
    required = pr["jobs"]["required"]
    evidence = [step for step in required["steps"] if "merge_group" in str(step.get("if", ""))]
    assert evidence and all(
        "needs.changes.outputs.reused != 'true'" in step["if"] for step in evidence
    )
